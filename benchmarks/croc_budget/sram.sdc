# PULP Croc SRAM bank wrapper (obi_sram_shim + tc_sram_impl) block constraints
set sdc_version 2.2
create_clock -name clk_sys -period 10.0 [get_ports clk_i]

# core_to_sram receiver
set_input_delay -max -clock clk_sys 4.5 [get_ports {obi_req_i}]
set_input_delay -max -add_delay -clock clk_sys 4.6 [get_ports {obi_req_i}]
set_input_delay -min -clock clk_sys 0.35 [get_ports {obi_req_i}]
set_input_delay -min -add_delay -clock clk_sys 0.25 [get_ports {obi_req_i}]
