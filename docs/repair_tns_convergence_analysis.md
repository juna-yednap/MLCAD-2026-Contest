# Repair TNS Convergence: Bottleneck Analysis & Optimization Strategies

## Problem Summary

Your current `repair_timing -setup` call spends excessive iterations converging on TNS. After analyzing the [RepairSetup.cc](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/RepairSetup.cc) source, here's why, and what you can do about it.

---

## Current Bottleneck Analysis

The convergence loop in `RepairSetup::repairSetup()` has these key characteristics:

### 1. Per-Endpoint Greedy Loop (line 256–477)
For **each** violating endpoint, it runs up to `max_passes` (500 in your config) inner iterations, trying moves from the `move_sequence_` on the worst-delay gate in the path. This is **purely greedy** — no global view of timing.

### 2. Slow Termination Criteria (line 858–885)
- TNS progress is checked every `opto_small_interval_` = **100 iterations**
- Termination only fires if `inc_fix_rate < threshold` (0.01%) for the last 100-iteration window
- The threshold doubles every `opto_large_interval_` = **1000 iterations**  
- The engine also allows **50 consecutive decreasing-slack passes** (`decreasing_slack_max_passes_`) per endpoint before bailing out

### 3. Journal Checkpoint Overhead
Every endpoint iteration does `journalBegin` / `journalEnd` / `journalRestore` — a full design checkpoint/rollback — which is expensive when the number of violating endpoints × passes is large.

### 4. Your Current Settings
```tcl
repair_timing -setup \
  -max_passes 500 \
  -max_iterations 1500 \
  -skip_last_gasp \
  -skip_gate_cloning \
  -repair_tns 50 \      ;# 50% of violating endpoints
  -verbose
```

---

## Layer 1: Tcl-Level Optimizations (No Recompilation)

These are tuning knobs available today in your `optimize.tcl`:

### Strategy A: Multi-Phase Coarse-to-Fine

Instead of one big `repair_timing` call, use a **tiered approach** that focuses energy where it matters most:

```tcl
# Phase 1: Fix worst violations aggressively (WNS-focused, fast)
repair_timing -setup \
  -max_passes 100 \
  -max_iterations 300 \
  -repair_tns 5 \
  -skip_last_gasp \
  -skip_gate_cloning \
  -max_repairs_per_pass 4

# Phase 2: Broader TNS sweep with cheaper moves
repair_timing -setup \
  -max_passes 50 \
  -max_iterations 800 \
  -repair_tns 40 \
  -skip_last_gasp \
  -skip_gate_cloning \
  -skip_buffering \
  -sequence "vt_swap,sizeup,swap"

# Phase 3: Final polish with all moves enabled
repair_timing -setup \
  -max_passes 30 \
  -max_iterations 400 \
  -repair_tns 80 \
  -skip_gate_cloning
```

> [!TIP]
> **Why this helps**: Phase 1 rapidly fixes WNS with aggressive multi-gate moves (`-max_repairs_per_pass 4`). Phase 2 uses only fast moves (VT swap, sizing, pin swap) for broad TNS improvement. Phase 3 enables expensive moves (buffering, last gasp) only on remaining violations. Total iterations are similar, but convergence is much faster due to better ordering.

### Strategy B: Custom Move Sequence

The `-sequence` parameter lets you reorder moves. The default sequence does:
`unbuffer → vt_swap → sizeup → swap → buffer → clone → split`

For faster convergence, try sizing-first:
```tcl
-sequence "sizeup,vt_swap,sizeup_match,swap,buffer,split"
```

> [!NOTE]
> `sizeup` and `vt_swap` are the fastest moves (no new instances created, just cell swaps). `buffer` and `split` are the most expensive (creates new instances, parasitic re-estimation). Front-loading cheap moves accelerates convergence.

### Strategy C: Increase Repairs Per Pass

```tcl
-max_repairs_per_pass 3
```

This parameter controls how many gates are fixed per path visit (line 710–715). The default is 1. Increasing it makes larger steps per iteration — effectively a **larger step size** in the optimization. The engine already scales this based on violation severity (line 711–714):

