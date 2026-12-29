// The destinations do not share an output mux. Their enables come from
// different logic. Debug observes a piece of the debit even on a credit.
module dispatch(
    input  signed [11:0] balance, amount,
    input  [2:0] opcode,
    input  valid, stop,
    output signed [12:0] credit, debit,
    output [1:0] debug,
    output pending
);
    wire signed [12:0] next_credit = balance + amount;
    wire signed [12:0] next_debit  = balance - amount;
    wire accept = valid && !stop;
    wire write_credit = accept && (opcode == 3 || opcode == 6);
    wire write_debit = valid && !(opcode[1] && (opcode[0] || opcode[2]));
    assign credit = {13{write_credit}} & next_credit;
    assign debit = write_debit ? next_debit : 13'sd0;
    assign debug = next_debit[1:0];
    assign pending = valid && stop;
endmodule
