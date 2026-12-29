module traceforge_clocked(input tfclk, input [15:0] p0, input [15:0] p1, input [15:0] p2, input [15:0] p3, input [0:0] p4, output reg [63:0] p5);
reg [15:0] d0;
reg [15:0] d1;
reg [15:0] d2;
reg [15:0] d3;
reg [0:0] d4;
wire [63:0] d5;
opt_share_test dut(.a(d0), .b(d1), .c(d2), .d(d3), .sel(d4), .res(d5));
always @(posedge tfclk) begin
  d0 <= p0;
  d1 <= p1;
  d2 <= p2;
  d3 <= p3;
  d4 <= p4;
  p5 <= d5;
end
endmodule
