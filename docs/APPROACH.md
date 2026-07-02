# Technical Approach: LLM-Driven Agentic Algorithm Discovery

## Overview

This document explains the technical architecture and decision-making process for using an LLM agent to autonomously discover design-specific timing optimization strategies.

---

## Problem Statement

**Traditional timing optimization:**
- Fixed heuristics applied uniformly (e.g., "always increase buffer strength")
- No adaptation to design characteristics
- Limited to predefined optimization sequences

**Our challenge:**
- Discover design-specific optimization strategies automatically
- Adapt to different chip complexities and constraints
- Improve PPA without manual tuning

---

## Architecture

### 1. Design Extraction Pipeline

**Goal:** Convert raw DEF/netlist into actionable metrics

```
DEF File
   ↓
OpenROAD (query)
   ↓
Extraction Scripts (Python)
   ├─ extract_fanout.py      → fanout.csv
   ├─ extract_power_density.py → power_*.csv
   └─ extract_dense_cells.py   → density.csv
   ↓
CSV Database
   ↓
LLM Agent (input)
```

**Key Metrics:**

| Metric | Source | Use Case |
|--------|--------|----------|
| Fanout | `fanout.csv` | Identify high-fanout nets needing buffering |
| Cell Density | `cell_density.csv` | Lock congested regions |
| Internal Power | `instance_internal_power.csv` | Prevent upsizing power-hungry cells |
| Leakage Power | `instance_leakage_power.csv` | Preserve low-Vt cells |

### 2. LLM Agent: Multi-Iteration Loop

**Framework:** LangChain + LanGraph (agentic workflow)

```python
# Pseudocode
while iteration < max_iterations:
    # Read current state
    design_analysis = extract_metrics()
    openroad_report = read_latest_report()
    
    # LLM decides next action
    action = llm.decide(design_analysis + openroad_report)
    # e.g., "Apply VT swap to cells X, Y, Z"
    
    # Execute decision
    tcl_script = generate_tcl(action)
    score = run_openroad(tcl_script)
    
    # Check convergence
    if score <= best_score:
        break
    best_score = score
    iteration += 1
```

**LLM Inputs:**
```
System Prompt:
  "You are an EDA optimization agent. Your goal is to improve 
   PPA metrics using OpenROAD resizer commands. You can:
   - Apply VT swap to specific cells
   - Upsizing critical paths
   - Add buffers to high-fanout nets
   - Lock congested regions"

Context:
  {
    "design_name": "ariane",
    "baseline_wns": -0.941,  // Current worst slack
    "baseline_tns": -7568.43,  // Total negative slack
    "high_fanout_nets": [net1, net2, ...],
    "dense_cells": [cell1, cell2, ...],
    "previous_attempts": [...]
  }

Query:
  "What optimization strategy should I apply next?"
```

**LLM Outputs:**
```
"Based on the metrics, ariane has:
 - 1,508 slew violations (critical)
 - High fanout on DCT datapath
 - 95%+ density in core region
 
 Recommendation:
 1. Apply VT swap to path_A (reduce slew)
 2. Add buffer to net_fanout_100 (reduce loading)
 3. Constrain density > 90% (prevent overflow)
 
 TCL commands to execute:
 - set_fanout_dont_touch ...
 - repair_timing -vt_swap ...
 - repair_timing -buffer ..."
```

### 3. Smart Constraints: Data → OpenROAD

**File:** `agent_optimization_helpers.tcl`

Converts extracted metrics into OpenROAD constraints:

```tcl
# High-level API (agent calls these)
set_dense_dont_touch -design <name> -above <threshold>
  → Prevents resizer from modifying cells in dense regions

set_fanout_dont_touch -design <name> -above <fanout_limit>
  → Prevents upsizing high-fanout net drivers

set_internal_power_dont_touch -design <name> -above <power_uW>
  → Prevents upsizing cells that already burn internal power
```

**Flow:**
```
CSV Data (density.csv)
    ↓
Parse by threshold (density > 85%)
    ↓
Extract cell names (cell_1, cell_2, ...)
    ↓
Generate OpenROAD command
    ↓ set_dont_touch [get_cells {cell_1 cell_2 ...}]
    ↓
Execute in (next iteration)
```

---

## Optimization Strategy Discovery

### How the Agent Learns

**Iteration 1: Reconnaissance**
```
Agent reads metrics → observes timing + placement + power
→ Suggests conservative strategy (dense cell protection)
```

