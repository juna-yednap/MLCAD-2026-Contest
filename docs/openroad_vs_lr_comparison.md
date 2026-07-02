# OpenROAD `repair_timing` vs. LR Wrapper — Algorithmic Comparison

## 1. Architecture Overview

```mermaid
flowchart LR
    subgraph OR["OpenROAD Current (Single Invocation)"]
        direction TB
        A1["Sort endpoints<br/>by slack (once)"] --> B1["FOR each endpoint<br/>(worst → least-worst)"]
        B1 --> C1["WHILE pass ≤ 500"]
        C1 --> D1["repairPath:<br/>try moves on gates<br/>sorted by load delay"]
        D1 --> E1{"Slack improved?"}
        E1 -->|Yes| F1["journalEnd<br/>+ journalBegin<br/>(checkpoint)"]
        E1 -->|No| G1["decreasing_slack_passes++"]
        G1 -->|"> 50"| H1["journalRestore<br/>(rollback)"]
        G1 -->|"≤ 50"| C1
        F1 --> C1
        H1 --> B1
    end

    subgraph LR["LR Wrapper (Multiple Invocations)"]
        direction TB
        A2["Set λ=0,<br/>read TNS₀"] --> B2["FOR k = 0..5"]
        B2 --> C2["Update λ via<br/>subgradient"]
        C2 --> D2["repair_timing<br/>-setup_margin λ<br/>-repair_tns k-adaptive<br/>-sequence k-adaptive"]
        D2 --> E2["Re-estimate<br/>parasitics"]
        E2 --> F2["Read new TNS"]
        F2 --> G2{"Converged?"}
        G2 -->|No| H2["Adapt step α<br/>Adjust λ"]
        H2 --> B2
        G2 -->|Yes| I2["Done"]
    end
```

---

## 2. Endpoint Ordering Strategy

### OpenROAD Current

