// A check split across four rails admits 16 distinct full-width coefficients.
module interleaved(
    input [7:0] code,
    input [6:0] sample,
    input [1:0] mode,
    output [14:0] word,
    output [1:0] tap,
    output bad
);
    wire [14:0] scaled = code * sample;
    wire [3:0] a = {code[7], code[1], code[6], code[0]};
    wire [3:0] b = {code[3], code[5], code[2], code[4]};
    assign bad = |(a ^ b);
    assign word = mode == 2 && !bad ? scaled : {8'h00,sample};
    assign tap = scaled[1:0];
endmodule
