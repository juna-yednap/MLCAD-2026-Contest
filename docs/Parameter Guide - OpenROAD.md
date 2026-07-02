### MLCAD 2026 — Parameter Tuning Reference for `optimise.tcl`

The score formula drives everything:

```

Sfinal = SPPA − PERC − R − Davg − Poverflow

```

| Term | Meaning | Want |

|---|---|---|

| `SPPA` | TNS improvement + dynamic power + leakage improvement | **HIGH** |

| `PERC` | Slew + cap + fanout ERC violations | **LOW** |

| `R` | Tool runtime + flow runtime | **LOW** |

| `Davg` | Average cell displacement from original placement | **LOW** |

| `Poverflow` | Global routing congestion overflow | **LOW** |

---
## Group 1 — `repair_timing` Parameters

### 1. `-slack_margin <ns>`

**What it does:** The "safety cushion" of positive slack `repair_timing` insists every path achieves before moving on. A path barely-failing at −0.01 ns:

- `-slack_margin 0.02` → fix until it has +0.02 ns, then stop

- `-slack_margin 0.1` → keep buffering until +0.1 ns — 5× more aggressive

  

**Analogy:** A bridge rated for 10 tons. Your trucks weigh 9 tons. A larger margin demands larger safety buffer even when trucks already pass. More steel poured in = higher cost.

  

| ↑ Increase | ↓ Decrease |

|---|---|

| ✅ Robust against post-legalization regression | ✅ Less power, less Davg, less congestion |

| ❌ More buffers → leakage & dynamic power ↑ | ✅ Faster runtime |

| ❌ Davg ↑, Poverflow ↑, R ↑ | ❌ Risk of incomplete timing closure |

  

**Sweet spot for `aes_cipher_top`:** **0.01–0.02 ns**

  

---

  

### 2. `-repair_tns <percentage>`

**What it does:** What fraction of all violating paths get fixed per call. Default = only the worst path. `100` = fix every violating path.

  

**Analogy:** An ER triage system. Default = treat only the most critical patient. `100` = treat every patient in the room every round, even those with minor headaches. Thorough but expensive.

  

| ↑ Increase (toward 100) | ↓ Decrease (default) |

|---|---|

| ✅ Faster global TNS improvement | ✅ Fewer buffers, less power/Davg |

| ❌ Buffer count explodes, power/displacement hurt badly | ✅ Faster runtime |

| ❌ R ↑, Poverflow ↑ | ❌ TNS converges slowly, needs more passes |

  

**Sweet spot:** **25–50** — broad enough for real TNS gain, not so aggressive it floods the design.

  

---

  

### 3. `-setup` / `-hold` (split vs joint repair)

**What it does:** `-setup` fixes paths arriving too late (upsize/buffer). `-hold` fixes paths arriving too early (insert delay). Joint (no flag) tries both at once.

  

**Analogy:**

- **Setup** = letter arrives after the mailbox closes → make the messenger faster

- **Hold** = letter arrives before the mailbox opens → make the messenger walk slower (delay buffers)

  

**The conflict:** Delay buffers for hold can create new setup violations on other paths. Splitting avoids them fighting each other.

  

| Split (separate calls) | Joint (default, no flag) |

|---|---|

| ✅ No setup/hold oscillation | ✅ Single pass, less runtime |

| ❌ 2× the calls → more R penalty | ❌ Can oscillate when both types are severe |

  

**For `aes_cipher_top`:** Hold violations are minimal post-placement. Only split if `report_wns -hold` shows real hold issues.

  

---

  

### 4. `-skip_gate_cloning`

**What it does:** Disables duplication of a high-fanout driver cell to split its load across two copies.

  

**Analogy:** One teacher with 40 students gets overwhelmed (high fanout → slow signal). Clone the teacher → two classes of 20. This flag prevents that cloning.

  

| Skip cloning | Allow cloning (default) |

|---|---|

| ✅ No extra cells → less power, less Davg | ✅ Solves high-fanout timing efficiently |

