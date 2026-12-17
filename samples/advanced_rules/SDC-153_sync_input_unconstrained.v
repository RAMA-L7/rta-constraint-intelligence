module top(input clk, input rst_n, input d, output q, output sync_q);
  wire n1, n2;
  DFFRX1 r1 (.CK(clk), .D(d), .RN(rst_n), .Q(n1));
  DFFRX1 r2 (.CK(clk), .D(n1), .RN(rst_n), .Q(n2));
  DFFRX1 sync1 (.CK(clk), .D(rst_n), .RN(1'b1), .Q(sync_q));
  assign q = n2;
endmodule
