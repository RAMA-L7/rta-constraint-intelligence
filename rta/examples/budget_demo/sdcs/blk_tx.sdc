create_clock -name clk_sys -period 10.0 [get_ports clk_i]
set_output_delay -max 4.0 -clock clk_sys [get_ports tx_data_o[*]]
set_output_delay -min 0.4 -clock clk_sys [get_ports tx_data_o[*]]
