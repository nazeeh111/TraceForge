// Publish an event word only when producers own disjoint bit positions.
module mailbox(
    input [7:0] sent, received,
    input publish,
    output [7:0] events,
    output collision
);
    wire [7:0] combined = sent + received;
    assign collision = |(sent & received);
    assign events = publish && !collision ? combined : sent;
endmodule
