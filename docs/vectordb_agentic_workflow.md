# Using the rsz VectorDB in an Agentic Workflow to Optimize OpenROAD Runtime

## What the VectorDB Actually Is

The VectorDB indexes **all 263 chunks** of the OpenROAD **rsz (Resizer) module's C++ source** — the exact code that executes when you call `repair_design` and `repair_timing` in your `optimize.tcl`. It uses sentence-transformer embeddings + FAISS for semantic search over these chunks.

### Indexed Files (Key ones for runtime optimization)

| File | Size | Role |
|------|------|------|
| [Resizer.cc](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/Resizer.cc) | 203KB | Master orchestrator — all entry points |
| [Rebuffer.cc](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/Rebuffer.cc) | 80KB | Buffer tree optimization (biggest runtime sink) |
| [RepairDesign.cc](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/RepairDesign.cc) | 78KB | `repair_design` implementation |
| [RepairSetup.cc](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/RepairSetup.cc) | 44KB | `repair_timing -setup` implementation |
| [RepairHold.cc](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/RepairHold.cc) | 29KB | `repair_timing -hold` implementation |
| [BaseMove.cc](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/BaseMove.cc) | 32KB | Base class for all optimization moves |
| [SizeUpMove.cc](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/SizeUpMove.cc) | — | Gate upsizing logic |
| [BufferMove.cc](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/BufferMove.cc) | — | Buffer insertion logic |
| [CloneMove.cc](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/CloneMove.cc) | — | Gate cloning logic |
| [VTSwapMove.cc](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/VTSwapMove.cc) | — | Threshold voltage swapping |

---

## The Agentic Workflow Loop

Here's how to integrate the VectorDB into an automated optimization cycle:

```mermaid
graph TD
    A[1. Profile OpenROAD Run] --> B[2. Identify Slow Functions]
    B --> C[3. Query VectorDB for Relevant Code]
    C --> D[4. Analyze Code for Optimization Opportunities]
    D --> E[5. Modify C++ Source]
    E --> F[6. Rebuild OpenROAD]
    F --> G[7. Run optimize.tcl + evaluate_and_score.sh]
    G --> H{8. Score Improved?}
    H -->|Yes| I[Keep Changes, Try Next Bottleneck]
    H -->|No| J[Revert, Try Different Approach]
    I --> A
    J --> C
```

---

## Step-by-Step Guide

### Step 1: Build or Verify the VectorDB

A pre-built DB already exists at `contestant_files/rsz_vectordb/`. To rebuild (e.g., after modifying source):

```bash
python3 contestant_files/vectordb_tools/build_rsz_vectordb.py \
  --src-dir OpenROAD/src/rsz/src \
  --out-dir contestant_files/rsz_vectordb
```

> [!TIP]
> After every C++ modification, **rebuild the VectorDB** so queries reflect your latest code.

### Step 2: Query the VectorDB to Find Relevant Code

The query script performs semantic search. Here are the **strategic queries** for runtime optimization:

#### Find code controlling the main optimization loop
```bash
python3 contestant_files/vectordb_tools/query_rsz_vectordb.py \
  --db-dir contestant_files/rsz_vectordb \
  --query "repair setup timing iteration loop max_passes termination" \
  --top-k 10
```

#### Find rebuffering/buffer-tree code (typically the biggest runtime cost)
```bash
python3 contestant_files/vectordb_tools/query_rsz_vectordb.py \
  --db-dir contestant_files/rsz_vectordb \
  --query "rebuffer buffer tree fanout wire length recursive" \
  --top-k 10
```

#### Find early-exit and convergence conditions
```bash
python3 contestant_files/vectordb_tools/query_rsz_vectordb.py \
  --db-dir contestant_files/rsz_vectordb \
  --query "terminate progress decreasing slack bail out break" \
  --top-k 10
```

#### Find the move sequence / move ordering logic
```bash
python3 contestant_files/vectordb_tools/query_rsz_vectordb.py \
  --db-dir contestant_files/rsz_vectordb \
  --query "move sequence size up swap pins clone buffer unbuffer" \
  --top-k 8
```

#### Find parasitic estimation update calls (expensive recalculations)
```bash
python3 contestant_files/vectordb_tools/query_rsz_vectordb.py \
  --db-dir contestant_files/rsz_vectordb \
  --query "estimate parasitics update incremental recalculate" \
  --top-k 8
```

### Step 3: Parse VectorDB Results Programmatically

The query outputs JSON. Here's how to use it in a Python agent:

