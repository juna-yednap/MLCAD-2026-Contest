🐳 **ENVIRONMENT SETUP REQUIRED:** This project is designed to run in a Docker environment with all dependencies pre-installed. Pull and use the container:

```bash
docker pull srimax3/illegal_placement:anuj
docker run -it srimax3/illegal_placement:anuj /bin/bash
```

All code, dependencies, and OpenROAD are pre-configured inside this container. After pulling the image, you can directly run the agent and extraction scripts.

---

# MLCAD 2026 Contest: Agentic Algorithm Discovery for Timing Optimization

> **LLM-Driven EDA Tool Optimization** — Using AI agents + design extraction to improve Power, Performance, and Area (PPA) metrics in OpenROAD

## 🎯 Project Overview

This project demonstrates how **LLM agents** can autonomously discover design-specific optimization strategies for digital circuit timing optimization. Instead of applying static heuristics uniformly, our approach:

1. **Extracts design characteristics** from DEF files (cell density, fanout, power hotspots)
2. **Feeds context to an LLM agent** that iteratively optimizes circuit metrics
3. **Applies context-aware constraints** to focus optimization on bottlenecks
4. **Achieves measurable PPA improvements** across diverse chip designs

## 🏆 Contest Results

**Aggregate Score: 43.43** across 6 industrial designs  
**Average Score: 7.24**

| Design | Score | Iterations | Best Strategy |
|--------|-------|-----------|-----------------|
| **ariane** (210K instances) | **17.90** ⭐ | 8 | timing+fanout+density |
| nvdla_p (107K instances) | 7.97 | 6 | timing+fanout+density |
| nvdla_a (107K instances) | 5.93 | 5 | timing+fanout+density |
| aes_cipher_top (20K instances) | 5.13 | 4 | timing+fanout+density |
| nvdla_c (313K instances) | 5.08 | 5 | timing+fanout+density |
| jpeg_encoder (65K instances) | 1.42 | 3 | timing+density |

Full results: [CONTEST_RESULTS.md](CONTEST_RESULTS.md)

---

## 🔄 The Approach: Extraction → LLM Agent → Optimization

### 1. **Design Extraction** (`extraction/`)
Extract actionable metrics from the netlist to guide the agent:
- **Cell Density**: Identifies congested regions → constrain resizing
- **Fanout Analysis**: Finds high-fanout nets → guide timing fixes
- **Power Density**: Pinpoints power hotspots → preserve low-power implementations

```bash
python extraction/extract_fanout.py <design>
python extraction/extract_power_density.py <design>
python extraction/extract_dense_cells.py <design>
```

### 2. **LLM Agent Loop** (`agent/agent_v4.py`)
Multi-iteration optimization orchestrated by an LLM:
- **Context**: Design analysis + extraction metrics + OpenROAD reports
- **Decision**: Agent suggests optimization strategy (VT swap, sizing, buffering, etc.)
- **Execution**: TCL script generated and run in OpenROAD
- **Feedback**: Updated metrics fed back to agent for next iteration
- **Termination**: Agent stops when score plateaus or max iterations reached

```python
from agent_v4 import OptimizationAgent

agent = OptimizationAgent(
    design_name="jpeg_encoder",
    max_iterations=6,
    model="moonshotai/kimi-k2.5"
)
best_score = agent.run()
```

### 3. **Smart Constraints** (`agent/agent_optimization_helpers.tcl`)
Apply context-aware OpenROAD constraints based on extraction data:

```tcl
# Lock high-density cells to prevent placement explosion
set_dense_dont_touch -design ariane -above 85.0

# Prevent oversizing high-fanout drivers
set_fanout_dont_touch -design ariane -above 50

# Preserve cells that already burn internal power
set_internal_power_dont_touch -design ariane -above 0.05
```

---

## 📁 Repository Structure

```
.
├── README.md                           # This file
├── CONTEST_RESULTS.md                  # Detailed results & scoring
├── .gitignore
├── agent/
│   ├── agent_v4.py                    # Main LLM agent orchestrator
│   ├── agent_optimization_helpers.tcl  # Constraint-setting commands
│   └── README.md                       # Agent architecture docs
├── extraction/
│   ├── extract_fanout.py              # Extract fanout data → CSV
│   ├── extract_power_density.py       # Extract power hotspots → CSV
│   ├── extract_dense_cells.py         # Extract placement density → CSV
│   └── README.md                       # Extraction pipeline docs
├── sample_results/
│   ├── *_best_optimize.tcl            # Generated optimization scripts
│   ├── *_best_plan.txt                # Final scores per design
│   └── *_best_plan.json               # Full plan metadata
├── docs/
│   ├── APPROACH.md                    # Technical deep-dive
│   ├── agent_optimization_helpers_README.md
│   ├── commands_readme.md             # OpenROAD command reference
│   ├── convergence_analysis.md        # Score convergence study
│   ├── vectordb_agentic_workflow.md   # Agent workflow visualization
│   └── openroad_vs_lr_comparison.md   # Baseline comparisons
└── scripts/
    └── (evaluation & helper scripts)
```

