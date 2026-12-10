# PULP Croc user domain (i_user / user_domain) block boundary constraints
set sdc_version 2.2
create_clock -name clk_sys -period 10.0 [get_ports clk_i]

# croc_to_user receiver: user_sbr_obi_req_i
set_input_delay -max -clock clk_sys 4.4 [get_ports {user_sbr_obi_req_i}]
set_input_delay -max -add_delay -clock clk_sys 4.6 [get_ports {user_sbr_obi_req_i}]
set_input_delay -min -clock clk_sys 0.35 [get_ports {user_sbr_obi_req_i}]
set_input_delay -min -add_delay -clock clk_sys 0.25 [get_ports {user_sbr_obi_req_i}]
