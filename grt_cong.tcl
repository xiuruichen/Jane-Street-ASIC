# FP2: GlobalRouting with a congestion report (the stock grt.tcl does not pass -congestion_report_file).
source $::env(SCRIPTS_DIR)/openroad/common/io.tcl
read_current_odb
source $::env(SCRIPTS_DIR)/openroad/common/dpl_cell_pad.tcl

set_propagated_clock [all_clocks]

source $::env(SCRIPTS_DIR)/openroad/common/set_routing_layers.tcl
source $::env(SCRIPTS_DIR)/openroad/common/set_layer_adjustments.tcl
set_macro_extension $::env(GRT_MACRO_EXTENSION)

set arg_list [list]
lappend arg_list -congestion_iterations $::env(GRT_OVERFLOW_ITERS)
lappend arg_list -verbose
append_if_flag arg_list GRT_ALLOW_CONGESTION -allow_congestion
lappend arg_list -congestion_report_file $::env(STEP_DIR)/congestion.rpt
log_cmd global_route {*}$arg_list

write_guide $::env(STEP_DIR)/after_grt.guide

source $::env(SCRIPTS_DIR)/openroad/common/set_rc.tcl
estimate_parasitics -global_routing

write_views
