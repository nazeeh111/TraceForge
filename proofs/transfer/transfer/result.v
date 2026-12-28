module \llvm_add_add_and_xor (input [7:0] \a , input [7:0] \b , output [7:0] \out );
  assign \out = (\a  | ((~\a ) & \b ));
endmodule
