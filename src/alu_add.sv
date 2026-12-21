// ALU adder: sum = a + b + cin (mod 2^W). A plain `+` (the synthesis flow picks the adder): the Kogge-Stone version of
// the R4 timing ruling cost 3.0k um2 per engine for 0.07 ns, and the pipelined fetch removed the need for it
// (area ruling 2026-12-15). Kept as its own combinational module so the formal congruence lemma
// (formal/f_state_eq.svh F_CONGR) still hands the solver the adder as a function of its inputs.
module alu_add #(
    parameter int W = 32
) (
    input  logic [W-1:0] a,
    input  logic [W-1:0] b,
    input  logic         cin,
    output logic [W-1:0] sum
);
  assign sum = a + b + W'(cin);
endmodule
