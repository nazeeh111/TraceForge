// Each output has an independent enable. Only a decode proves exclusion.
module crossfade(
    input [5:0] x, left, right,
    input [2:0] select,
    input mute,
    output [11:0] l, r,
    output odd
);
    wire play_left = !mute && (select == 1 || select == 4);
    wire play_right = !mute && (select[1] || select == 0);
    wire [11:0] lx = x * left;
    wire [11:0] rx = x * right;
    assign l = {12{play_left}} & lx;
    assign r = play_right ? rx : 12'b0;
    assign odd = lx[0] ^ rx[0];
endmodule
