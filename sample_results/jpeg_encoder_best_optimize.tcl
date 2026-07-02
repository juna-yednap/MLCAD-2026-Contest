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

# Context-driven helper constraints to address density and high fanout
set_dense_dont_touch -design jpeg_encoder -above 85.0
set_fanout_dont_touch -design jpeg_encoder -above 50

# Stage 0: Bounded design repair with tight area/leakage limits (1.25) to prevent density overflows
set_opt_config -limit_sizing_area 1.25 -limit_sizing_leakage 1.25 -keep_sizing_vt true
repair_design -slew_margin 0.0 -cap_margin 0.0 -max_utilization 84 -match_cell_footprint
estimate_parasitics -placement

# Stage A: Main setup optimization loop with VT swap, sizing, and swapping only.
# Buffer insertion eliminated from main loop to prevent masking placement issues and inflating cell count.
# Iterations and passes reduced to prevent tool timeout.
set setup_loop_max 6
for {set i 0} {$i < $setup_loop_max} {incr i} {
  set changed [repair_timing -setup -repair_tns 10 -max_passes 5 \
    -sequence "vt_swap,sizeup,swap" -skip_gate_cloning -skip_buffering \
    -match_cell_footprint]
  if {!$changed} {
    break
  }
}

# Stage B: Strength optimization targeting DCT paths with gate sizing and VT optimization.
# Structural buffering avoided; limited passes to control runtime.
set strength_loop_max 2
for {set j 0} {$j < $strength_loop_max} {incr j} {
  set boosted [repair_timing -setup -repair_tns 5 -max_passes 3 \
    -sequence "vt_swap,sizeup,swap" -skip_gate_cloning -skip_buffering \
    -match_cell_footprint]
  if {!$boosted} {
    break
  }
}

# Final Buffering Stage: Limited buffering for remaining violations only.
unset_dont_touch [get_cells *]
repair_timing -setup -repair_tns 5 -max_passes 3 \
  -sequence "buffer" -match_cell_footprint -skip_gate_cloning

# Placement legalization check to resolve Rtool penalty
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

report_checks
report_tns
report_wns

write_def ${files_dir}/${design_name}/${design_name}.def
write_verilog ${files_dir}/${design_name}/${design_name}.v