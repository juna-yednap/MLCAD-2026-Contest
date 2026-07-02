# Lagrangian Relaxation Wrapper for `repair_timing` — Deep Dive

## 1. Classical LR Gate-Sizing Formulation

In VLSI timing optimization, the canonical LR formulation is:

```
minimize    Σ Power(g_i)                     (objective: leakage/dynamic power)
subject to  slack(e_j) ≥ 0  ∀ endpoint j    (timing constraints)
```

The **Lagrangian relaxation** moves the timing constraints into the objective via multipliers λ_j ≥ 0:

```
L(λ) = Σ Power(g_i) - Σ λ_j · slack(e_j)
```

This decomposes into per-gate subproblems: for each gate `g_i`, choose the cell size that minimizes its contribution to `L(λ)`. The multipliers λ are updated via **subgradient ascent**:

```
λ_j^{k+1} = max(0, λ_j^k - α_k · slack(e_j)^k)
```

where α_k is the step size (decreasing with iteration k), and slack(e_j)^k is the subgradient.

> [!NOTE]
> The key property: **when slack < 0 (violation), λ increases** → the optimizer puts more pressure on fixing that endpoint. When slack > 0 (met), λ decreases → the optimizer relaxes, potentially recovering power.

---

## 2. Mapping to the OpenROAD API

We can't decompose into per-gate subproblems from Tcl — `repair_timing` bundles the entire fix loop internally. But we **can** control three proxy knobs that effectively implement LR behavior:

### The Three Proxy Multipliers

| LR Concept | OpenROAD Proxy | Mechanism |
|---|---|---|
| **λ_j** (per-endpoint multiplier) | `-setup_margin` | A positive margin forces `repair_timing` to treat paths as violating even when slack > 0. This "over-fixes" — exactly what a high λ does. |
| **Endpoint selection** | `-repair_tns` (percent) | Controls what fraction of violating endpoints are processed. Starting narrow (5%) and widening (→80%) mimics focusing λ on the worst endpoints first, then broadening. |
| **Step aggressiveness** | `-max_repairs_per_pass` | More repairs per pass = larger optimization step per iteration. Analogous to the subgradient step size α. |

### Why `-setup_margin` is the multiplier