| ❌ High-fanout nets stay slow, timing may not close | ❌ More cells → more power/displacement |

  

**Recommendation:** Keep enabled. AES has high-fanout control signals that need this.

  

---

  

### 5. `-skip_pin_swap`

**What it does:** Disables remapping logically-equivalent gate inputs to use faster timing arcs. **Zero new cells** — purely structural netlist rewiring.

  

**Analogy:** A two-lane toll booth has a fast EZPass lane and a slow cash lane. Pin-swap puts the time-critical car in the fast lane. Zero infrastructure cost.

  

| Skip pin swap | Allow pin swap (default) |

|---|---|

| ✅ No netlist changes | ✅ Free TNS improvement — no cells added |

| ❌ Leaves fast arcs unused, gives up free slack | ❌ Minor LEC complexity (handled by equiv_cells list) |

  

**Recommendation:** **Never skip this.** It's the highest ROI operation — free TNS with no power, no Davg, no congestion cost whatsoever.

  

---

  

### 6. `-sequence "<tokens>"`

**What it does:** The order in which sub-operations are tried on each violating path. Tokens: `pinswap`, `sizeup`, `buffer`, `split`.

  

**Analogy:** A repair toolkit — wrench (resize), tape (buffer), scissors+copy (clone), relabeling (pin swap). The sequence decides which tool to reach for first before escalating.

  

**Cost order (cheapest → most expensive):**

1. `pinswap` — zero cost, just rewires

2. `sizeup` — same footprint, upsizes in place

3. `buffer` — inserts new cells

4. `split` — clones a cell, most expensive

  

```tcl

repair_timing -slack_margin 0.02 -sequence "pinswap,sizeup,buffer,split" ;# recommended

```

  

| Expensive-first sequence | Cheap-first sequence |

|---|---|

| ✅ Timing fixed faster per path | ✅ Lower power, Davg, congestion |

| ❌ More new cells inserted upfront | ❌ Might not fix timing if cheap ops insufficient |

  

---

  

## Group 2 — `repair_design`

  

### 7. `repair_design` (run or skip)

**What it does:** Fixes cells that violate `.lib` DRC limits — slew, capacitance, fanout — by inserting buffers. Does **not** improve timing directly.

  

**Analogy:** Pre-race mechanical inspection. Doesn't make you faster, makes you legal. Run it or you'll get a penalty.

  

| Run it | Skip it |

|---|---|

| ✅ PERC score improves (fewer ERC violations) | ✅ Slightly faster |

| ✅ Cleaner netlist for repair_timing | ❌ ERC violations → PERC penalty |

  

**Recommendation:** **Always run this first.** PERC penalties almost always outweigh the small Runtime savings.

  

---

  

## Group 3 — DRC Constraint Overrides

  

These artificially tighten/loosen the rules beyond what the `.lib` specifies. **For ASAP7, the default rule of thumb is: don't override unless you've measured a specific benefit.**

  

### 8. `set_max_fanout <N> [current_design]`

**Analogy:** One radio operator can only talk to N crew before the signal gets garbled. Setting N=10 means extreme splitting of every moderately-loaded net.

  

**ASAP7 library default:** ~30–60 for standard buffers.

  

| Tighten (lower N) | Relax (higher N) |

|---|---|

| ✅ Fewer fanout ERC violations (PERC) | ✅ Fewer buffers, less power, less Davg |

| ❌ Massive cell count increase for AES data buses | ❌ More fanout violations (PERC) |

  

> **Warning:** Setting below library default for `aes_cipher_top` causes cell count explosion due to wide AES buses.

  

---

  

### 9. `set_max_capacitance <pF> [current_design]`

**Analogy:** A pump can only supply N taps before water pressure drops too low. Setting 0.15 pF means buffering everything — even nets the library itself considers fine.

  

**ASAP7 library default:** ~0.5–1.0 pF.

  

| Tighten (lower pF) | Relax (higher pF) |

