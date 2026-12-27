// Eight-bit merge, all inputs legal. Arithmetic wraps modulo 256.
module merge(input [7:0] a, input [7:0] b, output [7:0] y);
  assign y = (a | b) + (a & b);
endmodule
