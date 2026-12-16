// One flop kept as its own module so synthesis cannot merge identical copies back into one (opt_merge merges
// equal flops in a flattened netlist, and a `keep` on the wire does not protect the cell). Used for the copies of
// the EXEC-pending flag that drive the instruction mux in engine.sv: the single flop drove the whole decode tree and
// its buffer chain was the worst slow-corner path (run 49610252207, -3.79 ns).
// The formal flows (-DFORMAL, -DF_NI, -DF_RESET) do not flatten, so they get a plain module.
`ifdef FORMAL
`define SEL_DUP_KEEP
`elsif F_NI
`define SEL_DUP_KEEP
`elsif F_RESET
`define SEL_DUP_KEEP
`else
`define SEL_DUP_KEEP (* keep_hierarchy *)
`endif
`SEL_DUP_KEEP
module sel_dup (
    input  logic clk,
    input  logic d,
    output logic q
);
  always_ff @(posedge clk) q <= d;
endmodule
