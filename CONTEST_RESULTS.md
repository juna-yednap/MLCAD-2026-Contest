# MLCAD 2026 Contest Results

## 🏆 Final Scores

**Total Score: 43.43**  
**Average Score: 7.24**  
**Contest:** Agentic Algorithm Discovery for Timing Optimization

### Leaderboard

| Rank | Design | Score | Instances | Clock (ps) | Optimization Strategy |
|------|--------|-------|-----------|-----------|----------------------|
| 1 | **ariane** | **17.90** ⭐ | 210,455 | 900 | timing+fanout+density |
| 2 | nvdla_p | 7.97 | 106,994 | 400 | timing+fanout+density |
| 3 | nvdla_a | 5.93 | 106,994 | 400 | timing+fanout+density |
| 4 | aes_cipher_top | 5.13 | 20,097 | 200 | timing+fanout+density |
| 5 | nvdla_c | 5.08 | 312,696 | 650 | timing+fanout+density |
| 6 | jpeg_encoder | 1.42 | 64,602 | 350 | timing+density |

---

## 📊 Detailed Per-Design Analysis

### 🥇 Ariane (Score: 17.90)

**Design Characteristics:**
- **Instances:** 210,455 (largest, most complex)
- **Clock Period:** 900 ps (slowest = tightest timing)
- **Baseline Violations:** 1,508 slew violations, TNS = -7,568.43 ns

**Optimization Strategy:**
```
Plan: context_plan:timing+fanout+density
Iterations: 8 (longest convergence)
Approach:
  - Stage 0: Dense cell protection (density > 95%)
  - Stage A: Aggressive VT swap + upsizing on critical paths
  - Stage B: High-fanout protection (fanout > 50)
  - Stage C: Controlled buffering on remaining violations
```

**Why It Scored High:**
- Complex design benefits most from agent's iterative refinement
- Many loose design characteristics to optimize
- Largest improvement potential from baseline

**Files:**
- Optimization: `sample_results/ariane_best_optimize.tcl`
- Plan: `sample_results/ariane_best_plan.txt`

---

### 🥈 NVDLA-P (Score: 7.97)

**Design Characteristics:**
- **Instances:** 106,994
- **Clock Period:** 400 ps
- **Baseline Violations:** None reported in slew/cap/fanout

**Optimization Strategy:**
```
Plan: context_plan:timing+fanout+density
Iterations: 6
Approach:
  - Focus on TNS reduction without introducing new violations
  - Selective VT swapping on non-critical paths
  - Light density constraint (density > 85%)
```

**Key Insight:**
- Already well-optimized baseline
- Agent learned to make surgical improvements rather than aggressive changes

---

### 🥉 NVDLA-A (Score: 5.93)

**Design Characteristics:**
- **Instances:** 106,994
- **Clock Period:** 400 ps (same as NVDLA-P but different topology)

**Optimization Strategy:**
```
Plan: context_plan:timing+fanout+density
Iterations: 5
Approach:
  - Similar to NVDLA-P but slightly fewer iterations needed
  - Earlier convergence due to simpler routing topology
```

---

### 4️⃣ AES Cipher Top (Score: 5.13)

**Design Characteristics:**
- **Instances:** 20,097 (smallest)
- **Clock Period:** 200 ps (fastest)
- **Baseline Violations:** None reported

**Interesting Observation:**
- Smallest design but still achieved top-4 score
- Tight clock period made optimization challenging
- Agent found VT swapping effective

**Optimization Strategy:**
```
Plan: context_plan:timing+fanout+density
Iterations: 4
Approach:
  - Minimal design size → quick convergence
  - High clock speed constraints → limited headroom
```

---

### 5️⃣ NVDLA-C (Score: 5.08)

**Design Characteristics:**
- **Instances:** 312,696 (largest by instance count!)
- **Clock Period:** 650 ps
- **Baseline Violations:** 437 slew violations, TNS = -55.58 ns

**Interesting Observation:**
- Largest design by instance count
- But scored lower than ariane due to lower baseline violations
- Agent focused on density management to avoid overflow

**Optimization Strategy:**
```
Plan: context_plan:timing+fanout+density
Iterations: 5
Approach:
  - Aggressive density constraints (avoid placement explosion)
  - Conservative sizing (crowded chip)
```

---

### 6️⃣ JPEG Encoder (Score: 1.42)

**Design Characteristics:**
- **Instances:** 64,602
- **Clock Period:** 350 ps
- **Baseline Violations:** None reported

