# PULP Croc top pad-ring boundary constraints (Functional Mode + CDC/Reset)
set sdc_version 2.2
create_clock -name clk_sys -period 10.0 [get_ports clk_i]
create_clock -name clk_jtg -period 25.0 [get_ports jtag_tck_i]
create_clock -name clk_rtc -period 50.0 [get_ports ref_clk_i]

set_clock_groups -asynchronous -name clk_groups_async -group {clk_sys} -group {clk_jtg} -group {clk_rtc}
set_case_analysis 0 [get_ports testmode_i]

# Reset synchronization bounds (synchronized through i_rstgen / trst_ni)
set_max_delay 10.0 -from [get_ports rst_ni]
set_false_path -hold -from [get_ports rst_ni]
set_max_delay 25.0 -from [get_ports jtag_trst_ni]
set_false_path -hold -from [get_ports jtag_trst_ni]

# Incoming from uart.txd_o -> croc_soc.uart_tx_o
set_input_delay -max -clock clk_sys 3.2 [get_ports {uart_tx_o}]
set_input_delay -max -add_delay -clock clk_sys 3.8 [get_ports {uart_tx_o}]
set_input_delay -min -clock clk_sys 0.35 [get_ports {uart_tx_o}]
set_input_delay -min -add_delay -clock clk_sys 0.25 [get_ports {uart_tx_o}]

# Incoming from croc_domain.gpio_o[*] -> croc_soc.gpio_o[*]
set_input_delay -max -clock clk_sys 3.5 [get_ports {gpio_o[*]}]
set_input_delay -max -add_delay -clock clk_sys 4.0 [get_ports {gpio_o[*]}]
set_input_delay -min -clock clk_sys 0.35 [get_ports {gpio_o[*]}]
set_input_delay -min -add_delay -clock clk_sys 0.25 [get_ports {gpio_o[*]}]

# Incoming from dmi_jtag.td_o -> croc_soc.jtag_tdo_o (clk_jtg 25ns)
set_input_delay -max -clock clk_jtg 8.0 [get_ports {jtag_tdo_o}]
set_input_delay -max -add_delay -clock clk_jtg 9.0 [get_ports {jtag_tdo_o}]
set_input_delay -min -clock clk_jtg 1.0 [get_ports {jtag_tdo_o}]
set_input_delay -min -add_delay -clock clk_jtg 0.8 [get_ports {jtag_tdo_o}]
