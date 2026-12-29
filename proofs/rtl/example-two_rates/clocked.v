module traceforge_clocked(input tfclk, input [6:0] p0, input [6:0] p1, input [1:0] p2, input [0:0] p3, output reg [13:0] p4, output reg [1:0] p5, output reg [0:0] p6);
reg [6:0] d0;
reg [6:0] d1;
reg [1:0] d2;
reg [0:0] d3;
wire [13:0] d4;
wire [1:0] d5;
wire [0:0] d6;
two_rates dut(.x(d0), .rate(d1), .band(d2), .valid(d3), .data(d4), .tag(d5), .bypass(d6));
always @(posedge tfclk) begin
  d0 <= p0;
  d1 <= p1;
  d2 <= p2;
  d3 <= p3;
  p4 <= d4;
  p5 <= d5;
  p6 <= d6;
end
endmodule
