#!/usr/bin/env python3
"""
extract_dense_cells.py
Compute placement density per-cell using LEF macro areas (micron^2).

Usage:
    python extract_dense_cells.py <design_name> [--grid-l L] [--grid-h H] [--top-pct N | --threshold N] [--output FILE]

Notes:
- LEF macro sizes are read in microns (SIZE w BY h). If LEF contains UNITS DATABASE MICRONS <N>, that value
  is used to convert DEF DBU coordinates to microns. Default dbu_per_micron=1000 if not found.
- Density is computed as (sum of macro areas in bin) / (bin area) * 100 (percent).
"""

import argparse
import csv
import math
import re
from pathlib import Path
from typing import Dict, Tuple, List

DESIGN_ROOT = Path("/root/illegal placement/app")
DATABASE_ROOT = Path("/root/database")
ASAP7_DIR = DESIGN_ROOT / "asap7"


def parse_args():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("design_name")
    p.add_argument("--grid-l", type=float, default=1.0, help="Grid width in microns. Default: 1.0")
    p.add_argument("--grid-h", type=float, default=1.0, help="Grid height in microns. Default: 1.0")
    p.add_argument("--top-pct", type=float, default=100.0, help="Top percentile of bins to report")
    p.add_argument("--threshold", type=float, default=None, help="Area threshold (micron^2) to mark dense bins")
    p.add_argument("--output", default=None, help="Output CSV path")
    return p.parse_args()


def read_design_setup_tcl(design_name: str) -> Path:
    """Read design_setup.tcl from src folder and extract def_file path."""
    design_setup_file = DESIGN_ROOT / design_name / "src" / "design_setup.tcl"
    if not design_setup_file.exists():
        raise FileNotFoundError(f"design_setup.tcl not found at {design_setup_file}")
    
    content = design_setup_file.read_text()
    # Resolve the files_dir-based DEF path used by the local setup.
    match = re.search(r'set\s+def_file\s+(.+?)(?:\s*$|\s*#)', content, re.MULTILINE)
    if match:
        def_path_str = match.group(1).strip().strip('"')
        
        design_dir = DESIGN_ROOT / design_name
        optimizer_dir = design_dir / f"{design_name}_optimizer"
        def_path_str = def_path_str.replace("${files_dir}", str(optimizer_dir))
        def_path_str = def_path_str.replace("${top_proj_dir}", str(design_dir))
        def_path_str = def_path_str.replace("${design_name}", design_name)
        
        def_path = Path(def_path_str)
        if def_path.exists():
            return def_path
        else:
            raise FileNotFoundError(f"DEF file not found at: {def_path}")
    
    raise ValueError(f"Could not parse def_file from {design_setup_file}")


def read_lef_paths_from_lib_setup(design_name: str) -> List[Path]:
    """Read LEF file paths from src/lib_setup.tcl."""
    lib_setup_file = DESIGN_ROOT / design_name / "src" / "lib_setup.tcl"
    if not lib_setup_file.exists():
        print(f"Warning: lib_setup.tcl not found at {lib_setup_file}")
        return []
    
    lef_files = []
    content = lib_setup_file.read_text()
    
    # Extract all paths that end with .lef (handles both quoted and TCL variables)
    for match in re.finditer(r'["\']?(/[^\s"\'$\]]+\.lef)["\']?', content):
        lef_path = Path(match.group(1))
        if lef_path.exists() and lef_path not in lef_files:
            lef_files.append(lef_path)

    if lef_files:
        return lef_files

    # The local lib_setup.tcl builds LEF paths through variables such as
    # ${app_dir}, so fall back to the design-local ASAP7 tree directly.
    lef_dir = ASAP7_DIR / "lef"
    if lef_dir.is_dir():
        for lef_path in sorted(lef_dir.glob("*.lef")):
            lef_files.append(lef_path)
    
    return lef_files


def find_def(design_name: str) -> Path:
    """Find DEF file from the design-local optimizer directory."""
    optimizer_def = DESIGN_ROOT / design_name / f"{design_name}_optimizer" / f"{design_name}.def"
    if optimizer_def.exists():
        return optimizer_def

    # Fallback: try from the design setup file.
    try:
        return read_design_setup_tcl(design_name)
    except (FileNotFoundError, ValueError):
        pass

    # Last resort: search in the design directory.
    base = DESIGN_ROOT / design_name
    # Search for any .def under design dir
    for p in base.rglob("*.def"):
        return p
    
    raise FileNotFoundError(f"DEF not found for design {design_name}")


