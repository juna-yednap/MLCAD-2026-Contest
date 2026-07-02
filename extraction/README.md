# Extraction Module

Python scripts to extract design metrics from DEF/netlist for use in optimization.

## Overview

These scripts parse design files and generate CSV reports consumed by the LLM agent.

```
Design (DEF/Verilog)
    ↓
[Extraction Scripts]
    ├─ extract_fanout.py      → fanout.csv
    ├─ extract_power_density.py → instance_internal_power.csv, etc.
    └─ extract_dense_cells.py   → cell_density.csv
    ↓
CSV Database
    ↓
Agent (reads metrics & generates constraints)
```

## Scripts

### extract_fanout.py

**Purpose:** Identify high-fanout nets that need buffering constraints

**Input:** Design name (e.g., "jpeg_encoder")
**Output:** `database/<design>/fanout.csv`

**CSV Format:**
```csv
cell_name,fanout_count,is_critical
cell_1,25,0
cell_2,85,1   <- High fanout, needs constraint
...
```

**Usage:**
```bash
python extraction/extract_fanout.py jpeg_encoder
python extraction/extract_fanout.py --design jpeg_encoder --output-dir /custom/path
```

**How it works:**
1. Calls OpenROAD with TCL script
2. Queries fanout for each cell in netlist
3. Writes CSV sorted by fanout count
4. Agent uses `set_fanout_dont_touch -above 50` to constrain

---

### extract_power_density.py

**Purpose:** Identify power-hungry cells to prevent unnecessary upsizing

**Input:** Design name
**Output:** `database/<design>/instance_internal_power.csv` (and leakage)

**CSV Format:**
```csv
Name,Internal_uW,Leakage_uW
cell_1,0.021,0.012
cell_2,0.145,0.008   <- High internal power
...
```

**Usage:**
```bash
python extraction/extract_power_density.py jpeg_encoder
```

**How it works:**
1. Parses OpenROAD power reports
2. Extracts per-instance internal and leakage power
3. Writes CSV for agent filtering
4. Agent uses `set_internal_power_dont_touch -above 0.05` for high-power cells

---

### extract_dense_cells.py

**Purpose:** Identify congested placement regions to prevent overflow

**Input:** Design name
**Output:** `database/<design>/cell_density.csv`

**CSV Format:**
```csv
cell_name,placement_density
cell_1,45.2
cell_2,92.5  <- In congested region, needs constraint
...
```

**Usage:**
```bash
python extraction/extract_dense_cells.py jpeg_encoder
```

**How it works:**
1. Parses DEF file for cell locations + sizes
2. Computes local placement density (cells per unit area)
3. Flags cells in high-density regions
4. Agent uses `set_dense_dont_touch -above 85.0` to lock these rows

---

## Data Flow Example

**Design: jpeg_encoder**

```
1. USER RUNS:
   python extract_fanout.py jpeg_encoder
   
2. SCRIPT CREATES:
   /root/database/jpeg_encoder/fanout.csv
   
3. AGENT READS:
   for each row in fanout.csv where fanout > 50:
       → Extract cell_name
       → Add to dont_touch list
   
4. AGENT GENERATES TCL:
   set_fanout_dont_touch -design jpeg_encoder -above 50
   
5. TCL COMMAND READS fanout.csv again and executes:
   set_dont_touch [get_cells {cell_x cell_y ...}]
```

---

## Dependencies

```
Python 3.8+
csv, subprocess, pathlib (standard library)
```

## Configuration

All scripts assume same defaults:
- **Contest Dir:** `/root/MLCAD26-Contest-Scripts-Benchmarks`
- **Design Root:** `/root/illegal placement/app`
- **Database Root:** `/root/database`
- **OpenROAD Bin:** `OpenROAD/build/bin/openroad`

Override with `--output-dir` or environment variables.

## Typical Workflow

```bash
cd extraction/

# Extract all metrics for a design
python extract_fanout.py jpeg_encoder
python extract_power_density.py jpeg_encoder
python extract_dense_cells.py jpeg_encoder

# Check outputs
ls -la /root/database/jpeg_encoder/

# Agent now has data ready for decision-making
cd ../agent/
python agent_v4.py --design jpeg_encoder --max-iterations 6
```

## Output Example

**After running extraction, you'll have:**
```
/root/database/jpeg_encoder/
├── fanout.csv                    (net-level fanout data)
├── cell_density.csv              (placement density per cell)
├── instance_internal_power.csv   (power consumption per cell)
├── instance_leakage_power.csv    (leakage per cell)
└── instance_switching_power.csv  (dynamic power per cell)
```

These CSVs are then read by:
1. `agent_optimization_helpers.tcl` — dynamically generates constraints
2. LLM agent — included in context for optimization decisions

## Troubleshooting

**Error: "OpenROAD not found"**
- Ensure OpenROAD is built: `OpenROAD/build/bin/openroad`
- Or set `OPENROAD_BIN` environment variable

**Error: "Design not found"**
- Check design is in `/root/illegal placement/app/<design_name>`
- Verify DEF file exists

**Empty CSV output:**
- Check OpenROAD execution succeeded
- Verify output directory exists

## See Also

- Main [README.md](../README.md)
- Agent module [agent/README.md](../agent/README.md)
- Constraint reference [docs/agent_optimization_helpers_README.md](../docs/agent_optimization_helpers_README.md)
