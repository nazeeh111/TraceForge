module traceforge_clocked(input tfclk, input [5:0] p0, input [5:0] p1, input [5:0] p2, input [2:0] p3, input [0:0] p4, output reg [11:0] p5, output reg [11:0] p6, output reg [0:0] p7);
reg [5:0] d0;
reg [5:0] d1;
reg [5:0] d2;
reg [2:0] d3;
reg [0:0] d4;
wire [11:0] d5;
wire [11:0] d6;
wire [0:0] d7;
crossfade dut(.x(d0), .left(d1), .right(d2), .select(d3), .mute(d4), .l(d5), .r(d6), .odd(d7));
always @(posedge tfclk) begin
  d0 <= p0;
  d1 <= p1;
  d2 <= p2;
  d3 <= p3;
  d4 <= p4;
  p5 <= d5;
  p6 <= d6;
  p7 <= d7;
end
endmodule