```python
import subprocess, json

def query_vectordb(query: str, top_k: int = 10) -> list[dict]:
    """Query the rsz VectorDB and return relevant code chunks."""
    result = subprocess.run(
        [
            "python3", "contestant_files/vectordb_tools/query_rsz_vectordb.py",
            "--db-dir", "contestant_files/rsz_vectordb",
            "--query", query,
            "--top-k", str(top_k),
        ],
        capture_output=True, text=True,
        cwd="/root/MLCAD26-Contest-Scripts-Benchmarks"
    )
    data = json.loads(result.stdout)
    return data["results"]

def get_full_code(file_path: str, start_line: int, end_line: int) -> str:
    """Read the actual source lines for a chunk."""
    with open(file_path) as f:
        lines = f.readlines()
    return "".join(lines[start_line - 1 : end_line])

# Example: Find where the optimization loop terminates
results = query_vectordb("terminate progress decreasing slack bail out")
for r in results[:5]:
    print(f"Score: {r['score']:.3f}  {r['file_path']}:{r['start_line']}-{r['end_line']}")
    code = get_full_code(r["file_path"], r["start_line"], r["end_line"])
    # Feed this code to an LLM for analysis...
```

### Step 4: Concrete Optimization Targets

Based on my analysis of the indexed source, here are the **highest-impact runtime optimization** targets your agent should query for:

#### Target A: Reduce `max_passes` / `max_iterations` in `repair_timing`