def parse_lef_files(lef_paths: List[Path]) -> Tuple[Dict[str, Tuple[float, float, float]], float]:
    """Parse LEF files returning macro_name -> (width_um, height_um, area_um2) and dbu_per_micron."""
    macro_areas: Dict[str, Tuple[float, float, float]] = {}
    dbu_per_micron = None
    size_re = re.compile(r"^\s*SIZE\s+([0-9.+-eE]+)\s+BY\s+([0-9.+-eE]+)", re.IGNORECASE)
    macro_re = re.compile(r"^\s*MACRO\s+(\S+)")
    units_re = re.compile(r"^\s*UNITS\s+(?:DATABASE|DISTANCE)\s+MICRONS\s+([0-9]+)\s*;", re.IGNORECASE)

    for lef in lef_paths:
        text = lef.read_text(errors='ignore').splitlines()
        current_macro = None
        for ln in text:
            m = units_re.match(ln)
            if m and dbu_per_micron is None:
                dbu_per_micron = float(m.group(1))
            mm = macro_re.match(ln)
            if mm:
                current_macro = mm.group(1)
                continue
            if current_macro:
                s = size_re.match(ln)
                if s:
                    w = float(s.group(1))
                    h = float(s.group(2))
                    macro_areas[current_macro] = (w, h, w * h)
                    current_macro = None

    if dbu_per_micron is None:
        dbu_per_micron = 1000.0

    return macro_areas, dbu_per_micron


def parse_def(def_path: Path) -> Tuple[List[Tuple[str, str, int, int]], Tuple[int, int, int, int]]:
    """Return placed components and the DEF DIEAREA in DBU."""
    comps = []
    diearea = None
    comp_re = re.compile(r"^\s*-\s+(\S+)\s+(\S+).*PLACED\s*\(\s*([\-0-9]+)\s+([\-0-9]+)\s*\)")
    diearea_re = re.compile(r"^\s*DIEAREA\s*\(\s*([\-0-9]+)\s+([\-0-9]+)\s*\)\s*\(\s*([\-0-9]+)\s+([\-0-9]+)\s*\)\s*;")
    for ln in def_path.read_text().splitlines():
        m = diearea_re.match(ln)
        if m:
            diearea = tuple(int(m.group(i)) for i in range(1, 5))
            continue
        m = comp_re.match(ln)
        if m:
            inst = m.group(1)
            master = m.group(2)
            x = int(m.group(3))
            y = int(m.group(4))
            comps.append((inst, master, x, y))
    if diearea is None:
        raise ValueError(f"DIEAREA not found in DEF: {def_path}")
    return comps, diearea


