create_clock -name clk -period 10 [get_ports clk]
set_operating_conditions -library SS_0P72V_125C_16nm
set_timing_derate -late 1.05 [all_nets]
set_timing_derate -early 0.95 [all_nets]