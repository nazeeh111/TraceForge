// A set bit marks a notification from either sender. Simultaneous arrivals
// count once. The two classes are never set on the same bit.
module coalesce(
    input [7:0] east, west,
    output [7:0] occupied
);
    wire [7:0] single = east ^ west;
    wire [7:0] both = east & west;
    assign occupied = single + both;
endmodule
