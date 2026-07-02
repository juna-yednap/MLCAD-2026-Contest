# agent_optimization_helpers.tcl
# ---------------------------------------------------------------------------
# Helper functions for LLM Agent to leverage CSV database files and apply
# OpenROAD optimization constraints automatically.
# ---------------------------------------------------------------------------

set ::agent_db_root "/root/database"

proc set_agent_db_root {path} {
    set ::agent_db_root $path
}

proc get_db_file {design filename {db_root ""}} {
    if { $design eq "" } {
        error "Missing -design. Expected a folder under database/<design>."
    }
    if { $db_root eq "" } {
        set db_root $::agent_db_root
    }
    set path [file join $db_root $design $filename]
    if { ![file exists $path] } {
        error "Database file not found: $path"
    }
    return $path
}

proc check_bounds {val above below} {
    set v [expr {double($val)}]
    if { $above ne "" && $v < [expr {double($above)}] } { return 0 }
    if { $below ne "" && $v > [expr {double($below)}] } { return 0 }
    return 1
}

proc apply_instance_metric_dont_touch {csv_file value_index above below label} {
    set fh [open $csv_file r]
    gets $fh

    set marked 0
    while { [gets $fh line] >= 0 } {
        if { $line eq "" } { continue }
        set parts [split $line ","]
        set inst_name [string trim [lindex $parts 0]]
        set raw_val   [string trim [lindex $parts $value_index]]

        if { [check_bounds $raw_val $above $below] } {
            set cell [get_cells -quiet $inst_name]
            if { $cell ne "" } {
                set_dont_touch $cell
                incr marked
            }
        }
    }
    close $fh
    puts "$label: $marked instances marked as dont_touch."
}

# 1. Density-based Don't Touch (cell_density.csv)
proc set_dense_dont_touch { args } {
    set design ""
    set db_root ""
    set above ""
    set below ""

    foreach {key val} $args {
        switch $key {
            -design  { set design $val }
            -db_root { set db_root $val }
            -above   { set above $val }
            -below   { set below $val }
            default  { puts "Error: Unknown argument $key"; return }
        }
    }

    if { $design eq "" || ($above eq "" && $below eq "") } {
        puts "Usage: set_dense_dont_touch -design <name> \[-db_root <path>\] \[-above <float>\] \[-below <float>\]"
        return
    }

    set csv_file [get_db_file $design "cell_density.csv" $db_root]
    set fh [open $csv_file r]
    gets $fh

    set marked 0
    while { [gets $fh line] >= 0 } {
        if { $line eq "" } { continue }
        set parts [split $line ","]
        set inst_name [string trim [lindex $parts 0]]
        set density   [string trimright [string trim [lindex $parts 1]] "%"]

        if { [check_bounds $density $above $below] } {
            set cell [get_cells -quiet $inst_name]
            if { $cell ne "" } {
                set_dont_touch $cell
                incr marked
            }
        }
    }
    close $fh
    puts "set_dense_dont_touch: $marked instances marked as dont_touch."
}

# 2. Internal Power Don't Touch (instance_internal_power.csv, uW)
proc set_internal_power_dont_touch { args } {
    set design ""
    set db_root ""
    set above ""
    set below ""

    foreach {key val} $args {
        switch $key {
            -design  { set design $val }
            -db_root { set db_root $val }
            -above   { set above $val }
            -below   { set below $val }
            default  { puts "Error: Unknown argument $key"; return }
        }
    }

    if { $design eq "" || ($above eq "" && $below eq "") } {
        puts "Usage: set_internal_power_dont_touch -design <name> \[-db_root <path>\] \[-above <uW>\] \[-below <uW>\]"
        return
    }

    set csv_file [get_db_file $design "instance_internal_power.csv" $db_root]
    apply_instance_metric_dont_touch $csv_file 1 $above $below "set_internal_power_dont_touch"
}

