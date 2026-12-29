// A monitor needs the raw low three bits even when playback is muted.
// The signed data and coefficient deliberately use different index orders.
module residue(
    input  signed [1:6] gain,
    input  signed [10:3] sample,
    input  play,
    output signed [14:1] audio,
    output [2:0] monitor
);
    wire signed [13:0] scaled = gain * sample;
    assign audio = play && gain == -6'sd3 ? scaled : 14'sd0;
    assign monitor = scaled[2:0];
endmodule
