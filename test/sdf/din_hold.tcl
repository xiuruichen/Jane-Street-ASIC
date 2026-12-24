# What static timing analysis says about the hold time of the data pins of the two instruction memories (fast corner).
# run by sdf.yaml in the LibreLane image: openroad -exit din_hold.tcl
foreach l [glob lib/*.lib] { read_liberty $l }
read_db final.odb
read_sdc final.sdc
set_propagated_clock [all_clocks]
read_spef final.spef
foreach m {imem0 imem1} {
  for {set i 0} {$i < 32} {incr i} {
    puts "PIN core.$m/A_DIN\[$i\]"
    report_checks -path_delay min -to [get_pins "core.$m/A_DIN\[$i\]"] -format full_clock_expanded -digits 4
  }
}
exit