The TCL command at [Resizer.tcl:335](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/Resizer.tcl#L335) defaults to `max_passes = 10000`. You can control this **without C++ changes**:

```tcl
# In your optimize.tcl — much faster with bounded iterations
repair_timing -setup -max_passes 500 -max_iterations 2000 -verbose
```

> [!IMPORTANT]
> This is the **easiest win** — no rebuild needed. The `-max_iterations` flag (line 340-343 of Resizer.tcl) caps the total opto iterations across all endpoints.

#### Target B: Skip expensive moves for marginal gains

```tcl
# Skip the most expensive moves if they don't help much
repair_timing -setup \
  -skip_gate_cloning \
  -skip_buffer_removal \
  -skip_last_gasp \
  -verbose
```

Query to find the cost of each move:
```bash
python3 contestant_files/vectordb_tools/query_rsz_vectordb.py \
  --db-dir contestant_files/rsz_vectordb \
  --query "clone move gate cloning cost runtime" \
  --top-k 5
```

#### Target C: Tune the convergence detector

In [RepairSetup.cc](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/RepairSetup.cc), the `terminateProgress()` function and `decreasing_slack_max_passes_` constant control when the optimizer gives up on an endpoint. Query:

```bash
python3 contestant_files/vectordb_tools/query_rsz_vectordb.py \
  --db-dir contestant_files/rsz_vectordb \
  --query "terminateProgress fix_rate_threshold decreasing_slack_max_passes" \
  --top-k 5
```

#### Target D: Modify rebuffering depth limits

`Rebuffer.cc` (80KB!) is the largest single file. The recursive buffer-tree exploration is the most expensive part. Query:

```bash
python3 contestant_files/vectordb_tools/query_rsz_vectordb.py \
  --db-dir contestant_files/rsz_vectordb \
  --query "rebuffer depth limit max buffer tree recursive exploration" \
  --top-k 10
```

### Step 5: The Full Agent Loop Script

Here's a complete orchestration script:

```python
#!/usr/bin/env python3
"""Agentic optimization loop using VectorDB for code navigation."""

import subprocess
import json
import shutil
import os

PROJ = "/root/MLCAD26-Contest-Scripts-Benchmarks"
VECTORDB_DIR = f"{PROJ}/contestant_files/rsz_vectordb"
OPENROAD_SRC = f"{PROJ}/OpenROAD/src/rsz/src"

def query_vectordb(query: str, top_k: int = 10) -> list[dict]:
    result = subprocess.run(
        ["python3", f"{PROJ}/contestant_files/vectordb_tools/query_rsz_vectordb.py",
         "--db-dir", VECTORDB_DIR, "--query", query, "--top-k", str(top_k)],
        capture_output=True, text=True, cwd=PROJ
    )
    return json.loads(result.stdout)["results"]

def get_code_chunk(file_path: str, start: int, end: int) -> str:
    with open(file_path) as f:
        lines = f.readlines()
    return "".join(lines[start - 1 : end])

def rebuild_openroad():
    """Rebuild only the rsz module (incremental)."""
    subprocess.run(
        ["cmake", "--build", "build", "--target", "rsz", "-j", str(os.cpu_count())],
        cwd=f"{PROJ}/OpenROAD", check=True
    )

def rebuild_vectordb():
    """Rebuild the VectorDB after source changes."""
    subprocess.run(
        ["python3", f"{PROJ}/contestant_files/vectordb_tools/build_rsz_vectordb.py",
         "--src-dir", OPENROAD_SRC, "--out-dir", VECTORDB_DIR],
        cwd=PROJ, check=True
    )

def run_and_score(design: str) -> dict:
    """Run optimize + evaluate, return the score."""
    result = subprocess.run(
        ["bash", "run.sh", design],
        capture_output=True, text=True,
        cwd=f"{PROJ}/contestant_files"
    )
    # Parse score from output...
    return {"stdout": result.stdout, "returncode": result.returncode}

# ── Agent Loop ──────────────────────────────────────────────
OPTIMIZATION_QUERIES = [
    "repair setup iteration loop max_passes termination convergence",
    "rebuffer buffer tree depth limit recursive",
    "decreasing slack passes bail out early exit",
    "parasitic estimation update incremental cost",
    "move sequence order priority buffer size swap",
]

for query in OPTIMIZATION_QUERIES:
    print(f"\n{'='*60}")
    print(f"Investigating: {query}")
    print(f"{'='*60}")
    
    results = query_vectordb(query, top_k=5)
    for r in results:
        code = get_code_chunk(r["file_path"], r["start_line"], r["end_line"])
        print(f"\n  [{r['score']:.3f}] {r['file_path'].split('/')[-1]}:"
              f"{r['start_line']}-{r['end_line']}")
        # Here: feed `code` to an LLM to suggest optimizations
        # Then: apply the patch, rebuild, test
```

---

## TCL-Level Optimizations (No Rebuild Required)

Before modifying C++, try these parameter tunings in [optimize.tcl](file:///root/MLCAD26-Contest-Scripts-Benchmarks/contestant_files/optimize.tcl):

```tcl
# ── Current (slow) ──
repair_design
repair_timing -setup -verbose

# ── Optimized (faster) ──

# 1. Bound the iteration budget
repair_design -max_wire_length 0

# 2. Use aggressive early-termination
repair_timing -setup \
  -max_passes 500 \
  -max_iterations 1500 \
  -skip_last_gasp \
  -skip_gate_cloning \
  -repair_tns 50 \
  -verbose

# 3. Or use a custom move sequence (skip expensive moves)
repair_timing -setup \
  -sequence "vtswap_speed sizeup swap buffer" \
  -max_passes 300 \
  -verbose
```

> [!WARNING]
> Aggressive parameter reduction trades timing quality (WNS/TNS improvement) for runtime. The contest score formula balances both — you need to find the sweet spot where `Sfinal` is maximized.

---

## C++ Level Optimizations (Requires Rebuild)

After using the VectorDB to identify hotspots, the typical C++ modifications are:

### 1. Tighten convergence thresholds
```bash
# Query to find the constants
python3 contestant_files/vectordb_tools/query_rsz_vectordb.py \
  --db-dir contestant_files/rsz_vectordb \
  --query "fix_rate_threshold opto_small_interval decreasing_slack_max_passes" \
  --top-k 5
```

### 2. Add early-exit heuristics to rebuffering
```bash
python3 contestant_files/vectordb_tools/query_rsz_vectordb.py \
  --db-dir contestant_files/rsz_vectordb \
  --query "rebuffer addWireAndBuffer recursion depth prune" \
  --top-k 8
```

### 3. After C++ changes — rebuild and test
```bash
# Incremental rebuild (fast — only rebuilds rsz)
cd /root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD
cmake --build build --target rsz -j$(nproc)

# Rebuild the VectorDB to reflect changes
python3 contestant_files/vectordb_tools/build_rsz_vectordb.py \
  --src-dir OpenROAD/src/rsz/src \
  --out-dir contestant_files/rsz_vectordb

# Run and score
cd contestant_files && bash run.sh aes_cipher_top
```

---

## Summary: What to Do Right Now

| Priority | Action | Rebuild? | Expected Impact |
|----------|--------|----------|-----------------|
| 🔴 **1** | Add `-max_passes 500 -max_iterations 1500` to `repair_timing` | No | 2-5× faster |
| 🔴 **2** | Add `-skip_last_gasp -repair_tns 50` | No | 1.5-2× faster |
| 🟡 **3** | Use VectorDB to find `decreasing_slack_max_passes_` and reduce it | C++ rebuild | Better convergence |
| 🟡 **4** | Use VectorDB to find rebuffer depth limits and tighten them | C++ rebuild | Faster rebuffering |
| 🟢 **5** | Build the full agent loop (profile → query → patch → test) | Automated | Systematic improvement |

> [!NOTE]
> The VectorDB is your **code navigation layer** — it replaces grep with semantic understanding. Instead of guessing which of the 30+ files contains the convergence logic, you query "terminate progress bail out" and it points you directly at [RepairSetup.cc:298-322](file:///root/MLCAD26-Contest-Scripts-Benchmarks/OpenROAD/src/rsz/src/RepairSetup.cc#L298-L322).