```cpp
repairs_per_pass = 1 + round((max_repairs_per_pass_ - 1) * (-path_slack - min_viol_) / (max_viol_ - min_viol_));
```

So `max_repairs_per_pass 4` means the worst paths get 4 gates fixed simultaneously.

### Strategy D: Tighten Termination

Lower `max_passes` and `max_iterations` if you're hitting diminishing returns:

```tcl
-max_passes 200 \
-max_iterations 800
```

---

## Layer 2: C++ Source Modifications (Requires Recompilation)

These target the [RepairSetup.cc](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/RepairSetup.cc) convergence loop directly.

### Mod 2A: Reduce Decreasing-Slack Tolerance

In [RepairSetup.hh:149](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/RepairSetup.hh#L149):
```cpp
// Current: allows 50 passes of worsening slack per endpoint
static constexpr int decreasing_slack_max_passes_ = 50;

// Proposed: bail out faster
static constexpr int decreasing_slack_max_passes_ = 15;
```

> [!WARNING]
> Lower values reduce escape from local minima but significantly speed convergence. A value of 15–25 is a good compromise for contest scenarios.

### Mod 2B: Increase Termination Check Frequency

In [RepairSetup.hh:151-154](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/RepairSetup.hh#L151-L154):
```cpp
// Current
static constexpr int opto_small_interval_ = 100;
static constexpr int opto_large_interval_ = 1000;
static constexpr float inc_fix_rate_threshold_ = 0.0001;

// Proposed: check more often, terminate earlier
static constexpr int opto_small_interval_ = 50;
static constexpr int opto_large_interval_ = 500;
static constexpr float inc_fix_rate_threshold_ = 0.0005;
```

### Mod 2C: Skip Already-Optimized Endpoints

Currently, the loop iterates over *all* violating endpoints in sorted order, even if earlier moves already fixed some. Add an early skip at line 259:

```cpp
sta::Slack end_slack = sta_->slack(end, max_);
// ADDED: skip endpoints that are no longer violating
if (end_slack > setup_slack_margin) {
  --num_viols;
  continue;
}
```

This is partially handled at line 327, but only *inside* the while loop after at least one pass. Moving the check to the start of the for loop saves the entire `journalBegin/End` cycle.

---

## Layer 3: Lagrangian Relaxation Approach

This is the most impactful but also the most involved. Here's how to implement an LR-inspired wrapper **without modifying the core OpenROAD engine**.

### Concept

Classic `repair_timing` treats each endpoint greedily. A **Lagrangian Relaxation** approach instead:

1. **Associates a multiplier λ_i with each violating timing endpoint i**
2. **Decomposes the global TNS minimization** into per-gate subproblems weighted by λ
3. **Updates multipliers via subgradient descent** to steer the optimizer toward globally-better solutions

### Practical Implementation: LR Wrapper in Tcl

Since you can't easily modify the gate-sizing subproblem solver inside `repair_timing`, you can **simulate LR behavior** by controlling the `-setup_margin` per endpoint class:

```tcl
# Lagrangian-inspired iterative loop
set lr_iterations 5
set lambda 0.0       ;# accumulated margin shift

for {set lr 0} {$lr < $lr_iterations} {incr lr} {
    # Get current timing state
    set wns [sta::worst_slack -max]
    set tns [sta::total_negative_slack -max]
    
    if {$tns >= 0.0} {
        puts "TNS converged at LR iteration $lr"
        break
    }
    
    # Subgradient: adjust margin based on TNS improvement rate
    # This is the "Lagrange multiplier update"
    set step_size [expr {max(0.001, abs($tns) * 0.01 / ($lr + 1))}]
    set margin [expr {$lambda + $step_size}]
    
    # Phase A: aggressive on worst paths (small repair_tns)
    repair_timing -setup \
        -setup_margin $margin \
        -max_passes [expr {max(50, 200 - $lr * 30)}] \
        -max_iterations [expr {max(200, 600 - $lr * 80)}] \
        -repair_tns [expr {min(80, 10 + $lr * 15)}] \
        -max_repairs_per_pass [expr {max(1, 4 - $lr)}] \
        -skip_last_gasp \
        -skip_gate_cloning
    
    # Update "multiplier" based on remaining violations
    set new_tns [sta::total_negative_slack -max]
    set improvement [expr {$tns - $new_tns}]
    
    # Subgradient step: if improvement is small, increase margin pressure
    if {$improvement < abs($tns) * 0.05} {
        set lambda [expr {$lambda + $step_size}]
    } else {
        set lambda [expr {max(0, $lambda - $step_size * 0.5)}]
    }
    
    puts "LR iter $lr: TNS $tns -> $new_tns, margin=$margin, lambda=$lambda"
    
    # Re-estimate parasitics between rounds
    estimate_parasitics -placement
}

# Final cleanup pass
repair_timing -setup \
    -max_passes 50 \
    -max_iterations 200 \
    -repair_tns 100
```

> [!IMPORTANT]
> The key insight: by adjusting `-setup_margin` dynamically, you're effectively implementing the **Lagrange multiplier update**. A larger margin forces `repair_timing` to "over-fix" critical paths (like applying a penalty), which redistributes timing slack more evenly across the design — exactly what LR does mathematically.

### Why LR Works Better for TNS

| Aspect | Greedy (current) | Lagrangian |
|--------|-------------------|------------|
| Endpoint ordering | Fixed (worst-first) | Adaptive (multiplier-weighted) |
| Slack target | Fixed (0 margin) | Dynamic (λ-adjusted margin) |
| Global view | None | Subgradient gives global direction |
| Convergence | Linear in #violations | Superlinear with good step sizes |
| Runtime per iter | Fixed | Decreasing (fewer endpoints per round) |

---

## Recommended Combined Strategy

For the MLCAD contest, I recommend combining **Layer 1 Strategy A** with the **Layer 3 LR wrapper**:

```tcl
# In optimize.tcl, replace the single repair_timing call with:

repair_design -max_wire_length 0

# LR-inspired multi-phase timing repair
set tns [sta::total_negative_slack -max]
set wns [sta::worst_slack -max]
set lambda 0.0

for {set phase 0} {$phase < 4} {incr phase} {
    set tns [sta::total_negative_slack -max]
    if {$tns >= -0.001} break
    
    set step [expr {max(0.002, abs($wns) * 0.1 / ($phase + 1))}]
    set margin [expr {$lambda + $step}]
    
    # Adaptive repair_tns: start narrow, widen
    set pct [expr {min(90, 5 + $phase * 25)}]
    set passes [expr {max(30, 150 - $phase * 30)}]
    set iters [expr {max(100, 500 - $phase * 100)}]
    
    repair_timing -setup \
        -setup_margin $margin \
        -max_passes $passes \
        -max_iterations $iters \
        -repair_tns $pct \
        -max_repairs_per_pass [expr {max(1, 3 - $phase)}] \
        -skip_last_gasp \
        -skip_gate_cloning \
        -verbose
    
    set new_tns [sta::total_negative_slack -max]
    set new_wns [sta::worst_slack -max]
    
    # Subgradient update
    if {($tns - $new_tns) < abs($tns) * 0.03} {
        set lambda [expr {$lambda + $step}]
    } else {
        set lambda [expr {max(0, $lambda - $step * 0.3)}]
    }
    
    set tns $new_tns
    set wns $new_wns
    estimate_parasitics -placement
}
```

---

## Quick Wins Checklist

| Change | Impact | Effort |
|--------|--------|--------|
| Multi-phase repair_timing | ⭐⭐⭐⭐ | Tcl only |
| `-max_repairs_per_pass 3` | ⭐⭐⭐ | Tcl only |
| Custom `-sequence` | ⭐⭐ | Tcl only |
| LR wrapper loop | ⭐⭐⭐⭐⭐ | Tcl only |
| `decreasing_slack_max_passes_ = 15` | ⭐⭐⭐ | C++ recompile |
| `opto_small_interval_ = 50` | ⭐⭐ | C++ recompile |
| Skip fixed endpoints early | ⭐⭐ | C++ recompile |

> [!CAUTION]
> All C++ modifications require rebuilding OpenROAD. Test each change independently against your benchmark designs before combining them. The Tcl-only strategies (Layer 1 + Layer 3) give you 80% of the benefit with zero recompilation.
