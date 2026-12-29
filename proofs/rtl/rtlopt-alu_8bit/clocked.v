module traceforge_clocked(input tfclk, input [7:0] p0, input [7:0] p1, input [2:0] p2, output reg [7:0] p3);
reg [7:0] d0;
reg [7:0] d1;
reg [2:0] d2;
wire [7:0] d3;
alu_8bit dut(.a(d0), .b(d1), .Oper(d2), .sum(d3));
always @(posedge tfclk) begin
  d0 <= p0;
  d1 <= p1;
  d2 <= p2;
  p3 <= d3;
end
endmodule
