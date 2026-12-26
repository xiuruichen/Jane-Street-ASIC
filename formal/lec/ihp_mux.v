// The two table primitives (UDPs) of the PDK that the netlist's cells use, written as expressions because yosys does
// not read UDP tables. cells_tb compares every cell built from them with the PDK original over all 0/1 inputs.
module ihp_mux2 (output z, input a, input b, input s);
  assign z = s ? b : a;
endmodule
module ihp_mux4 (output z, input a, input b, input c, input d, input s0, input s1);
  assign z = s1 ? (s0 ? d : c) : (s0 ? b : a);
endmodule
