module traceforge_clocked(input tfclk, input [7:0] p0, input [6:0] p1, input [1:0] p2, output reg [14:0] p3, output reg [1:0] p4, output reg [0:0] p5);
reg [7:0] d0;
reg [6:0] d1;
reg [1:0] d2;
wire [14:0] d3;
wire [1:0] d4;
wire [0:0] d5;
interleaved dut(.code(d0), .sample(d1), .mode(d2), .word(d3), .tap(d4), .bad(d5));
always @(posedge tfclk) begin
  d0 <= p0;
  d1 <= p1;
  d2 <= p2;
  p3 <= d3;
  p4 <= d4;
  p5 <= d5;
end
endmodule
