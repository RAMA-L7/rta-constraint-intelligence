module rst_sync (
  input  logic clk_i,
  input  logic rst_ni,
  output logic rst_sync_no
);
  assign rst_sync_no = rst_ni;
endmodule

module top_soc (
  input  logic       clk_sys,
  input  logic       rst_ni,
  input  logic       scan_en,
  input  logic [7:0] ext_data_i,
  output logic       ext_valid_o
);
  logic       rst_sync_n;
  logic [7:0] tx_data_w;
  logic       tx_valid_w;

  rst_sync u_rst_sync (
    .clk_i      (clk_sys),
    .rst_ni     (rst_ni),
    .rst_sync_no(rst_sync_n)
  );

  blk_tx u_tx (
    .clk_i      (clk_sys),
    .rst_ni     (rst_sync_n),
    .data_in_i  (ext_data_i),
    .tx_data_o  (tx_data_w),
    .tx_valid_o (tx_valid_w)
  );

  blk_rx u_rx (
    .clk_i      (clk_sys),
    .rst_ni     (rst_sync_n),
    .rx_data_i  (tx_data_w),
    .rx_valid_i (tx_valid_w),
    .ext_valid_o(ext_valid_o)
  );
endmodule
