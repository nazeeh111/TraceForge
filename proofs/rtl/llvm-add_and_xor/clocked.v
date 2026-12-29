module traceforge_clocked(input tfclk, input [7:0] p0, input [7:0] p1, output reg [7:0] p2);
reg [7:0] d0;
reg [7:0] d1;
wire [7:0] d2;
llvm_add_add_and_xor dut(.a(d0), .b(d1), .out(d2));
always @(posedge tfclk) begin
  d0 <= p0;
  d1 <= p1;
  p2 <= d2;
end
endmodule
