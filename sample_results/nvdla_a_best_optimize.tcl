set top_proj_dir "$::env(TOP_PROJ_DIR)"
set eval_dir "$::env(EVAL)"
set files_dir "$::env(FILES)"
set design_name "$::env(DESIGN_NAME)"

source "${eval_dir}/${design_name}/lib_setup.tcl"
source "${eval_dir}/${design_name}/design_setup.tcl"
source "${files_dir}/agent_optimization_helpers.tcl"

read_def $def_file
read_verilog $verilog_netlist

read_sdc $sdc_file
set_ideal_network [all_clocks]

source $rc_file
estimate_parasitics -placement

set_cmd_units -time ns -capacitance pF -current mA -voltage V -resistance kOhm -distance um -power mW
set_units -power mW

# --- Context-Driven Helper Guidance ---
# density: consider set_dense_dont_touch for nvdla_a at or above 97.35
# fanout: consider set_fanout_dont_touch for nvdla_a on high-fanout drivers at or above 10
set_fanout_dont_touch -design nvdla_a -above 10

# --- Optimization Stages (Iteration 14: Return to Iter 4 params with stability fixes) ---

# Stage 0: bounded repair with CACC cell dont_touch removal
# Explicitly unset_dont_touch only for u_NV_NVDLA_cacc/u_calculator/u_cell_int8_* cells
unset_dont_touch [get_cells u_NV_NVDLA_cacc/u_calculator/u_cell_int8_*]

set_opt_config -limit_sizing_area 2.0 -limit_sizing_leakage 2.0 -keep_sizing_vt true
repair_design -slew_margin 0.0 -cap_margin 0.0 -max_utilization 99 -match_cell_footprint
estimate_parasitics -placement

# Stage A: Extended sizing/swap/split loop (30 iterations)
# Skip buffering to avoid wire delay regressions
set setup_loop_max 30
for {set i 0} {$i < $setup_loop_max} {incr i} {
  set changed [repair_timing -setup -repair_tns 100 -max_passes 1 \
    -sequence "sizeup,swap,split" -skip_gate_cloning -skip_buffering \
    -match_cell_footprint]
  if {!$changed} {
    break
  }
}

# Stage B: Strength loop with extended iterations (10 iterations)
# Skip buffering to avoid wire delay regressions
set strength_loop_max 10
for {set j 0} {$j < $strength_loop_max} {incr j} {
  set boosted [repair_timing -setup -repair_tns 100 -max_passes 1 \
    -sequence "sizeup,swap,buffer,split" -skip_gate_cloning -skip_buffering \
    -match_cell_footprint]
  if {!$boosted} {
    break
  }
}

# CRITICAL: Final buffering stage removed completely to prevent STA-0566/RSZ-3006 crashes
# from unset_dont_touch conflicts on protected CACC cells.

# --- Placement Legalization ---
proc is_placement_legal {} {
  if {[catch { check_placement -verbose } err]} {
    puts "check_placement reported errors: $err"
    return 0
  }
  return 1
}

puts "### Check placement legality ###"
set placement_legal [is_placement_legal]
if {$placement_legal} {
  puts "Placement is legal; skip legalization."
} else {
  puts "Placement NOT legal; running detailed_placement..."
  detailed_placement
  set placement_legal [is_placement_legal]
  if {$placement_legal} {
    puts "Placement legalized."
  } else {
    puts stderr "WARN: Placement still illegal after detailed_placement."
  }
}

# --- Reporting ---
report_checks
report_tns
report_wns

# --- Write Outputs ---
write_def ${files_dir}/${design_name}/${design_name}.def
write_verilog ${files_dir}/${design_name}/${design_name}.v