# 3. Leakage Power Don't Touch (instance_leakage_power.csv, uW)
proc set_leakage_power_dont_touch { args } {
    set design ""
    set db_root ""
    set above ""
    set below ""

    foreach {key val} $args {
        switch $key {
            -design  { set design $val }
            -db_root { set db_root $val }
            -above   { set above $val }
            -below   { set below $val }
            default  { puts "Error: Unknown argument $key"; return }
        }
    }

    if { $design eq "" || ($above eq "" && $below eq "") } {
        puts "Usage: set_leakage_power_dont_touch -design <name> \[-db_root <path>\] \[-above <uW>\] \[-below <uW>\]"
        return
    }

    set csv_file [get_db_file $design "instance_leakage_power.csv" $db_root]
    apply_instance_metric_dont_touch $csv_file 1 $above $below "set_leakage_power_dont_touch"
}

# 4. Switching Power Don't Touch (instance_switching_power.csv, nW)
proc set_switching_power_dont_touch { args } {
    set design ""
    set db_root ""
    set above ""
    set below ""

    foreach {key val} $args {
        switch $key {
            -design  { set design $val }
            -db_root { set db_root $val }
            -above   { set above $val }
            -below   { set below $val }
            default  { puts "Error: Unknown argument $key"; return }
        }
    }

    if { $design eq "" || ($above eq "" && $below eq "") } {
        puts "Usage: set_switching_power_dont_touch -design <name> \[-db_root <path>\] \[-above <nW>\] \[-below <nW>\]"
        return
    }

    set csv_file [get_db_file $design "instance_switching_power.csv" $db_root]
    apply_instance_metric_dont_touch $csv_file 1 $above $below "set_switching_power_dont_touch"
}

# 5. Fanout-based Don't Touch (fanout.csv)
proc set_fanout_dont_touch { args } {
    set design ""
    set db_root ""
    set above ""
    set below ""

    foreach {key val} $args {
        switch $key {
            -design  { set design $val }
            -db_root { set db_root $val }
            -above   { set above $val }
            -below   { set below $val }
            default  { puts "Error: Unknown argument $key"; return }
        }
    }

    if { $design eq "" || ($above eq "" && $below eq "") } {
        puts "Usage: set_fanout_dont_touch -design <name> \[-db_root <path>\] \[-above <int>\] \[-below <int>\]"
        return
    }

    set csv_file [get_db_file $design "fanout.csv" $db_root]
    set fh [open $csv_file r]
    gets $fh

    set marked 0
    while { [gets $fh line] >= 0 } {
        if { $line eq "" } { continue }
        set parts [split $line ","]
        set inst_name [string trim [lindex $parts 0]]
        set fanout    [string trim [lindex $parts 2]]

        if { [check_bounds $fanout $above $below] } {
            set cell [get_cells -quiet $inst_name]
            if { $cell ne "" } {
                set_dont_touch $cell
                incr marked
            }
        }
    }
    close $fh
    puts "set_fanout_dont_touch: $marked instances marked as dont_touch."
}

# 6. Master Cell Don't Use (Explicitly provided by Agent)
proc set_custom_dont_use { args } {
    set lib_cells ""

    foreach {key val} $args {
        switch $key {
            -cells  { set lib_cells $val }
            default { puts "Error: Unknown argument $key"; return }
        }
    }

    if { $lib_cells eq "" } {
        puts "Usage: set_custom_dont_use -cells \"<cell1> <cell2> ...\""
        return
    }

    set marked 0
    foreach master $lib_cells {
        set matched_lib_cells [get_lib_cells -quiet $master]
        if { $matched_lib_cells ne "" } {
            set_dont_use $matched_lib_cells
            incr marked
        } else {
            puts "Warning: Could not find lib_cell matching $master"
        }
    }
    puts "set_custom_dont_use: Marked $marked master cell definitions as dont_use."
}

puts "Loaded Agent Optimization Helpers. Available commands:"
puts " - set_agent_db_root"
puts " - set_dense_dont_touch"
puts " - set_internal_power_dont_touch"
puts " - set_leakage_power_dont_touch"
puts " - set_switching_power_dont_touch"
puts " - set_fanout_dont_touch"
puts " - set_custom_dont_use"
