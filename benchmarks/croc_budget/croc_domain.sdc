# PULP Croc domain (i_croc / croc_domain) block boundary constraints
set sdc_version 2.2
create_clock -name clk_sys -period 10.0 [get_ports clk_i]

# core_to_sram: i_main_xbar -> gen_sram_bank[*].i_sram_shim
set_output_delay -max -clock clk_sys 4.0 [get_ports {xbar_mem_bank_obi_req[*]}]
set_output_delay -max -add_delay -clock clk_sys 4.5 [get_ports {xbar_mem_bank_obi_req[*]}]
set_output_delay -min -clock clk_sys 0.4 [get_ports {xbar_mem_bank_obi_req[*]}]
set_output_delay -min -add_delay -clock clk_sys 0.3 [get_ports {xbar_mem_bank_obi_req[*]}]

# core_to_uart: i_obi_demux -> i_uart
set_output_delay -max -clock clk_sys 3.8 [get_ports {uart_obi_req}]
set_output_delay -max -add_delay -clock clk_sys 4.2 [get_ports {uart_obi_req}]
set_output_delay -min -clock clk_sys 0.4 [get_ports {uart_obi_req}]
set_output_delay -min -add_delay -clock clk_sys 0.3 [get_ports {uart_obi_req}]

# croc_to_user: i_croc -> i_user
set_output_delay -max -clock clk_sys 3.6 [get_ports {user_sbr_obi_req_o}]
set_output_delay -max -add_delay -clock clk_sys 4.1 [get_ports {user_sbr_obi_req_o}]
set_output_delay -min -clock clk_sys 0.45 [get_ports {user_sbr_obi_req_o}]
set_output_delay -min -add_delay -clock clk_sys 0.35 [get_ports {user_sbr_obi_req_o}]

# gpio_to_pad: i_gpio -> top pad ring
set_output_delay -max -clock clk_sys 3.5 [get_ports {gpio_o[*]}]
set_output_delay -max -add_delay -clock clk_sys 4.0 [get_ports {gpio_o[*]}]
set_output_delay -min -clock clk_sys 0.4 [get_ports {gpio_o[*]}]
set_output_delay -min -add_delay -clock clk_sys 0.3 [get_ports {gpio_o[*]}]
