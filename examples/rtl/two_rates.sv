// Both accepted rates are ordinary run-time values of an unrestricted port.
module two_rates(
    input signed [6:0] x, rate,
    input [1:0] band,
    input valid,
    output signed [13:0] data,
    output [1:0] tag,
    output bypass
);
    wire signed [13:0] wide = x * rate;
    wire lo = band == 0 && rate == -7'sd1;
    wire hi = band == 3 && rate == 7'sd8;
    assign bypass = !(valid && (lo || hi));
    assign data = bypass ? 14'sd0 : wide;
    assign tag = wide[1:0];
endmodule
