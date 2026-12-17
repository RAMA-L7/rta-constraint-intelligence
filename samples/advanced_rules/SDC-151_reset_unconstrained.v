module top(input clk, input rst_n, input d, output q);
  wire n1;
  DFFRX1 r1 (.CK(clk), .D(d), .RN(rst_n), .Q(n1));
  DFFRX1 r2 (.CK(clk), .D(n1), .RN(rst_n), .Q(q));
endmodule
