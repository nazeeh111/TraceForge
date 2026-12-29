module traceforge_clocked(input tfclk, input [3:0] p0, input [1:0] p1, output reg [3:0] p2, output reg [3:0] p3);
reg [3:0] d0;
reg [1:0] d1;
wire [3:0] d2;
wire [3:0] d3;
divider_4bit dut(.A(d0), .B(d1), .result(d2), .odd(d3));
always @(posedge tfclk) begin
  d0 <= p0;
  d1 <= p1;
  p2 <= d2;
  p3 <= d3;
end
endmodule
