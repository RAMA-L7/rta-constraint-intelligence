# PULP Croc top pad-ring boundary constraints (croc_chip / croc_soc)
set sdc_version 2.2
create_clock -name clk_sys -period 10.0 [get_ports clk_i]
create_clock -name clk_jtg -period 25.0 [get_ports jtag_tck_i]
create_clock -name clk_rtc -period 50.0 [get_ports ref_clk_i]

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
