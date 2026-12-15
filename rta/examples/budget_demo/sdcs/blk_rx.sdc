create_clock -name clk_sys -period 10.0 [get_ports clk_i]
set_input_delay -max 4.5 -clock clk_sys [get_ports rx_data_i[*]]
set_input_delay -min 0.35 -clock clk_sys [get_ports rx_data_i[*]]