**Iteration 2-5: Aggressive Optimization**
```
Agent reads: "Score improved! TNS still negative."
→ Suggests: "Increase VT swap aggressiveness"
→ Applies: More cells targeted for VT swap
```

**Iteration 6+: Fine-tuning**
```
Agent reads: "Score plateauing, violations still exist"
→ Suggests: "Targeted buffering + density locks"
→ Applies: Surgical fixes instead of global changes
```

### Design-Specific Strategies

**Ariane (Large, Complex):**
```
Discovered Strategy: timing+fanout+density (8 iterations)
1. Dense cell protection (prevent runaway placement)
2. Aggressive VT swap on critical paths
3. Selective buffering on high-fanout nets
4. Refinement iterations
→ Best for complex designs: adaptive + exploratory
```

**NVDLA-A (Mid-size, Already Good):**
```
Discovered Strategy: timing+fanout+density (5 iterations)
1. Light density constraint
2. Moderate VT swap
3. Limited buffering
→ Best for well-optimized baselines: conservative approach
```

**JPEG Encoder (Pre-optimized):**
```
Discovered Strategy: timing+density (3 iterations, NO fanout)
1. Density management only (already good timing)
2. Skip fanout optimization (doesn't help)
3. Quick convergence
→ Best for already-optimized: identify non-critical phases
```

---

## Tool Integration: OpenROAD Commands

### Core Resizer Commands Used

1. **VT Swap** (via `repair_timing -sequence vt_swap`)
   - Change cells to Low-Vt for speed or High-Vt for power
   - Most effective for timing closure
   - Cost: minor power increase offset by reduced sizing

2. **Cell Sizing** (via `repair_timing -sequence sizeup`)
   - Upsizing critical path cells
   - Target: critical paths only (via `set_dont_touch`)
   - Effect: reduces delay at cost of power + area

3. **Buffering** (via `repair_timing -sequence buffer`)
   - Insert buffers on high-fanout nets
   - Stage driven by constraint extraction
   - Effect: reduces transition time (slew violations)

4. **Swapping** (via `repair_timing -sequence swap`)
   - Replace cells with better equivalents from library
   - Often combined with VT swap + sizing

5. **Placement Legalization** (via `detailed_placement`)
   - Move cells to valid positions after upsizing
   - Required to avoid penalty in scoring

### Constraint-Setting Flow

```tcl
# Generated by agent_v4.py based on LLM decision

# Stage 0: Design repair with constraints
set_opt_config -limit_sizing_area 1.25 -limit_sizing_leakage 1.25
repair_design -slew_margin 0.0 -cap_margin 0.0

# Stage A: Main optimization with smart constraints
set_dense_dont_touch -design jpeg_encoder -above 85.0
set_fanout_dont_touch -design jpeg_encoder -above 50
repair_timing -setup -repair_tns 10 -max_passes 5 \
  -sequence "vt_swap,sizeup,swap" -skip_gate_cloning

# Stage B: Strength optimization
repair_timing -setup -repair_tns 5 -max_passes 3 \
  -sequence "vt_swap,sizeup,swap"

# Stage C: Final buffering (if needed)
unset_dont_touch [get_cells *]
repair_timing -setup -repair_tns 5 -max_passes 3 \
  -sequence "buffer"

# Finalization
detailed_placement
write_def
```

---

## State Management: AgentState

**LanGraph StateGraph tracks:**

```python
class AgentState:
    # Design info
    design_name: str
    max_iterations: int
    iteration: int
    
    # Current metrics
    design_analysis: str          # Design characteristics
    metrics_summary_text: str     # Current WNS/TNS/Power/Area
    metrics_delta: dict           # Change from last iteration
    
    # History tracking
    iteration_history: list       # { strategy, score, metrics }
    best_sfinal: float
    best_tcl: str
    evaluation_feedback: str      # Latest OpenROAD report
    
    # Convergence check
    done: bool                    # Stop condition?
    messages: Sequence[BaseMessage]  # LLM chat history
```

**Convergence Stopping Criteria:**
1. Score plateaus (< 1% improvement 3 iterations in a row)
2. Max iterations reached
3. LLM reports "no further improvements possible"

---

## LLM Model Selection

**Tested Model:** Moonshotai Kimi-k2.5

**Why Kimi?**
- Strong reasoning about EDA/optimization constraints
- Efficient context handling (long context windows)
- Reliable TCL code generation
- Cost-effective via OpenRouter API

