module traceforge_clocked(input tfclk, input [15:0] p0, input [15:0] p1, input [0:0] p2, output reg [15:0] p3);
reg [15:0] d0;
reg [15:0] d1;
reg [0:0] d2;
wire [15:0] d3;
opt_share_test dut(.a(d0), .b(d1), .sel(d2), .res(d3));
always @(posedge tfclk) begin
  d0 <= p0;
  d1 <= p1;
  d2 <= p2;
  p3 <= d3;
end
endmodule
