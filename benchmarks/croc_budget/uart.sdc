# PULP Croc UART (i_uart / obi_uart) block boundary constraints
set sdc_version 2.2
create_clock -name clk_sys -period 10.0 [get_ports clk_i]

# core_to_uart receiver
set_input_delay -max -clock clk_sys 4.2 [get_ports {obi_req_i}]
set_input_delay -max -add_delay -clock clk_sys 4.5 [get_ports {obi_req_i}]
set_input_delay -min -clock clk_sys 0.35 [get_ports {obi_req_i}]
set_input_delay -min -add_delay -clock clk_sys 0.25 [get_ports {obi_req_i}]

# uart_to_pad driver
set_output_delay -max -clock clk_sys 3.0 [get_ports {txd_o}]
set_output_delay -max -add_delay -clock clk_sys 3.4 [get_ports {txd_o}]
set_output_delay -min -clock clk_sys 0.4 [get_ports {txd_o}]
set_output_delay -min -add_delay -clock clk_sys 0.3 [get_ports {txd_o}]
