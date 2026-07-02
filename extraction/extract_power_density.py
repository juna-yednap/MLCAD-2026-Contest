#!/usr/bin/env python3
"""
extract_power_density.py
Extract per-instance power density data from initial design.

Usage:
    python extract_power_density.py <design_name> [--output-dir DIR]

Reads DEF, Verilog, and SDC from benchmarks folder and extracts power data.
"""

import sys
import subprocess
import csv
import argparse
import tempfile
import json
import re
from pathlib import Path

CONTEST_DIR = Path("/root/MLCAD26-Contest-Scripts-Benchmarks")
DESIGN_ROOT = Path("/root/illegal placement/app")
DATABASE_ROOT = Path("/root/database")
OPENROAD_BIN = CONTEST_DIR / "OpenROAD" / "build" / "bin" / "openroad"


def parse_args():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("design_name")
    p.add_argument("--output-dir", default=None)
    return p.parse_args()


def find_files(design_name: str):
    """Find the setup files and optimizer outputs for the design."""
    design_dir = DESIGN_ROOT / design_name
    src_dir = design_dir / "src"
    optimizer_dir = design_dir / f"{design_name}_optimizer"

    if not design_dir.is_dir():
        raise FileNotFoundError(f"Design not found: {design_dir}")

    files = {
        "design_setup": src_dir / "design_setup.tcl",
        "lib_setup": src_dir / "lib_setup.tcl",
        "def": optimizer_dir / f"{design_name}.def",
        "verilog": optimizer_dir / f"{design_name}.v",
        "sdc": optimizer_dir / f"{design_name}.sdc",
    }

    for name, path in files.items():
        if not path.exists():
            raise FileNotFoundError(f"{name} not found: {path}")

    return files


def run_extraction(design_name, files, temp_dir):
    """Run OpenROAD with TCL script to extract power density data."""
    
    # Set environment for TCL script
    env = {
        "TOP_PROJ_DIR": str(DESIGN_ROOT / design_name),
        "DESIGN_NAME": design_name,
        "OUT_DIR": str(temp_dir),
        "FILES_DIR": str(DESIGN_ROOT / design_name / f"{design_name}_optimizer"),
    }
    
    tcl_script = Path(__file__).parent / "extract_power_density.tcl"
    if not tcl_script.exists():
        raise FileNotFoundError(f"TCL script not found: {tcl_script}")
    
    cmd = [
        str(OPENROAD_BIN),
        "-no_init",
        "-exit",
        str(tcl_script),
    ]
    
    print(f"Running OpenROAD power extraction for {design_name}...")
    print(f"  Setup: {files['design_setup']}")
    print(f"  DEF: {files['def']}")
    print(f"  Verilog: {files['verilog']}")
    print(f"  SDC: {files['sdc']}")
    print(f"  Note: This may take 2-5 minutes for large designs...")
    
    try:
        result = subprocess.run(
            cmd,
            env={**subprocess.os.environ, **env},
            capture_output=True,
            text=True,
            timeout=600,  # 10 minute timeout
        )
        
        if result.returncode != 0:
            print(f"Error running OpenROAD extraction:")
            print(f"  stdout: {result.stdout[-500:]}")
            print(f"  stderr: {result.stderr[-500:]}")
            return False
        
        # Show last few lines of output
        lines = result.stdout.split('\n')
        for line in lines[-10:]:
            if line.strip():
                print(f"  {line}")
        return True
    
    except subprocess.TimeoutExpired:
        print("Error: Extraction timed out after 600 seconds")
        return False
    except Exception as e:
        print(f"Error running extraction: {e}")
        return False


