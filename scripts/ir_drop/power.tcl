# Power of every cell at the fast corner (highest supply), at two activity levels.
foreach l [glob lib/*.lib] { read_liberty $l }
read_db final.odb
read_sdc final.sdc
set_propagated_clock [all_clocks]
read_spef final.spef
report_power -instances [get_cells *] -digits 6 > power_default.txt
# Upper level: every signal changes once per clock on average.
set_power_activity -global -activity 1.0 -duty 0.5
report_power -instances [get_cells *] -digits 6 > power_all.txt
exit
