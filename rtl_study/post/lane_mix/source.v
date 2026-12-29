// The same mask routes each bit to exactly one producer.
module lane_mix(
    input [7:0] sample_a, sample_b, mask,
    output [7:0] mixed,
    output parity
);
    wire [7:0] a = sample_a & mask;
    wire [7:0] b = sample_b & ~mask;
    assign mixed = a + b;
    assign parity = ^(a ^ b);
endmodule