**Compatibility:**
- Approach works with any LLM (GPT-4, Claude, etc.)
- Prompt engineering key to good decisions
- Could benchmark multiple models

---

## Extraction Implementation Details

### extract_fanout.py
```python
# 1. Call OpenROAD with extract_fanout.tcl
# 2. Parse raw fanout_data.txt
# 3. Output CSV: name, fanout_count, is_critical

# Process input to identify high-fanout nets:
#   fanout > threshold → mark for don't touch
```

### extract_power_density.py
```python
# 1. Query placement metadata from DEF
# 2. Calculate cell-level power from OpenROAD reports
# 3. Compute placement density: power / area
# 4. Output CSV: cell_name, placement_density, power_uW

# Use in constraints:
#   density > 85% → set_dont_touch (prevent resizing in congestion)
```

### extract_dense_cells.py
```python
# 1. Parse DEF file for cell locations + sizes
# 2. Divide die area into grid cells (1um x 1um)
# 3. Count cells per grid → density map
# 4. Output CSV: cell_name, local_grid_density

# Use in constraints:
#   high_density regions → prevent large cell insertions
```

---

## Feedback Loop: Metrics → LLM Decision

**Example: Ariane Iteration 3**

```
OpenROAD Report (after iteration 2):
  WNS: -0.523 (improved from -0.941)
  TNS: -3200 (improved from -7568)
  Cell Count: +5% (acceptable)
  Power: +2% (acceptable)

Agent's Interpretation:
  ✅ Progress! But still -3200 TNS
  → More timing violations exist
  → High-fanout nets still problematic

Agent's Decision for Iteration 3:
  "Timing improved but not enough. Next, focus on high-fanout nets.
   I'll constrain any net with fanout > 50 to prevent further sizing."
  
Generated TCL:
  set_fanout_dont_touch -design ariane -above 50
  repair_timing -buffer -max_passes 3
```

---

## Failure Cases & Mitigations

### Issue 1: Placement Legality
**Problem:** Upsizing cells causes placement overflow
**Solution:** Constraint dense cells with `set_dense_dont_touch -above 85.0`

### Issue 2: Score Regressing
**Problem:** Aggressive buffering inflates area/power
**Solution:** Agent learns to switch strategies, track `best_sfinal` independently

### Issue 3: Loss of Convergence
**Problem:** Agent suggests changes that don't improve score
**Solution:** Implement stopping criteria; track iterations in `iteration_history`

### Issue 4: TCL Syntax Errors
**Problem:** LLM generates invalid OpenROAD commands
**Solution:** Validate generated TCL before execution; provide command reference in prompt

---

## Performance Metrics

### Execution Time
```
Extraction:        ~30 seconds
LLM Query:         ~2-5 seconds (depends on model)
OpenROAD Execution: ~5-15 minutes (design-dependent)
Per Iteration:     ~10-20 minutes total
Full Optimization: ~60-160 minutes (6-8 iterations)
```

### Scalability
```
Design Size | Extraction | Agent | OpenROAD | Total
20K cells   |  <1s       | ~2s   | ~5min    | 5-10min
65K cells   |  ~5s       | ~3s   | ~8min    | 10-15min
107K cells  |  ~8s       | ~3s   | ~12min   | 15-20min
210K cells  |  ~10s      | ~4s   | ~20min   | 25-30min
313K cells  |  ~12s      | ~4s   | ~25min   | 30-40min
```

---

## Future Improvements

1. **Multi-Design Learning:** Train on contest designs to predict optimal strategy for new design
2. **Constraint Optimization:** Learn threshold values (density > 85% vs. 90%?) automatically
3. **Parallel Exploration:** Spawn multiple LLM agents exploring different strategies in parallel
4. **Tool Integration:** Direct OpenROAD Python API instead of TCL generation
5. **Reinforcement Learning:** Use contest scores as reward signal to fine-tune LLM prompts

---

## References

- **LangChain:** https://python.langchain.com/
- **LanGraph:** https://langchain-ai.github.io/langgraph/
- **OpenROAD:** https://openroad.tools/
- **MLCAD 2026:** https://github.com/ASU-VDA-Lab/MLCAD26-Contest-Scripts-Benchmarks

---

## See Also

- [Main README](../README.md) — Project overview
- [Contest Results](../CONTEST_RESULTS.md) — Results & scoring
- [Agent Helpers](agent_optimization_helpers_README.md) — Constraint reference
