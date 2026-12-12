// Mirrors: the IN PINS / MOV src PINS pin gather of sw/polyglot/engine_ops.py: bit k of the gathered word is pin
// (in_base + k) mod 16. `y` is the 16-bit ring rotate right by `base` (the 32-bit gather is {y, y}).
// Fix-round-1 ruling (R3 review): IN PINS needs the gather AND the ISR shift in one instruction, so it gets this
// separate 16-bit rotator instead of borrowing the shared funnel shifter; the shared shifter keeps the ISR shift.
// R3's MOV src PINS still gathers through the shifter (MOV has no second shift). Not instantiated until R4.
// Area (yosys abc, IHP sg13cmos5l typ): see docs/research/spike-results.md "R3 fix round 1".
module rot16 (
    input  logic [15:0] pins,
    input  logic [3:0]  base,
    output logic [15:0] y
);
  logic [31:0] dbl;
  assign dbl = {pins, pins} >> base;
  assign y   = dbl[15:0];
  wire unused_ok = &{1'b0, dbl[31:16]};
endmodule
