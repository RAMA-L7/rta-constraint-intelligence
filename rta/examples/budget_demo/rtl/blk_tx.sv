module blk_tx (
  input  logic       clk_i,
  input  logic       rst_ni,
  input  logic [7:0] data_in_i,
  output logic [7:0] tx_data_o,
  output logic       tx_valid_o
);
  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      tx_data_o  <= 8'h00;
      tx_valid_o <= 1'b0;
    end else begin
      tx_data_o  <= data_in_i;
      tx_valid_o <= 1'b1;
    end
  end
endmodule
