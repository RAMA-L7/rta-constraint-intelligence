create_clock -name clk -period 10 [get_ports clk]
set_timing_derate -late 1.05 [all_nets]
set_timing_derate -sigma -early 1.1 [all_nets]