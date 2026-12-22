// Mirrors: sw/lyrebird/divider.py class Divider (`step(resync_edge) -> tick`), docs/isa.md "SETR / SETR DIV",
// "CFG DIV_FRAC" and "RESYNC". 24-bit accumulator, period = div_int*256 + div_frac (a period below 512 acts
// as 512: at most one tick per 2 clks, pipelined fetch ruling 2026-12-16); a resync clk never ticks and
// re-phases the accumulator. `acc` is exported for the co-sim snapshot key `acc`. Each clk with `run`:
// acc += 256; if acc >= period and `allow` then tick and acc -= period; with `allow` low (guard after a tick, or
// a refetch pending) the accumulator keeps counting and the tick is due on the next allowed clk.
// With run low the accumulator holds (a halted engine does not step the divider). `acc_clr` (host restart)
// zeroes the accumulator and wins over a tick in the same clk. The sum is 25 bits wide: acc can reach
// period-1 = 2^24-2 and the addend is 256.
// `resync_edge` (RESYNC, see engine.sv) sets acc to (period >> 1) + 128 (0 when period <= 256) and suppresses the tick of that clk.
module divider (
    input  logic        clk,
    input  logic        clear,
    input  logic        run,
    input  logic        acc_clr,
    input  logic [15:0] div_int,
    input  logic [7:0]  div_frac,
    input  logic        resync_edge,
    input  logic        allow,
    output logic        tick,
    output logic [23:0] acc
);
  logic [23:0] acc_q;
  logic [24:0] period, sum, rest;
  logic        hit;

  assign period = (div_int < 16'd2) ? 25'd512 : {1'b0, div_int, div_frac};
  assign sum    = {1'b0, acc_q} + 25'd256;
  assign hit    = sum >= period;
  assign rest   = sum - period;
  assign tick   = run && hit && allow && !resync_edge;

  always_ff @(posedge clk) begin
    if (clear || acc_clr)         acc_q <= '0;
    else if (run && resync_edge)  acc_q <= period[24:1] + 24'd128;   // ruling: centre of the bit (period is at least 512 here)
    else if (run)                 acc_q <= tick ? rest[23:0] : sum[23:0];
  end

  assign acc = acc_q;
  wire unused_ok = &{1'b0, rest[24], sum[24]};
endmodule
