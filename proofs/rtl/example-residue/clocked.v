module traceforge_clocked(input tfclk, input [5:0] p0, input [7:0] p1, input [0:0] p2, output reg [13:0] p3, output reg [2:0] p4);
reg [5:0] d0;
reg [7:0] d1;
reg [0:0] d2;
wire [13:0] d3;
wire [2:0] d4;
residue dut(.gain(d0), .sample(d1), .play(d2), .audio(d3), .monitor(d4));
always @(posedge tfclk) begin
  d0 <= p0;
  d1 <= p1;
  d2 <= p2;
  p3 <= d3;
  p4 <= d4;
end
endmodule