def filter_power_data(temp_dir, output_dir):
    """Filter power data to exclude physical-only cells and generate CSV files."""
    
    geometry_file = temp_dir / "instance_geometry.csv"
    power_json_file = temp_dir / "instance_power.json"
    
    if not geometry_file.exists() or not power_json_file.exists():
        print("Warning: Geometry or power JSON not found in temp directory")
        return False
    
    # Read geometry data
    geometry_rows = []
    try:
        with open(geometry_file, newline='') as f:
            geometry_rows = list(csv.DictReader(f))
    except Exception as e:
        print(f"Error reading geometry: {e}")
        return False
    
    # Read power data from JSON
    power_by_name = {}
    try:
        with open(power_json_file) as f:
            power_text = f.read()
        
        # Parse JSON power data
        power_pattern = re.compile(
            r'\{\s*"name":\s*"(?P<name>(?:[^"\\]|\\.)*)",\s*'
            r'"internal":\s*(?P<internal>[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?),\s*'
            r'"switching":\s*(?P<switching>[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?),\s*'
            r'"leakage":\s*(?P<leakage>[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?),\s*'
            r'"total":\s*(?P<total>[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*\}',
            re.S,
        )
        
        for match in power_pattern.finditer(power_text):
            power_by_name[match.group('name')] = match.groupdict()
    except Exception as e:
        print(f"Error parsing power JSON: {e}")
        return False
    
    print(f"  Parsed {len(power_by_name)} power entries")
    
    # Filter physical-only cells
    def is_physical_only(row):
        cell_type = row.get('Type', '')
        master = row.get('Master', '')
        if cell_type == 'CORE_WELLTAP':
            return True
        if cell_type.startswith('CORE_') and cell_type != 'CORE':
            return True
        physical_patterns = ('TAP', 'FILL', 'ENDCAP', 'DECAP', 'SPACER')
        return master.startswith(physical_patterns)
    
    # Write split power CSV files
    def write_power_csv(csv_file, power_key, header_name, scale_factor):
        count = 0
        with open(csv_file, 'w', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=['Name', header_name])
            writer.writeheader()
            for row in geometry_rows:
                if is_physical_only(row):
                    continue
                name = row.get('Name')
                power_row = power_by_name.get(name)
                if power_row is None:
                    continue
                value_mw = float(power_row[power_key])
                value = value_mw * scale_factor
                writer.writerow({'Name': name, header_name: f'{value:.3e}'})
                count += 1
        print(f"  Wrote {count} rows to {csv_file.name}")
        return count
    
    output_dir.mkdir(parents=True, exist_ok=True)
    
    internal_file = output_dir / "instance_internal_power.csv"
    switching_file = output_dir / "instance_switching_power.csv"
    leakage_file = output_dir / "instance_leakage_power.csv"
    
    write_power_csv(internal_file, 'internal', 'Internal_uW', 1000.0)
    write_power_csv(switching_file, 'switching', 'Switching_nW', 1000000.0)
    write_power_csv(leakage_file, 'leakage', 'Leakage_uW', 1000.0)
    
    # Clean up temp files
    try:
        geometry_file.unlink()
        power_json_file.unlink()
    except:
        pass
    
    return True


def main():
    args = parse_args()
    design_name = args.design_name
    
    # Find design files
    try:
        files = find_files(design_name)
    except FileNotFoundError as e:
        print(f"Error: {e}")
        return 1
    
    # Output directory
    out_dir = Path(args.output_dir) if args.output_dir else DATABASE_ROOT / design_name
    out_dir.mkdir(parents=True, exist_ok=True)
    
    print(f"Design: {design_name}")
    print(f"Output directory: {out_dir}")
    print()
    
    # Create temp directory for TCL output
    with tempfile.TemporaryDirectory() as temp_dir:
        temp_path = Path(temp_dir)
        
        # Run extraction
        if not run_extraction(design_name, files, temp_path):
            print("Extraction failed")
            return 1
        
        print()
        print("Processing power data...")
        
        # Filter and write power data
        if not filter_power_data(temp_path, out_dir):
            print("Power data processing failed")
            return 1
    
    print()
    print(f"Summary:")
    print(f"  Power density extraction complete for {design_name}")
    print(f"  Output files in: {out_dir}")
    
    return 0


if __name__ == '__main__':
    sys.exit(main())