def main():
    args = parse_args()
    design = args.design_name
    def_path = find_def(design)

    # Read LEF files from src/lib_setup.tcl
    lef_files = read_lef_paths_from_lib_setup(design)
    print(f"Found {len(lef_files)} LEF files")
    for lef in lef_files[:3]:  # Show first 3
        print(f"  {lef}")
    if not lef_files:
        print(f"Warning: no LEF files found from src folder; areas will be unknown")

    macro_sizes, dbu_per_micron = parse_lef_files(lef_files) if lef_files else ({}, 1000.0)
    print(f"Parsed {len(macro_sizes)} macro sizes")

    print(f"Using dbu_per_micron = {dbu_per_micron}")
    comps, diearea = parse_def(def_path)
    print(f"Parsed {len(comps)} placed instances from {def_path}")

    die_lx_um = float(diearea[0]) / float(dbu_per_micron)
    die_ly_um = float(diearea[1]) / float(dbu_per_micron)
    die_ux_um = float(diearea[2]) / float(dbu_per_micron)
    die_uy_um = float(diearea[3]) / float(dbu_per_micron)

    # Bin by a fixed rectangular grid in microns.
    grid_l = float(args.grid_l)
    grid_h = float(args.grid_h)
    bins = {}  # (bx,by) -> list of (inst, master)
    bin_area_sums = {}  # (bx,by) -> area in micron^2

    def lookup_size(master_name: str):
        if master_name in macro_sizes:
            return macro_sizes[master_name]
        # try base name without any package suffixes
        base = master_name.split('/')[0]
        if base in macro_sizes:
            return macro_sizes[base]
        return None

    def bin_rect(bx: int, by: int) -> Tuple[float, float, float, float]:
        bin_x0 = die_lx_um + bx * grid_l
        bin_y0 = die_ly_um + by * grid_h
        bin_x1 = min(bin_x0 + grid_l, die_ux_um)
        bin_y1 = min(bin_y0 + grid_h, die_uy_um)
        return bin_x0, bin_y0, bin_x1, bin_y1

    def bin_physical_area(bx: int, by: int) -> float:
        bin_x0, bin_y0, bin_x1, bin_y1 = bin_rect(bx, by)
        return max(0.0, bin_x1 - bin_x0) * max(0.0, bin_y1 - bin_y0)

    def bin_density(bx: int, by: int) -> float:
        area = bin_physical_area(bx, by)
        if area <= 0.0:
            return 0.0
        return bin_area_sums.get((bx, by), 0.0) / area * 100.0

    def accumulate_area(inst: str, x0_um: float, y0_um: float, x1_um: float, y1_um: float) -> None:
        eps = 1e-12
        bx_start = math.floor((x0_um - die_lx_um) / grid_l)
        bx_end = math.floor(((x1_um - eps) - die_lx_um) / grid_l)
        by_start = math.floor((y0_um - die_ly_um) / grid_h)
        by_end = math.floor(((y1_um - eps) - die_ly_um) / grid_h)

        for bx in range(bx_start, bx_end + 1):
            bin_x0, _, bin_x1, _ = bin_rect(bx, 0)
            overlap_x = max(0.0, min(x1_um, bin_x1) - max(x0_um, bin_x0))
            if overlap_x <= 0.0:
                continue
            for by in range(by_start, by_end + 1):
                _, bin_y0, _, bin_y1 = bin_rect(0, by)
                overlap_y = max(0.0, min(y1_um, bin_y1) - max(y0_um, bin_y0))
                if overlap_y <= 0.0:
                    continue
                key = (bx, by)
                bins.setdefault(key, []).append((inst, master))
                bin_area_sums[key] = bin_area_sums.get(key, 0.0) + (overlap_x * overlap_y)

    for inst, master, x_dbu, y_dbu in comps:
        size = lookup_size(master)
        x_um = float(x_dbu) / float(dbu_per_micron)
        y_um = float(y_dbu) / float(dbu_per_micron)
        if size is None:
            continue
        w_um, h_um, area = size
        x1_um = x_um + w_um
        y1_um = y_um + h_um
        if area > 0.0:
            # Distribute the macro area across all overlapped bins so the density is based on the actual
            # rectangular footprint instead of the lower-left anchor only.
            accumulate_area(inst, x_um, y_um, x1_um, y1_um)

    # select dense bins
    bin_density_sums = {k: bin_density(*k) for k in bin_area_sums}

    if args.threshold is not None:
        dense_keys = {k for k, d in bin_density_sums.items() if d >= float(args.threshold)}
    else:
        densities = sorted(bin_density_sums.values())
        if not densities:
            print("No bins to evaluate")
            return
        cutoff = densities[max(0, int(len(densities) * (1 - args.top_pct / 100.0)))]
        dense_keys = {k for k, d in bin_density_sums.items() if d >= cutoff}

    out_path = Path(args.output) if args.output else DATABASE_ROOT / design / "cell_density.csv"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    cell_density = {}
    for bk in dense_keys:
        density = round(bin_density(*bk), 2)
        for inst, _ in bins[bk]:
            prev_density = cell_density.get(inst)
            if prev_density is None or density > prev_density:
                cell_density[inst] = density

    with open(out_path, 'w', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['cell_name', 'placement_density'])
        for inst, density in sorted(cell_density.items(), key=lambda item: (-item[1], item[0])):
            w.writerow([inst, f"{density}%"])

    print(f"Wrote {out_path}")
    print("Top 5 hotspot bins:")
    print(f"  {'Bin':>12}  {'Cells':>6}  {'Area(micron^2)':>16}  {'Density%':>8}")
    for bk in sorted(dense_keys, key=lambda k: -bin_density_sums[k])[:5]:
        a = bin_area_sums[bk]
        d = round(bin_density(*bk), 2)
        unique_cells = len({inst for inst, _ in bins[bk]})
        print(f"  {str(bk):>12}  {unique_cells:>6}  {a:16.2f}  {d:8}")


if __name__ == '__main__':
    main()