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

# Stage 0: Bounded repair with aggressive utilization and tight sizing constraints
set_opt_config -limit_sizing_area 1.02 -limit_sizing_leakage 1.02 -keep_sizing_vt false
repair_design -slew_margin 2.0 -cap_margin 2.0 -max_utilization 90 -match_cell_footprint
estimate_parasitics -placement

# Stage 1: Main setup loop prioritizing fanout reduction via buffer/split
set setup_loop_max 20
for {set i 0} {$i < $setup_loop_max} {incr i} {
  set changed [repair_timing -setup -repair_tns 100 -max_passes 2 \
    -sequence "buffer,sizeup,swap,split" -skip_gate_cloning \
    -match_cell_footprint]
  if {!$changed} {
    break
  }
}

# Stage 2: Strength loop for remaining critical paths
set strength_loop_max 5
for {set j 0} {$j < $strength_loop_max} {incr j} {
  set boosted [repair_timing -setup -repair_tns 100 -max_passes 2 \
    -sequence "sizeup,swap,buffer,split" -skip_gate_cloning \
    -match_cell_footprint]
  if {!$boosted} {
    break
  }
}

# Final Buffering Stage: Ensure high-fanout net decomposition
unset_dont_touch [get_cells *]
repair_timing -setup \
  -sequence "buffer" -match_cell_footprint -skip_gate_cloning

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