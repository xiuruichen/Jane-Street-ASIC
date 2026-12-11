// Mirrors: the shift, rotate and bit-reverse needs of sw/polyglot/engine_ops.py (docs/isa.md "IN / OUT", "JTAB",
// "MOV", "Model decisions: IN PINS / MOV src PINS read 32 bits: bit k is pin (in_base + k) mod 16").
// The ONE shifter of an engine (R0 area ruling "shift_ro": one shared right-only funnel shifter, no X/Y
// shifters). It is a 2W-to-W right funnel: y = ({fill, v} >> amt)[W-1:0], amt 0..2W-1 (amt >= W shifts in `fill`
// bits and then zeros), with optional bit reversal of the two input halves (`rev_in`) and of the W-bit result
// (`rev_out`). A left shift is the same datapath with rev_in = rev_out = 1 (reverse, shift right, reverse):
// y = ({v, fill} << amt)[2W-1:W]. A plain bit reverse is amt = 0 with rev_out = 1.
// `lo` is the right-shift result before the output reversal (for JTAB, whose low bits must not wait for the
// reverse mux: it sits between imem_q and imem_addr, the fetch path).
// R3 users: JTAB (v = ISR, fill = 0, amt = lo, takes `lo`), MOV REV (amt = 0, rev_out) and the MOV src PINS
// gather (v = fill = {pins, pins}, amt = in_base: a 16-pin ring rotate). R4 users (same instance, no second
// shifter): IN (v = ISR, fill = source bits, amt = count, rev for shift-left) and OUT (v = OSR, fill = 0).
// Ruling (fix round 1): IN PINS needs the pin gather AND the ISR shift in one instruction, so IN PINS gets a
// separate 16-bit rotator (rot16.sv); this shifter carries the ISR shift.
module shifter #(
    parameter int W = 32
) (
    input  logic [W-1:0]            v,
    input  logic [W-1:0]            fill,
    input  logic [$clog2(W):0]      amt,
    input  logic                    rev_in,
    input  logic                    rev_out,
    output logic [W-1:0]            y,
    output logic [W-1:0]            lo
);
  logic [W-1:0]   v_r, f_r, t_r;
  logic [2*W-1:0] w, t;
  for (genvar k = 0; k < W; k++) begin : g_rev
    assign v_r[k] = v[W-1-k];
    assign f_r[k] = fill[W-1-k];
    assign t_r[k] = t[{k[4:3], 3'd7-k[2:0]}];
  end
  assign w  = rev_in ? {f_r, v_r} : {fill, v};
  assign t  = w >> amt;
  assign lo = t[W-1:0];
  assign y  = rev_out ? t_r : t[W-1:0];
  wire unused_ok = &{1'b0, t[2*W-1:W]};
endmodule
