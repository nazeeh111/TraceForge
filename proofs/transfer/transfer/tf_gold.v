module \llvm_add_add_and_xor (input [7:0] \a , input [7:0] \b , output [7:0] \out );
  assign \out = (((\a  ^ 8'hff) & \b ) + \a );
endmodule

module tf_gold(input [7:0] \a , input [7:0] \b , output [7:0] tf_o_0);
wire [7:0] tf_y_0;
\llvm_add_add_and_xor tf_dut(\a , \b , tf_y_0);
wire tf_valid = 1'b1;
assign tf_o_0 = tf_valid ? tf_y_0 : 8'h0;
endmodule