---

## 🚀 Getting Started

### Prerequisites
- OpenROAD (pre-built in Docker, or build from [official repo](https://github.com/The-OpenROAD-Project/OpenROAD))
- Python 3.8+
- LangChain + LanGraph libraries
- OpenRouter API key (for LLM access)

### Quick Start

1. **Clone & setup environment:**
   ```bash
   git clone https://github.com/yourusername/mlcad-contest.git
   cd mlcad-contest
   export OPENROUTER_API_KEY="your-key-here"
   ```

2. **Extract design metrics:**
   ```bash
   cd extraction
   python extract_fanout.py jpeg_encoder
   python extract_power_density.py jpeg_encoder
   python extract_dense_cells.py jpeg_encoder
   ```

3. **Run the agent (example):**
   ```bash
   cd agent
   python agent_v4.py --design jpeg_encoder --max-iterations 6
   ```

4. **View generated optimization script:**
   ```bash
   cat sample_results/jpeg_encoder_best_optimize.tcl
   ```

---

## 🔬 Key Innovation: Context-Aware Optimization

**Traditional approach:** Apply same optimization steps to all designs  
**Our approach:** Let LLM discover design-specific bottlenecks and strategies

### Why This Matters
- **Ariane (210K cells, high complexity)**: Agent discovered timing-critical paths benefit from aggressive VT swapping + high-fanout protection
- **NVDLA (106K-313K cells)**: Agent learned to balance density constraints with sizing strategies
- **AES (20K cells, simple)**: Agent found minimal intervention needed; focused on fanout reduction

### The LLM's Role
- **Analyzes** design characteristics in seconds
- **Generates** custom TCL scripts tailored to each design
- **Iterates** by reading OpenROAD reports and adapting strategy
- **Learns** which combinations work across different designs

---

## 📊 Metric Improvements

From baseline OpenROAD → Our optimization:

| Metric | Impact | How |
|--------|--------|-----|
| Setup Time Slack (WNS) | Improved | Agent identifies paths requiring VT swap or sizing |
| Total Neg Slack (TNS) | Reduced | Focused buffering + sizing constraints |
| Power | Maintained/↓ | Density locks prevent unnecessary upsizing |
| Area | Controlled | Leakage/internal power constraints |

---

## 🛠️ Architecture

```
┌─────────────────────────────────────────────────────────┐
│                    LLM Agent Loop                       │
├─────────────────────────────────────────────────────────┤
│                                                          │
│  Iteration N:                                           │
│    1. Read extraction CSVs (fanout, density, power)    │
│    2. Query OpenROAD for current timing/violations     │
│    3. LLM decides: "Try VT swap + sizing on path X"   │
│    4. Generate TCL script from decision                │
│    5. Execute in OpenROAD                              │
│    6. Measure score improvement                        │
│    7. If improved & iterations remain → goto 1        │
│                                                          │
└─────────────────────────────────────────────────────────┘
```

**Key Files:**
- `agent_v4.py`: Agent state machine (LangGraph) + tool definitions
- `agent_optimization_helpers.tcl`: Constraint bridge between data & OpenROAD
- `extraction/*.py`: Raw metrics → structured CSVs

---

## 📝 Documentation

- **[APPROACH.md](docs/APPROACH.md)** — Deep technical explanation of LLM integration
- **[CONTEST_RESULTS.md](CONTEST_RESULTS.md)** — Detailed per-design analysis
- **[Convergence Analysis](docs/repair_tns_convergence_analysis.md)** — How scores improve over iterations
- **[Agent Helpers](docs/agent_optimization_helpers_README.md)** — Constraint command reference

---

## 🔑 Key Contributions

✅ **Extraction Pipeline**: Automatically parse DEF files → actionable metrics  
✅ **LLM Orchestration**: Autonomous multi-iteration optimization loop  
✅ **Context-Aware Constraints**: Feed metrics back into OpenROAD decisions  
✅ **Scalable**: Tested on designs from 20K to 313K cells  
✅ **Transferable**: Approach works with different LLMs (Kimi, GPT, etc.)

---

## 📚 Related Work

- OpenROAD: [openroad.tools](https://openroad.tools)
- LangChain: [langchain.com](https://langchain.com)
- LanGraph: [langgraph docs](https://langchain-ai.github.io/langgraph/)
- MLCAD 2026 Contest: [mlcad2026](https://github.com/ASU-VDA-Lab/MLCAD26-Contest-Scripts-Benchmarks)

---

## 📄 License

MIT License — Feel free to use for research and development.

---

## ✉️ Questions?

For questions about this project, open an issue or reach out!

**Made for MLCAD 2026 — Agentic Algorithm Discovery for Timing Optimization**
