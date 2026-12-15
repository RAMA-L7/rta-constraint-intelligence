module blk_rx (
  input  logic       clk_i,
  input  logic       rst_ni,
  input  logic [7:0] rx_data_i,
  input  logic       rx_valid_i,
  output logic       ext_valid_o
);
  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      ext_valid_o <= 1'b0;
    end else begin
      ext_valid_o <= rx_valid_i & (|rx_data_i);
    end
  end
endmodule
