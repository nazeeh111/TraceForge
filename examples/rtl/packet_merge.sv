// Ownership conflicts suppress publication but never suppress diagnostics.
module packet_merge(
    input [15:0] east, west,
    input ready,
    output [15:0] payload,
    output [1:0] trace,
    output conflict
);
    wire [15:0] combined = east + west;
    assign conflict = |(east & west);
    assign payload = ready && !conflict ? combined : 16'b0;
    assign trace = combined[1:0];
endmodule