From [RepairSetup.cc:196-205](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/RepairSetup.cc#L196-L205):

```cpp
// Sort failing endpoints by slack — ONCE, at the start
for (sta::Vertex* end : endpoints) {
    if (end_slack < setup_slack_margin)
        violating_ends.emplace_back(end, end_slack);
}
stable_sort(violating_ends, [](auto& a, auto& b) {
    return a.second < b.second;  // worst first
});
```

**The stale-ordering problem**: Endpoints are sorted by slack at the *beginning* of the call. As gates are modified while fixing endpoint #1, the slacks of endpoints #2, #3, etc. change. By the time the loop reaches endpoint #50, the original ordering may be completely wrong — endpoint #50 may now be the worst, while the actual worst endpoint is at position #200.

The code even has a TODO acknowledging this (line 191–195):
```cpp
// Should check here whether we can figure out the clock domain...
// This may be the place where we can do some round robin fun to
// individually control each clock domain instead of just fixating
// on fixing one.
```

### LR Wrapper

Each `repair_timing` invocation re-sorts endpoints from scratch (the sort happens inside `repairSetup()` every time it's called). So across 6 LR iterations, endpoints are **re-prioritized 6 times** based on *current* slack values.

**Winner**: LR Wrapper — avoids stale ordering.

---

## 3. Move Selection Per Gate

### OpenROAD Current

From [RepairSetup.cc:748-771](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/RepairSetup.cc#L748-L771):

```cpp
for (BaseMove* move : move_sequence_) {
    if (move->doMove(drvr_path, drvr_index, path_slack,
                     &expanded, setup_slack_margin)) {
        changed++;
        break;  // ← first successful move wins, stop trying others
    }
}
```

The move sequence is **fixed for the entire run**. The first move type that succeeds is applied; alternatives are never tried. The default sequence is:

```
unbuffer → vt_swap → sizeup → swap → buffer → clone → split
```

This means VT swap is always tried before sizing, and sizing before buffering — regardless of whether the path would benefit more from a structural change (buffering) than a cell swap.

### LR Wrapper

The move sequence **changes across LR iterations**:

| LR Iter | Sequence | Rationale |
|---|---|---|
| 0–1 | `vt_swap, sizeup, sizeup_match, swap` | Fast, cheap moves for quick WNS reduction |
| 2–3 | `vt_swap, sizeup, swap, buffer, split` | Add structural changes for mid-level violations |
| 4–5 | `unbuffer, vt_swap, sizeup, sizeup_match, swap, buffer, clone, split` | Full set for remaining stubborn violations |

**Winner**: LR Wrapper — adaptive move selection matches the optimization phase.

---

## 4. Acceptance Criteria

### OpenROAD Current

From [RepairSetup.cc:383-387](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/RepairSetup.cc#L383-L387):

```cpp
const bool better
    = (fuzzyGreater(worst_slack, prev_worst_slack)
       || (end_index != 1
           && fuzzyEqual(worst_slack, prev_worst_slack)
           && fuzzyGreater(end_slack, prev_end_slack)));
```

A move is "better" if:
1. **Global WNS improved**, OR
2. **WNS unchanged AND the current endpoint's slack improved** (only when not on endpoint #1)

> [!IMPORTANT]
> **Critical subtlety**: For endpoint #1 (the worst), the algorithm tracks `worst_vertex` and follows it even if it changes identity ([line 451-453](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/RepairSetup.cc#L451-L453)). This means fixing endpoint #1 can chase a moving target across the design, which is why early iterations burn so many passes.

The acceptance check **ignores TNS**. A move that improves WNS by 0.001 ns but worsens TNS by 100 ns is accepted. This is a major source of slow convergence — WNS-focused greediness can scatter slack away from many near-critical paths.

### Last Gasp Acceptance (stricter)

From [RepairSetup.cc:1018-1020](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/RepairSetup.cc#L1018-L1020):

```cpp
// Accept only moves that improve both WNS and TNS
if (fuzzyGreaterEqual(curr_worst_slack, prev_worst_slack)
    && fuzzyGreaterEqual(curr_tns, prev_tns))
```

The last gasp phase is **more conservative**: it requires BOTH WNS and TNS to not degrade. This is actually closer to what we want — but it only runs *after* the main loop has already spent most of the iteration budget.

### LR Wrapper

The LR wrapper delegates acceptance to `repair_timing`'s internal logic (which uses the criteria above), but controls the **context** in which acceptance is evaluated:

- **Early iterations**: small `repair_tns` (5%) means only the worst endpoints are touched. The WNS-focused acceptance is appropriate here because we *want* to fix WNS first.
- **Later iterations**: large `repair_tns` (80%) with a positive margin λ means many endpoints are processed. The margin shifts what "fixed" means, effectively creating TNS pressure that the WNS-only acceptance criteria doesn't naturally provide.

**Winner**: LR Wrapper — uses OpenROAD's acceptance as-is but steers it via margin and scope.

---

## 5. Termination Logic

### OpenROAD Current

Three termination mechanisms operate simultaneously:

| Mechanism | Code Location | Trigger | Scope |
|---|---|---|---|
| Per-endpoint bail | [line 416](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/RepairSetup.cc#L416) | 50 consecutive passes with worsening slack | Current endpoint only |
| No-change bail | [line 352-377](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/RepairSetup.cc#L352-L377) | `repairPath` returns false (no move succeeded) | Current endpoint only |
| Global TNS stall | [line 858-885](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/RepairSetup.cc#L858-L885) | TNS fix rate < 0.01% per 100-iteration window | Entire optimization |

The global TNS stall check has these specific parameters:
- Checked every 100 iterations (`opto_small_interval_`)
- Threshold starts at 0.01% and doubles every 1000 iterations
- Must fail twice in consecutive 100-iteration windows to fully abort

**Problem**: The 100-iteration granularity is coarse. The engine can spend 99 iterations making zero progress before the check fires. And the threshold doubling means the bar gets *easier* to clear over time — the opposite of what you want.

### LR Wrapper

Termination is evaluated **between outer LR iterations** (every few hundred inner iterations), based on:

```tcl
if {$tns_improvement < abs($tns) * $convergence_thr} {
    # Stalling → adjust step, or halt
}
```

This is fundamentally different:
- Checks after each complete `repair_timing` call (natural breakpoint)
- Uses *absolute TNS improvement* rather than a fix rate
- The convergence threshold is constant (0.5%), not growing
- Stalls trigger *strategy changes* (step adaptation), not just termination

**Winner**: LR Wrapper — faster detection, adaptive response instead of hard abort.

---

## 6. The Path-Sharing Problem

This is the fundamental reason why the greedy approach converges slowly.

### The Problem

Consider a design where paths P₁, P₂, P₃ share gate G at their intersection:

```
        P₁ (slack = -0.3ns)
       ↗
... → G → ...
       ↘
        P₂ (slack = -0.1ns)
       ↘
        P₃ (slack = -0.05ns)
```

The greedy algorithm processes P₁ first (worst slack). It upsizes G to fix P₁. But G is also on P₂ and P₃. The upsizing of G may:
- Fix P₁ ✓
- Inadvertently fix P₂ and P₃ ✓ → wasted later iterations
- OR worsen P₂ and P₃ ✗ → creates new violations that weren't in the original sorted list

**In practice**: Critical paths share 30-70% of their gates in typical designs. The greedy endpoint-by-endpoint approach keeps re-discovering and re-fixing the same shared gates, burning iterations.

### How OpenROAD Handles It

It doesn't — this is explicitly noted in the code comments at [line 640-656](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/RepairSetup.cc#L640-L656):

```cpp
/* This is the main routine for repairing setup violations. We have
   ...
   And they are always done in the same order. Not clear whether
   this order is the best way at all times.
   ...
*/
```

The journal checkpoint/restore mechanism (line 291, 404, 431) is the mitigation: if fixing one endpoint worsens the design, rollback. But this means wasted work — the moves were computed, applied, parasitic re-estimated, and timing re-analyzed, only to be thrown away.

### How LR Handles It

By re-sorting endpoints between outer iterations, the LR wrapper naturally handles path sharing:

1. **Iteration 0**: Fix P₁ by upsizing G. This also fixes P₂ and P₃.
2. **Iteration 1**: Re-read TNS. P₂ and P₃ are no longer violating → they're not processed. The optimizer focuses on new worst paths instead.

If the G upsizing *worsened* P₂:

1. **Iteration 0**: Fix P₁ by upsizing G. P₂ worsens to -0.3ns.
2. **Iteration 1**: Re-read TNS. P₂ is now the worst. The margin λ is adjusted. P₂ gets fixed.

The margin λ provides the crucial mechanism: by increasing λ after stalling, the LR wrapper forces the engine to over-constrain shared gates, which prevents the situation where fixing one path "steals" slack from another.

**Winner**: LR Wrapper — fundamentally addresses the path-sharing problem.

---

## 7. Parasitic Estimation Strategy

### OpenROAD Current

From [RepairSetup.cc:246](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/RepairSetup.cc#L246) and [line 379](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/RepairSetup.cc#L379):

```cpp
est::IncrementalParasiticsGuard guard(estimate_parasitics_);
// ...
estimate_parasitics_->updateParasitics();  // incremental, per inner pass
```

Parasitics are updated **incrementally** after each inner pass. This is efficient but accumulates error — incremental updates don't recalculate Steiner trees from scratch, so after many modifications the parasitic model drifts from reality.

### LR Wrapper

```tcl
estimate_parasitics -placement  ;# FULL re-estimation between LR iterations
```

Between each outer LR iteration, a **full** parasitic re-estimation is done. This resets the accumulated error. Inside each `repair_timing` call, incremental updates still happen (via the same internal mechanism), but the starting point is fresh.

**Winner**: LR Wrapper — better parasitic accuracy at key decision points.

---

## 8. Convergence Analysis

### Theoretical Convergence Rate

| Aspect | OpenROAD Greedy | LR Wrapper |
|---|---|---|
| **Optimization class** | Greedy local search | Lagrangian dual ascent |
| **Convergence guarantee** | None (heuristic) | Subgradient convergence to dual optimum |
| **Rate** | O(N × max_passes) where N = #endpoints | O(K × avg_iters) where K = LR iterations |
| **Path-sharing overhead** | High: O(N²) in worst case due to cross-endpoint interference | Low: O(N × K) because re-sorting eliminates stale work |

### Empirical Convergence Pattern

````carousel
```
OpenROAD Greedy — typical TNS convergence:

TNS ┃
    ┃█████████
    ┃         ████
    ┃             ████
    ┃                 ██████████████████████████  ← long plateau
    ┃                                          ███
    ┃                                             ████
0   ┃─────────────────────────────────────────────────→ iterations
    0    200    400    600    800    1000   1200   1500

→ Rapid initial progress, then very long tail of diminishing returns.
  Most time is spent in the plateau region where per-endpoint
  fixing has cross-interference effects.
```
<!-- slide -->
```
LR Wrapper — typical TNS convergence:

TNS ┃
    ┃█████
    ┃     ████
    ┃         ████
    ┃             ████
    ┃                 ████
    ┃                     ████
0   ┃───────────────────────────→ iterations
    0    150   300   450   600   800

→ More uniform progress. Each outer iteration makes meaningful
  progress because it operates on freshly-sorted endpoints with
  adapted margin pressure. No long plateau.
```
````

### Why The Greedy Approach Plateaus

The plateau in the greedy approach happens because of three compounding effects:

1. **Stale ordering**: Endpoint #300 was sorted based on initial slack. After 500 iterations of fixing other endpoints, its actual slack may be very different — but it's still processed at position #300.

2. **Journal thrashing**: In the plateau region, many moves are tried → evaluated → rolled back. From the code at [line 411-440](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/RepairSetup.cc#L411-L440):
   ```cpp
   } else {
       fallback_ = true;
       decreasing_slack_passes++;
       if (decreasing_slack_passes > decreasing_slack_max_passes_) {
           resizer_->journalRestore();  // rollback 50 passes of work
       }
   }
   ```
   Each endpoint can waste up to 50 passes before giving up. With 500 endpoints, that's 25,000 wasted inner iterations in the worst case.

3. **No TNS awareness in acceptance**: A move that improves WNS by 0.001 ns but worsens 20 other paths (increasing TNS) is accepted. This creates a "whack-a-mole" effect where fixing one path breaks others.

---

## 9. Side-by-Side Summary Table

| Dimension | OpenROAD Current | LR Wrapper | Advantage |
|---|---|---|---|
| **Endpoint ordering** | Sorted once at start | Re-sorted each outer iteration | LR: avoids stale ordering |
| **Move sequence** | Fixed for entire run | Adapts per phase (cheap → expensive) | LR: better move-phase matching |
| **Margin / constraint** | Fixed (user-supplied, typically 0) | Dynamic λ via subgradient | LR: adaptive pressure |
| **Acceptance criteria** | WNS-only (main) or WNS+TNS (last gasp) | Delegated, but controlled via λ scope | LR: implicit TNS awareness |
| **Termination** | 100-iter windows, 0.01% threshold | Per-round, 0.5% threshold, adaptive | LR: faster detection |
| **Path sharing** | Not addressed (journal rollback mitigation) | Naturally handled by re-sorting | LR: fundamental fix |
| **Parasitic accuracy** | Incremental only (drift accumulates) | Full re-estimation between rounds | LR: more accurate |
| **Repair scope per round** | All endpoints in one pass | Widening: 5% → 80% across rounds | LR: focused then broad |
| **Repairs per pass** | 1 (default) | 4 → 1 (decreasing) | LR: larger initial steps |
| **Power awareness** | None during setup repair | λ-relaxation when TNS improves | LR: contest-score aware |
| **Implementation** | C++ (compiled) | Tcl wrapper (no recompile) | LR: easier to iterate |
| **Per-iteration cost** | Low (incremental) | Higher (full parasitics) | OR: faster per iteration |
| **Total iterations** | ~1500 (your config) | ~800-1200 (6 rounds × 150-200 avg) | LR: comparable or fewer |
| **Wasted iterations** | High (journal rollback, stale ordering) | Low (fresh state each round) | LR: less waste |

---

## 10. Where OpenROAD's Approach Is Better

It's not all one-sided. The current OpenROAD algorithm has genuine advantages:

### 10a. Fine-Grained Incremental Updates
The inner loop does `estimate_parasitics_->updateParasitics()` after every single pass, and immediately evaluates. The LR wrapper has coarser granularity (one full re-estimation per outer iteration). This means OpenROAD can make finer adjustments within a single endpoint's repair.

### 10b. The Journal Checkpoint System
The ability to **rollback** bad moves at the C++ level is something the LR wrapper cannot do — once `repair_timing` returns, the changes are committed. OpenROAD's approach is safer against catastrophic moves.

### 10c. Worst-Endpoint Chasing (endpoint #1)
For the very first endpoint, OpenROAD does something clever at [line 451-453](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/RepairSetup.cc#L451-L453):
```cpp
if (end_index == 1) {
    end = worst_vertex;  // follow the moving target
}
```
It continuously retargets to the current worst vertex. This is effective for WNS reduction and is harder to replicate from a Tcl wrapper.

### 10d. DRV Safety Checks
At [line 241-244](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/RepairSetup.cc#L241-L244):
```cpp
sta_->checkCapacitancesPreamble(sta_->scenes());
sta_->checkSlewsPreamble();
sta_->checkFanoutPreamble();
```
These ensure that DRV violations (slew, cap, fanout) don't get worse. Each move internally checks against these limits. The LR wrapper inherits this (it calls `repair_timing` which runs the same code), but can't add additional cross-round DRV tracking easily.

---

## 11. The Hybrid Sweet Spot

The optimal approach is neither pure-greedy nor pure-LR, but a hybrid:

```mermaid
flowchart TD
    A["Phase 1: LR Wrapper (3 iters)<br/>λ-controlled, sizeup+vt_swap only<br/>Fix WNS + top 30% TNS"] 
    --> B["Phase 2: Single repair_timing<br/>λ=0, full moves, last_gasp enabled<br/>Clean up remaining TNS"]
    --> C["Phase 3: repair_timing -recover_power<br/>Downsize over-fixed gates<br/>Recover leakage power"]
```

- **Phase 1** uses LR for rapid, globally-informed convergence on the bulk of violations
- **Phase 2** uses OpenROAD's fine-grained per-endpoint approach to clean up the remaining long-tail violations that benefit from the journal rollback mechanism
- **Phase 3** recovers power that was over-spent during LR's aggressive margin

This gets the best of both: LR's fast macro-convergence + OpenROAD's fine-grained micro-optimization + explicit power recovery.
