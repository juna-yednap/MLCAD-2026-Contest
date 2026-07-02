#!/usr/bin/env python3
"""
extract_fanout.py
-----------------
Extracts logical fanout data for each cell in the design.

Usage:
    python extract_fanout.py <design_name> [options]

The script:
1. Calls OpenROAD with extract_fanout.tcl to generate raw fanout data
2. Parses fanout_data.txt
3. Outputs CSV file to /root/database/<design>/fanout.csv

Options:
    --output-dir DIR    Output directory (default: /root/database/<design>)
"""

import sys
import subprocess
import csv
import argparse
import tempfile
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


def run_extraction(design_name, temp_dir):
    """Run OpenROAD with TCL script to extract fanout data."""
    
    # Set environment for TCL script
    env = {
        "TOP_PROJ_DIR": str(DESIGN_ROOT / design_name),
        "DESIGN_NAME": design_name,
        "OUT_DIR": str(temp_dir),
        "FILES_DIR": str(DESIGN_ROOT / design_name / f"{design_name}_optimizer"),
    }
    
    # Build OpenROAD command.
    tcl_script = Path(__file__).parent / "extract_fanout.tcl"
    if not tcl_script.exists():
        raise FileNotFoundError(f"TCL script not found: {tcl_script}")
    
    cmd = [
        str(OPENROAD_BIN),
        "-exit",
        str(tcl_script),
    ]
    
    print(f"Running OpenROAD fanout extraction for {design_name}...")
    print(f"  Command: {' '.join(cmd[:2])}")
    print(f"  TCL script: {tcl_script.name}")
    print(f"  Output dir: {temp_dir}")
    print(f"  Note: This may take 5-10 minutes for large designs...")
    
    try:
        result = subprocess.run(
            cmd,
            env={**subprocess.os.environ, **env},
            capture_output=True,
            text=True,
            timeout=600,  # 10 minute timeout for large designs
        )
        
        if result.returncode != 0:
            print(f"Error running OpenROAD extraction:")
            print(f"  stdout: {result.stdout[-500:]}")  # Last 500 chars
            print(f"  stderr: {result.stderr[-500:]}")  # Last 500 chars
            return False
        
        # Show last few lines of output
        lines = result.stdout.split('\n')
        for line in lines[-10:]:
            if line.strip():
                print(f"  {line}")
        return True
    
    except subprocess.TimeoutExpired:
        print("Error: Extraction timed out after 600 seconds (10 minutes)")
        print("  This is a known limitation - design is too large or extraction is slow")
        return False
    except Exception as e:
        print(f"Error running extraction: {e}")
        return False


def parse_fanout_data(fanout_file):
    """Parse fanout_data.txt and return list of dicts."""
    data = []
    try:
        with open(fanout_file) as f:
            reader = csv.DictReader(f)
            for row in reader:
                data.append(row)
    except FileNotFoundError:
        print(f"Warning: {fanout_file} not found")
    return data


def write_fanout_csv(fanout_data, output_file):
    """Write fanout data to CSV."""
    if not fanout_data:
        print(f"Warning: No fanout data to write")
        return 0
    
    with open(output_file, 'w', newline='') as f:
        writer = csv.DictWriter(
            f, fieldnames=["inst_name", "master_name", "total_fanout"]
        )
        writer.writeheader()
        writer.writerows(fanout_data)
    
    print(f"  Output: {output_file}")
    return len(fanout_data)


def main():
    args = parse_args()
    design_name = args.design_name
    
    # Validate design exists
    design_app_dir = DESIGN_ROOT / design_name
    if not design_app_dir.is_dir():
        raise FileNotFoundError(f"Design not found: {design_app_dir}")
    
    # Output directory
    out_dir = Path(args.output_dir) if args.output_dir else DATABASE_ROOT / design_name
    out_dir.mkdir(parents=True, exist_ok=True)
    
    fanout_file = out_dir / "fanout.csv"
    
    print(f"Design: {design_name}")
    print(f"Output directory: {out_dir}")
    print()
    
    # Create temp directory for TCL output
    with tempfile.TemporaryDirectory() as temp_dir:
        temp_path = Path(temp_dir)
        
        # Run extraction
        if not run_extraction(design_name, temp_path):
            print("Extraction failed")
            return 1
        
        print()
        
        # Parse and write fanout data
        print("Processing fanout data...")
        fanout_data = parse_fanout_data(temp_path / "fanout_data.txt")
        fanout_count = write_fanout_csv(fanout_data, fanout_file)

        print()
        print(f"Summary:")
        print(f"  Fanout instances: {fanout_count}")
        print(f"  Output file: {fanout_file}")
    
    return 0


if __name__ == '__main__':
    sys.exit(main())
