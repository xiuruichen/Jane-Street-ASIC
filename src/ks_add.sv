// Kogge-Stone adder with carry in, 32 bits, written structurally and kept as its own module
// (SYNTH_KEEP_HIERARCHY_MODULES). The area-first ABC strategy ("AREA 0") otherwise restructures a prefix adder
// into a long ripple-like chain (a 20-stage o21ai/a21oi chain in the first FP4 synthesis), so every prefix node
// is a `keep` net: yosys abc then treats each node as a boundary and maps one prefix level per cone.
// Position 0 of the prefix network is the carry in, position k >= 1 is bit k-1; the carry into bit i is the
// prefix over positions 0..i. Node (s, k) lives at index s*(W+1)+k of the flat vectors gf and pf.
module ks_add32 (
    input  logic [31:0] a,
    input  logic [31:0] b,
    input  logic        cin,
    output logic [31:0] sum
);
  localparam int W = 32;
  localparam int N = W + 1;
  (* keep *) logic [7*N-1:0] gf;
  (* keep *) logic [7*N-1:0] pf;
  logic [W-1:0] hp;
  assign hp = a ^ b;
  assign gf[N-1:0] = {a & b, cin};
  assign pf[N-1:0] = {hp, 1'b0};
  for (genvar s = 0; s < 6; s++) begin : g_stage
    for (genvar k = 0; k < N; k++) begin : g_pos
      if (k >= (1 << s)) begin : g_comb
        assign gf[(s+1)*N+k] = gf[s*N+k] | (pf[s*N+k] & gf[s*N+k-(1<<s)]);
        assign pf[(s+1)*N+k] = pf[s*N+k] & pf[s*N+k-(1<<s)];
      end else begin : g_pass
        assign gf[(s+1)*N+k] = gf[s*N+k];
        assign pf[(s+1)*N+k] = pf[s*N+k];
      end
    end
  end
  assign sum = hp ^ gf[6*N +: W];
endmodule

// 8-bit version for the JTAB address add (t_base + masked ISR window), which sits on the SRAM-output to
// A_ADDR path. Same construction as ks_add32: positions 0..8, four prefix levels, `keep` on every node.
module ks_add8 (
    input  logic [7:0] a,
    input  logic [7:0] b,
    input  logic       cin,
    output logic [7:0] sum
);
  localparam int W = 8;
  localparam int N = W + 1;
  (* keep *) logic [5*N-1:0] gf;
  (* keep *) logic [5*N-1:0] pf;
  logic [W-1:0] hp;
  assign hp = a ^ b;
  assign gf[N-1:0] = {a & b, cin};
  assign pf[N-1:0] = {hp, 1'b0};
  for (genvar s = 0; s < 4; s++) begin : g_stage
    for (genvar k = 0; k < N; k++) begin : g_pos
      if (k >= (1 << s)) begin : g_comb
        assign gf[(s+1)*N+k] = gf[s*N+k] | (pf[s*N+k] & gf[s*N+k-(1<<s)]);
        assign pf[(s+1)*N+k] = pf[s*N+k] & pf[s*N+k-(1<<s)];
      end else begin : g_pass
        assign gf[(s+1)*N+k] = gf[s*N+k];
        assign pf[(s+1)*N+k] = pf[s*N+k];
      end
    end
  end
  assign sum = hp ^ gf[4*N +: W];
endmodule
