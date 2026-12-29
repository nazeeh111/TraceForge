// A tempting but incorrect blanket strength reduction. All gains are legal.
module live_flag(
    input [5:0] x, gain,
    input ready,
    output [11:0] scaled,
    output overflow
);
    wire [11:0] product = x * gain;
    assign scaled = ready && gain == 4 ? product : 12'd0;
    assign overflow = product[11];
endmodule
