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
# Lock high-fanout drivers to prevent counterproductive buffering (Iter 13 regression)
set_fanout_dont_touch -design nvdla_p -above 50
# Lock cells in densest regions (>95%) to prevent placement churn at 96.75% density
set_dense_dont_touch -design nvdla_p -above 95.0

# --- Optimization Stages (Emergency Recovery - Pure Sizing) ---
# Stage 0: Bounded repair with relaxed limits for critical chain upsizing
set_opt_config -limit_sizing_area 1.2 -limit_sizing_leakage 1.1 -keep_sizing_vt true
repair_design -slew_margin 0.0 -cap_margin 0.0 -max_utilization 84 -match_cell_footprint
estimate_parasitics -placement

# Main loop: Pure sizing-only (sizeup+swap), no buffering/cloning to avoid TNS degradation
set setup_loop_max 4
for {set i 0} {$i < $setup_loop_max} {incr i} {
  set changed [repair_timing -setup -repair_tns 10 -max_passes 15 \
    -sequence "sizeup,swap" \
    -match_cell_footprint]
  if {!$changed} {
    break
  }
}

# Conservative secondary loop: Continue pure sizing for TNS recovery toward -136K
# Explicitly avoiding buffer/split per Iter 13 catastrophic regression analysis
set strength_loop_max 2
for {set j 0} {$j < $strength_loop_max} {incr j} {
  set boosted [repair_timing -setup -repair_tns 50 -max_passes 10 \
    -sequence "sizeup,swap" \
    -match_cell_footprint]
  if {!$boosted} {
    break
  }
}

# PLACEMENT LEGALIZATION HERE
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

# WRITE OUTPUTS
write_def ${files_dir}/${design_name}/${design_name}.def
write_verilog ${files_dir}/${design_name}/${design_name}.v