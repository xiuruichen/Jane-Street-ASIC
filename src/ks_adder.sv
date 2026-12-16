// Kogge-Stone prefix adder: sum = a + b + cin (mod 2^W). Log2(W) prefix levels, so the ALU add/sub path stays
// shallow whatever adder style the synthesis flow would pick for `+` (R4 timing ruling: Kogge-Stone is the
// default adder of the engine ALU; LibreLane has no Kogge-Stone option, so it is built here). Plain gates on packed
// vectors only (yosys-safe subset; unpacked arrays were turned into memories and mapped worse).
module ks_adder #(
    parameter int W = 32
) (
    input  logic [W-1:0] a,
    input  logic [W-1:0] b,
    input  logic         cin,
    output logic [W-1:0] sum
);
  localparam int L = $clog2(W);
  logic [W-1:0]       p0, g0;
  // `keep` on every prefix node (FP4 finding): the area-first ABC strategy ("AREA 0") otherwise restructures a
  // prefix adder into a long ripple-like chain, so the kept nets make abc map one prefix level per cone.
  (* keep *) logic [(L+1)*W-1:0] gg;   // level l lives in [l*W +: W]
  (* keep *) logic [(L+1)*W-1:0] pp;

  assign p0 = a ^ b;
  assign g0 = {(a[W-1:1] & b[W-1:1]), (a[0] & b[0]) | (p0[0] & cin)};   // the carry-in folds into bit 0
  assign gg[0+:W] = g0;
  assign pp[0+:W] = p0;
  for (genvar l = 0; l < L; l++) begin : g_lvl
    for (genvar i = 0; i < W; i++) begin : g_bit
      if (i >= (1 << l)) begin : g_comb
        assign gg[(l+1)*W+i] = gg[l*W+i] | (pp[l*W+i] & gg[l*W+i-(1<<l)]);
        assign pp[(l+1)*W+i] = pp[l*W+i] & pp[l*W+i-(1<<l)];
      end else begin : g_pass
        assign gg[(l+1)*W+i] = gg[l*W+i];
        assign pp[(l+1)*W+i] = pp[l*W+i];
      end
    end
  end
  assign sum = p0 ^ {gg[L*W+:W-1], cin};
  wire unused_ok = &{1'b0, gg[L*W+W-1], pp[L*W+:W]};
endmodule
