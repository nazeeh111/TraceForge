module \llvm_add_add_and_xor (input [7:0] \a , input [7:0] \b , output [7:0] \out );
  assign \out = (((\a  ^ 8'hff) & \b ) + \a );
endmodule
