# PULP Croc JTAG DMI (i_dmi_jtag / dmi_jtag) block boundary constraints
set sdc_version 2.2
create_clock -name clk_sys -period 10.0 [get_ports clk_i]
create_clock -name clk_jtg -period 25.0 [get_ports tck_i]

set_clock_groups -asynchronous -name dmi_async -group {clk_sys} -group {clk_jtg}

# Asynchronous CDC path from JTAG TCK to system clock domain (cdc_2phase inside dmi_cdc)
set_max_delay 3.0 -from [get_ports td_i] -to [get_ports dmi_req_o]

# jtag_to_pad driver (clk_jtg 25ns)
set_output_delay -max -clock clk_jtg 8.0 [get_ports {td_o}]
set_output_delay -max -add_delay -clock clk_jtg 9.0 [get_ports {td_o}]
set_output_delay -min -clock clk_jtg 1.0 [get_ports {td_o}]
set_output_delay -min -add_delay -clock clk_jtg 0.8 [get_ports {td_o}]