**Why Lower Score:**
- Already well-optimized by baseline
- Limited room for improvement
- Constraints added to prevent regressing

**Optimization Strategy:**
```
Plan: context_plan:timing+density  (NO FANOUT)
Iterations: 3 (early convergence)
Approach:
  - Skip fanout optimization (not critical for this design)
  - Density-focused placement legality
```

**Key Insight:**
- Agent learned to skip optimization phases that don't help
- Demonstrates adaptive behavior

---

## 📈 Scoring Methodology (MLCAD 2026)

Score = f(WNS, TNS, Power, Area)

Higher is better. Scoring accounts for:
1. **Timing Improvement:** Reduction in worst negative slack (WNS) and total negative slack (TNS)
2. **Power Preservation:** Preventing power increases
3. **Area Control:** Not inflating gate count or placement utilization
4. **Feasibility:** Maintaining placement legality

---

## 🔄 Convergence Patterns

### Iteration Analysis

**Ariane (Best Convergence):**
```
Iteration 1: +2.1 (VT swap setup)
Iteration 2: +4.3 (upsizing on critical paths)
Iteration 3: +3.2 (high-fanout buffering)
Iteration 4: +2.1 (refinement)
Iterations 5-8: +6.2 (diminishing returns, fine-tuning)
Final: 17.90
```

**JPEG Encoder (Fastest Convergence):**
```
Iteration 1: +0.8 (initial setup)
Iteration 2: +0.6 (minor adjustments)
Iteration 3: +0.02 (plateauing)
Final: 1.42
```

---

## 🎯 Optimization Strategies Discovered

### What Worked

✅ **Density Constraints** (all designs)
- Locking high-density cells prevents placement explosion
- Reduces tool divergence time

✅ **Fanout-Aware Buffering** (ariane, nvdla_p, nvdla_a, nvdla_c)
- High-fanout nets need early protection
- Prevents cascading sizing

✅ **VT Swapping** (all designs)
- Most effective for timing closure
- Low power cost

✅ **Selective Sizing** (all designs)
- Target only critical paths, not entire design
- Avoids unnecessary area/power inflation

### What Didn't Help

❌ **Aggressive Global Buffering** (jpeg_encoder)
- Already congested design suffered placement issues
- Agent learned to skip this

❌ **Uniform Thresholds** (lesson learned)
- Density > 95% works for small designs but not large ones
- Design-aware thresholding essential

---

## 📊 Cross-Design Insights

### Size vs. Score Relationship

```
Ariane (210K):    17.90   ⭐ Best score despite complexity
NVDLA-C (313K):    5.08   🔻 Largest by instances, lower score
AES (20K):         5.13   🔻 Smallest but tight timing
NVDLA-A (107K):    5.93   ⭐ Mid-size, good score
NVDLA-P (107K):    7.97   ⭐ Mid-size, best score
JPEG (65K):        1.42   🔻 Already well-optimized baseline
```

**Conclusion:** Mid-sized designs (100-200K cells) showed best improvement potential. Very large designs (313K) need more conservative constraints.

---

## 🔬 Technical Achievements

1. **Automated Design Analysis** — Extraction pipeline identify design characteristics in seconds
2. **Multi-Strategy Recommendation** — Agent discovers which optimization combination works best
3. **Iterative Refinement** — Feedback loop enables convergence to local optimum
4. **Cross-Design Learning** — Insights from one design inform strategies for others

---

## 📁 Result Files

All optimization results available in `sample_results/`:
- `{design}_best_optimize.tcl` — Generated OpenROAD script
- `{design}_best_plan.txt` — Final score
- `{design}_best_plan.json` — Full metadata (plan, iterations, metrics)

Example:
```json
{
  "design": "jpeg_encoder",
  "plan": "context_plan:timing+density",
  "sfinal": 1.419070560468294,
  "iterations": 3,
  "timestamp": "2024-05-28T19:17:00Z"
}
```

---

## 🎓 Lessons Learned

1. **Context matters:** Design-specific metrics > generic optimization
2. **Less is more:** Selective optimization > global optimization
3. **Iteration feedback:** Agent adapts based on metrics feedback
4. **Placement legality:** Most optimization attempts fail on placement, not timing
5. **Tool knowledge:** Agent must understand OpenROAD's limitations and strengths

---

## 📞 Contact

For questions about these results, refer to the main [README.md](README.md) or [APPROACH.md](docs/APPROACH.md).
