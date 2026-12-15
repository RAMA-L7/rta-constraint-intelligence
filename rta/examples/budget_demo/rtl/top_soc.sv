module top_soc (
  input  logic       clk_sys,
  input  logic       rst_ni,
  input  logic [7:0] ext_data_i,
  output logic       ext_valid_o
);
  logic [7:0] tx_data_w;
  logic       tx_valid_w;

  blk_tx u_tx (
    .clk_i      (clk_sys),
    .rst_ni     (rst_ni),
    .data_in_i  (ext_data_i),
    .tx_data_o  (tx_data_w),
    .tx_valid_o (tx_valid_w)
  );

  blk_rx u_rx (
    .clk_i      (clk_sys),
    .rst_ni     (rst_ni),
    .rx_data_i  (tx_data_w),
    .rx_valid_i (tx_valid_w),
    .ext_valid_o(ext_valid_o)
  );
endmodule