|---|---|

| ✅ Fewer cap violations (PERC) | ✅ Fewer buffers, less power |

| ❌ Over-buffers netlist below library limits | ❌ More cap violations (PERC) |

  

> **Caution:** The 0.15 pF in `optimise2.tcl` is **below the library's actual limits** — this is why it scores worse. Don't go below library defaults.

  

---

  

### 10. `set_max_transition <ns> [current_design]`

**Analogy:** A light switch must snap ON/OFF within N nanoseconds or it's considered sluggish (a slew violation).

  

**ASAP7 library default:** ~0.3–0.5 ns.

  

| Tighten (lower ns) | Relax (higher ns) |

|---|---|

| ✅ Fewer slew violations (PERC) | ✅ Fewer buffers, less power |

| ❌ More buffer insertion on marginally-slow nets | ❌ More slew violations (PERC) |

  

---

  

## Group 4 — Parasitic Estimation

  

### 11. `estimate_parasitics -placement` vs `-global_routing`

**Analogy:** `-placement` = estimate trip time using straight-line distance. `-global_routing` = use the actual road map. Road map is more accurate but takes longer.

  

| Re-estimate before each repair pass | Estimate once |

|---|---|

| ✅ Optimizer sees fresh, accurate delay info → better decisions | ✅ Faster |

| ❌ Small overhead per call | ❌ Stale parasitics → wrong sizing choices |

  

**Rule:** Always call `estimate_parasitics -placement` before each `repair_timing` pass.

  

---

  

## Group 5 — Legalization

  

### 12. `detailed_placement` — when to call it

**Analogy:** After rearranging furniture, the professional mover slides overlapping pieces into valid spots. But moving things changes wire lengths → changes parasitics → timing can regress.

  

| Legalize mid-flow + repair again | Legalize once at end |

|---|---|

| ✅ Corrects issues before final output | ✅ Less total displacement (Davg) |

| ❌ More cell movement → higher Davg | ✅ Simpler flow, less R |

  

**Recommendation:** Legalize once at the end (only if `is_placement_legal` returns 0). Skip the post-legalization repair pass unless WNS shows regression.

  

---

  

## Group 6 — Iteration Count

  

### 13. Number of `repair_timing` passes

**Analogy:** Sculpting a statue. One chisel pass leaves it rough; two passes smooth it. But each pass costs time and risks over-sculpting.

  

```tcl

# Recommended: two passes with decreasing margin

repair_timing -slack_margin 0.03 ;# broad first pass

estimate_parasitics -placement

repair_timing -slack_margin 0.01 ;# precision second pass

```

  

| More passes | Fewer passes |

|---|---|

| ✅ Better TNS convergence | ✅ Less R penalty |

| ❌ R grows linearly | ❌ May leave TNS on the table |

| ❌ Risk of over-buffering after timing already closed | |

  

---

  

## Master Cheat Sheet

  

| Parameter | Safe Starting Value | Primarily Hits |

|---|---|---|

| `-slack_margin` | **0.01–0.02 ns** | SPPA, Power, Davg, R, Poverflow |

| `-repair_tns` | **25–50** | TNS vs Power/Davg/R trade-off |

| `-skip_pin_swap` | **omit (keep enabled)** | Free TNS — zero downside |

| `-skip_gate_cloning` | **omit (keep enabled)** | High-fanout paths |

| `-sequence` | `"pinswap,sizeup,buffer,split"` | Buffer insertion aggressiveness |

| `repair_design` | **Always run first** | PERC (ERC violations) |

| `set_max_fanout` | **Don't override** | PERC, Power, Davg |

| `set_max_capacitance` | **Don't override** | PERC, Power, Davg |

| `set_max_transition` | **Don't override** | PERC, slew violations |

| `estimate_parasitics` | **Before every repair pass** | Decision quality |

| `detailed_placement` | **Once, only if needed** | Davg |

| Iterations | **1–2 passes** | R vs TNS trade-off |