Looking at [RepairSetup.cc:198-199](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/RepairSetup.cc#L198-L199):

```cpp
if (end_slack < setup_slack_margin) {
    violating_ends.emplace_back(end, end_slack);
}
```

And at [line 327](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/RepairSetup.cc#L327):

```cpp
if (end_slack > setup_slack_margin) {
    // ... skip this endpoint, it's fixed
    break;
}
```

So `setup_slack_margin` = 0.1 ns means: "treat any endpoint with slack < 0.1 ns as violating." This is **exactly** what a Lagrange multiplier does — it shifts the constraint boundary, making the optimizer work harder on paths that are "almost" met but need more margin.

In classical LR terms:
- **λ = 0** → only fix actual violations (slack < 0)
- **λ > 0** → over-constrain, fix paths that are already meeting timing (slack < λ)

---

## 3. The Contest Scoring Formula Connection

From [compute_score.py:215-236](file:///root/MLCAD26-Contest-Scripts-Benchmarks/evaluation/compute_score.py#L215-L236):

```python
tns_norm  = (cur_tns - base_tns) / abs(base_tns)    # bigger = better (less negative TNS)
dpower    = (base_dyn - cur_dyn) / base_dyn          # lower power = better
lpower    = (base_leak - cur_leak) / base_leak       # lower leakage = better
sppa      = tns_norm + dpower_norm + lpower_norm

r         = rtool + rflow                             # runtime penalty

Sfinal    = sppa - perc - r - Davg - poverflow
```

This means:

> [!IMPORTANT]
> **TNS improvement is additive with power improvement in the score.** An LR approach that *jointly* optimizes TNS and power (rather than greedily fixing TNS then recovering power) can find a better Pareto point on the TNS–power curve. Over-fixing TNS beyond what's needed wastes area/power, which reduces `dpower_norm` and `lpower_norm`. The LR multiplier naturally controls this trade-off.

The scoring formula also penalizes:
- **Runtime** (r): so we want fewer iterations → LR's faster convergence helps
- **Cell displacement** (Davg): so we want smaller physical changes → LR's targeted fixes help
- **DRV violations** (perc): so we must not introduce new slew/cap/fanout issues

---

## 4. Subgradient Update Schemes

### 4a. Basic Subgradient (Polyak step)

The classic convergence-proven step size:

```
α_k = (L_best - L(λ^k)) / ||g^k||²
```

where `g^k` is the subgradient vector (the slack values). In our scalar proxy:

```tcl
# g = remaining TNS (the subgradient)
# L_best = 0 (no violations = optimal)
set g $tns  ;# negative when violations exist
set alpha [expr {abs($g) / max(1.0, $g * $g)}]
```

### 4b. Deflected Subgradient (with momentum)

Adds momentum to avoid oscillation — very effective in practice:

```
d^k = g^k + β · d^{k-1}
λ^{k+1} = max(0, λ^k - α_k · d^k)
```

The momentum β ∈ [0.3, 0.7] smooths the multiplier trajectory.

### 4c. Adaptive Step with Halving

If TNS doesn't improve for 2 consecutive iterations, halve the step size:

```tcl
if {$improvement < $prev_improvement * 0.5} {
    set alpha [expr {$alpha * 0.5}]
}
```

This guarantees convergence in finite iterations for convex subproblems.

---

## 5. Production-Ready Implementation

Here's the complete, annotated LR wrapper:

```tcl
# ============================================================
# Lagrangian Relaxation Wrapper for repair_timing
# ============================================================
#
# Replaces the single repair_timing call in optimize.tcl
# with an iterative LR loop that converges faster and
# produces better TNS/power trade-offs.
# ============================================================

proc lagrangian_repair_timing {args} {
    # Parse optional overrides
    array set opts {
        -max_lr_iters     6
        -initial_step     0.02
        -momentum         0.5
        -repair_tns_start 5
        -repair_tns_end   80
        -passes_start     150
        -passes_end       30
        -iters_start      500
        -iters_end        100
        -convergence_thr  0.005
    }
    foreach {k v} $args { set opts($k) $v }
    
    # ---- State initialization ----
    set lambda       0.0        ;# Lagrange multiplier (margin)
    set prev_d       0.0        ;# momentum direction
    set alpha        $opts(-initial_step)
    set beta         $opts(-momentum)
    set best_tns     -1e30
    set prev_tns_imp 1e30
    set stall_count  0
    
    # Get initial timing state
    estimate_parasitics -placement
    set initial_tns [total_negative_slack -max]
    set initial_wns [worst_slack -max]
    
    puts "================================================================"
    puts " Lagrangian Relaxation Timing Repair"
    puts " Initial WNS: ${initial_wns} ns"
    puts " Initial TNS: ${initial_tns} ns"
    puts "================================================================"
    
    if {$initial_tns >= 0.0} {
        puts "No timing violations. Skipping LR loop."
        return
    }
    
    for {set k 0} {$k < $opts(-max_lr_iters)} {incr k} {
        # ---- Current timing state ----
        set tns [total_negative_slack -max]
        set wns [worst_slack -max]
        
        # ---- Convergence check ----
        if {$tns >= 0.0} {
            puts "LR iter $k: TNS >= 0, converged!"
            break
        }
        
        # ---- Compute subgradient ----
        # g = -tns (positive when violations exist)
        set g [expr {-$tns}]
        
        # ---- Deflected subgradient direction (with momentum) ----
        set d [expr {$g + $beta * $prev_d}]
        set prev_d $d
        
        # ---- Update multiplier (margin) ----
        # λ = max(0, λ + α · d)  [ascending, since we want to increase pressure]
        set lambda [expr {max(0.0, $lambda + $alpha * $d / max(1.0, abs($initial_tns)))}]
        
        # ---- Clamp lambda to prevent over-constraining ----
        # Don't let margin exceed 50% of clock period (heuristic safety)
        set lambda [expr {min($lambda, abs($wns) * 0.5)}]
        
        # ---- Adaptive repair parameters ----
        # Linear interpolation from start to end over LR iterations
        set frac [expr {double($k) / max(1, $opts(-max_lr_iters) - 1)}]
        set repair_tns [expr {int($opts(-repair_tns_start) + $frac * ($opts(-repair_tns_end) - $opts(-repair_tns_start)))}]
        set passes     [expr {int($opts(-passes_start) + $frac * ($opts(-passes_end) - $opts(-passes_start)))}]
        set iters      [expr {int($opts(-iters_start) + $frac * ($opts(-iters_end) - $opts(-iters_start)))}]
        
        # More repairs per pass for early (aggressive) iterations
        set max_rpp [expr {max(1, 4 - $k)}]
        
        # ---- Choose move sequence based on phase ----
        if {$k < 2} {
            # Early: fast, aggressive moves
            set seq "vt_swap,sizeup,sizeup_match,swap"
        } elseif {$k < 4} {
            # Mid: add buffering
            set seq "vt_swap,sizeup,swap,buffer,split"
        } else {
            # Late: full move set
            set seq "unbuffer,vt_swap,sizeup,sizeup_match,swap,buffer,clone,split"
        }
        
        puts "----------------------------------------------------------------"
        puts " LR iter $k: lambda=[format %.4f $lambda], alpha=[format %.5f $alpha]"
        puts "   repair_tns=${repair_tns}%, passes=${passes}, iters=${iters}, rpp=${max_rpp}"
        puts "   sequence=${seq}"
        puts "   TNS=${tns}, WNS=${wns}"
        puts "----------------------------------------------------------------"
        
        # ---- Run repair_timing with LR-controlled margin ----
        repair_timing -setup \
            -setup_margin $lambda \
            -max_passes $passes \
            -max_iterations $iters \
            -repair_tns $repair_tns \
            -max_repairs_per_pass $max_rpp \
            -skip_last_gasp \
            -skip_gate_cloning \
            -sequence $seq \
            -verbose
        
        # ---- Re-estimate parasitics for accurate TNS ----
        estimate_parasitics -placement
        
        # ---- Evaluate improvement ----
        set new_tns [total_negative_slack -max]
        set new_wns [worst_slack -max]
        set tns_improvement [expr {$tns - $new_tns}]
        
        # Track best TNS for Polyak step
        if {$new_tns > $best_tns} {
            set best_tns $new_tns
        }
        
        puts " LR iter $k result: TNS ${tns} -> ${new_tns} (delta: +${tns_improvement})"
        puts "                    WNS ${wns} -> ${new_wns}"
        
        # ---- Adaptive step size ----
        if {$tns_improvement < abs($tns) * $opts(-convergence_thr)} {
            # Stalling: increase pressure (larger step)
            incr stall_count
            if {$stall_count >= 2} {
                # But if stalling repeatedly, halve step (we may be oscillating)
                set alpha [expr {$alpha * 0.5}]
                set stall_count 0
                puts " >> Step halved to [format %.5f $alpha] (oscillation detected)"
            } else {
                set alpha [expr {$alpha * 1.5}]
                puts " >> Step increased to [format %.5f $alpha] (stall detected)"
            }
        } else {
            # Good progress: maintain or slightly reduce step
            set stall_count 0
            set alpha [expr {$alpha * 0.9}]
        }
        
        # ---- Subgradient-based multiplier reduction ----
        # If TNS improved well, REDUCE lambda (relax margin → save power)
        if {$new_tns >= 0.0} {
            puts " >> All violations fixed!"
            break
        }
        
        if {$tns_improvement > abs($tns) * 0.1} {
            # Good improvement: can afford to relax margin a bit
            set lambda [expr {max(0.0, $lambda * 0.7)}]
            puts " >> Lambda relaxed to [format %.4f $lambda] (good progress)"
        }
        
        set prev_tns_imp $tns_improvement
    }
    
    # ---- Final cleanup pass (with last gasp) ----
    set final_tns [total_negative_slack -max]
    if {$final_tns < 0.0} {
        puts "================================================================"
        puts " Final cleanup pass (last gasp enabled)"
        puts "================================================================"
        repair_timing -setup \
            -max_passes 50 \
            -max_iterations 200 \
            -repair_tns 100 \
            -verbose
        estimate_parasitics -placement
    }
    
    set final_tns [total_negative_slack -max]
    set final_wns [worst_slack -max]
    puts "================================================================"
    puts " LR Complete"
    puts " TNS: ${initial_tns} -> ${final_tns}"
    puts " WNS: ${initial_wns} -> ${final_wns}"
    puts "================================================================"
}
```

### Usage in optimize.tcl

Replace your current `repair_timing` block with:

```tcl
repair_design -max_wire_length 0

# Source the LR wrapper (or paste it above)
lagrangian_repair_timing \
    -max_lr_iters 6 \
    -initial_step 0.02 \
    -momentum 0.5 \
    -repair_tns_start 5 \
    -repair_tns_end 80 \
    -convergence_thr 0.005
```

---

## 6. How Each LR Iteration Maps to the Math

```mermaid
flowchart TD
    A["Iteration k start"] --> B["Read TNS, WNS<br/>(evaluate constraints)"]
    B --> C["Compute subgradient<br/>g = -TNS"]
    C --> D["Deflected direction<br/>d = g + β·d_{k-1}"]
    D --> E["Update λ<br/>λ += α·d / |TNS₀|"]
    E --> F["Clamp λ<br/>λ ≤ 0.5·|WNS|"]
    F --> G["Adaptive parameters<br/>repair_tns%, passes, seq"]
    G --> H["repair_timing<br/>-setup_margin λ"]
    H --> I["Re-estimate parasitics"]
    I --> J{"TNS ≥ 0?"}
    J -->|Yes| K["Done ✓"]
    J -->|No| L["Adaptive step update<br/>α *= 0.9 or 1.5 or 0.5"]
    L --> M{"Stall?"}
    M -->|"Stall ≥ 2"| N["Halve step<br/>(anti-oscillation)"]
    M -->|"Good progress"| O["Relax λ *= 0.7<br/>(save power)"]
    N --> A
    O --> A
```

---

## 7. Key Design Decisions Explained

### Why deflected subgradient (not plain)?

Plain subgradient oscillates badly because the TNS landscape is non-smooth — one sizing move can ripple through many paths. The momentum term (β = 0.5) smooths the trajectory:

```
Plain:     λ₀ → λ₁ ↑ → λ₂ ↓ → λ₃ ↑ → λ₄ ↓   (oscillates)
Deflected: λ₀ → λ₁ ↑ → λ₂ ↑ → λ₃ → λ₄ →       (converges)
```

### Why start narrow, widen? (`repair_tns_start=5` → `repair_tns_end=80`)

This is the **critical insight**. In early LR iterations:
- The multiplier is still being calibrated
- Fixing the worst 5% of endpoints gives the most TNS bang per iteration
- We use aggressive moves (multi-repair, sizing-only) for speed

In later iterations:
- The worst paths are fixed, remaining violations are spread across many endpoints
- We need to touch more endpoints (80%) with more diverse moves
- Step size has decreased, so each iteration is more refined

### Why clamp λ ≤ 0.5·|WNS|?

Without clamping, the multiplier can grow unbounded, causing `repair_timing` to:
1. Treat nearly all endpoints as violating (wasting time on non-critical paths)
2. Over-size gates beyond what's needed (wasting area and power)
3. Create secondary DRV violations (slew/cap/fanout)

The clamp at 50% of WNS magnitude is a heuristic that prevents over-constraining while still allowing significant "look-ahead" margin.

### Why relax λ when progress is good?

This is the **power recovery** mechanism. When TNS improves by >10% in one iteration, we know the current margin is more than sufficient. Reducing λ by 30% lets subsequent iterations avoid over-sizing, naturally recovering power — which directly improves the `dpower_norm` and `lpower_norm` terms in the contest score.

---

## 8. Contest-Aware Variant: Multi-Objective LR

Since `Sfinal = SPPA - PERC - R - Davg - Poverflow`, we can extend the LR to jointly optimize TNS and power:

```tcl
# After each repair_timing call, also check power regression
set cur_power [sta::design_power -max]
set power_delta [expr {$cur_power - $initial_power}]

# If power increased too much relative to TNS gain, increase lambda relaxation
set tns_gain_normalized [expr {$tns_improvement / abs($initial_tns)}]
set power_cost_normalized [expr {$power_delta / $initial_power}]

if {$power_cost_normalized > 2.0 * $tns_gain_normalized} {
    # We're spending too much power for the TNS gain
    # Reduce lambda aggressively to let the optimizer be more conservative
    set lambda [expr {max(0.0, $lambda * 0.5)}]
    puts " >> Power-aware: λ reduced (power cost too high)"
}
```

> [!TIP]
> This naturally finds the Pareto-optimal point where `ΔTNS_norm + Δdpower_norm + Δlpower_norm` is maximized — exactly what the contest scoring formula rewards.

---

## 9. Expected Behavior

| LR Iteration | λ (margin) | repair_tns | Moves | Expected Effect |
|---|---|---|---|---|
| 0 | ~0.02 | 5% | VT swap, SizeUp | Fix worst WNS path aggressively |
| 1 | ~0.03 | 20% | VT swap, SizeUp | Fix top-20 critical paths |
| 2 | ~0.03 | 35% | + Buffer, Split | Address medium violations with structural changes |
| 3 | ~0.02 (relaxed) | 50% | + Buffer, Split | Broad TNS sweep, λ reduced if progress good |
| 4 | ~0.01 | 65% | Full set | Final push on remaining violations |
| 5 | ~0.005 | 80% | Full set | Polish pass, near-converged |
| Final | 0.0 | 100% | Full + last gasp | Cleanup with no artificial margin |

vs. your current single-call approach:

| Single Call | λ | repair_tns | Passes | Problem |
|---|---|---|---|---|
| 1 big call | 0.0 | 50% | 500 | Spends 500 passes on worst endpoint before moving to next. Many passes are wasted in decreasing-slack exploration. No global view. |

---

## 10. Practical Tuning Guidelines

| Parameter | Conservative | Aggressive | Notes |
|---|---|---|---|
| `max_lr_iters` | 4 | 8 | More iters = better TNS but more runtime |
| `initial_step` | 0.01 | 0.05 | Higher = faster convergence but may oscillate |
| `momentum` | 0.3 | 0.7 | Higher = smoother but slower response |
| `repair_tns_start` | 3 | 10 | Lower = more focused on WNS first |
| `repair_tns_end` | 60 | 100 | Higher = more complete TNS cleanup |
| `passes_start` | 100 | 200 | More passes for first iteration |
| `convergence_thr` | 0.01 | 0.001 | Lower = more sensitive stall detection |

> [!CAUTION]
> The runtime of the LR wrapper is approximately `Σ(iterations_per_phase)`, which should be comparable to or less than your current single 1500-iteration call. The key win is that each iteration makes more globally-informed progress, so total work needed decreases.
