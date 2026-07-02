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

# --- Context-Driven Helper Constraints ---
set_dense_dont_touch -design aes_cipher_top -above 96.86
set_fanout_dont_touch -design aes_cipher_top -below 2

# --- Optimization Stages (Reference + Adapted) ---
# Stage 0: bounded repair
set_opt_config -limit_sizing_area 1.02 -limit_sizing_leakage 1.02 -keep_sizing_vt true
repair_design -slew_margin 0.0 -cap_margin 0.0 -max_utilization 90 -match_cell_footprint
estimate_parasitics -placement

set setup_loop_max 8
for {set i 0} {$i < $setup_loop_max} {incr i} {
  set changed [repair_timing -setup -repair_tns 100 -max_passes 1 -max_repairs_per_pass 1 \
    -sequence "swap" -skip_gate_cloning -skip_buffering -skip_vt_swap \
    -match_cell_footprint]
  if {!$changed} {
    break
  }
}

set strength_loop_max 4
for {set j 0} {$j < $strength_loop_max} {incr j} {
  set boosted [repair_timing -setup -repair_tns 25 -max_passes 1 -max_repairs_per_pass 1 \
    -sequence "sizeup,swap,buffer,split" -skip_gate_cloning -skip_vt_swap \
    -match_cell_footprint]
  if {!$boosted} {
    break
  }
}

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

write_def ${files_dir}/${design_name}/${design_name}.def
write_verilog ${files_dir}/${design_name}/${design_name}.v