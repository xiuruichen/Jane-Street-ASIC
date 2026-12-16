// Contract proof for the CRC mutation classification (scripts/mutgen/classified.json, "crc_width_1_32"):
// from reset onward, host_eng_regs never lets a CRC width outside 1..32 reach the consumers.
//   P1: the stored width of both banks (crc_a_ctl / crc_b_ctl [5:0]) is always in 1..32.
//   P2: whenever a CRC config change pulse fires (the only time the post-write width is loaded as w_ld), the
//       post-write width of the written bank is in 1..32.
// The inputs are completely free except that the first clk is a clear (power-up state is arbitrary). Proven by
// unbounded PDR (crc_width.sby). crc_width_bug.sh plants bugs in a copy of the RTL and requires this to fail.
module f_crc_width (
    input  logic        clk,
    input  logic        clear,
    input  logic        we,
    input  logic [7:0]  off,
    input  logic [31:0] wdata,
    input  logic        running,
    input  logic [31:0] eng_rdata,
    input  logic [95:0] ring_ro
);
  logic [31:0] rdata, a_poly, a_init, a_xo, a_res, b_poly, b_init, b_xo, b_res;
  logic [10:0] ctx, crx;
  logic [4:0]  rs;
  logic [7:0]  a_ctl, b_ctl;
  logic        fwd_we, err, a_chg, b_chg, tx_chg, rx_chg;
  // the commit-stage copies of off/wdata: made in host_regs in the chip, one clk behind the write
  logic [7:0]  c_off_q;
  logic [31:0] c_wdata_q;
  always @(posedge clk) begin c_off_q <= off; c_wdata_q <= wdata; end
  host_eng_regs #(.N(2), .E(0)) dut (
      .clk(clk), .clear(clear), .we(we), .off(off), .wdata(wdata), .c_off(c_off_q), .c_wdata(c_wdata_q), .running(running), .eng_rdata(eng_rdata),
      .ring_ro(ring_ro), .rdata(rdata), .fwd_we(fwd_we), .err(err),
      .crc_a_ctl(a_ctl), .crc_a_poly(a_poly), .crc_a_init(a_init), .crc_a_xorout(a_xo), .crc_a_residue(a_res),
      .crc_b_ctl(b_ctl), .crc_b_poly(b_poly), .crc_b_init(b_init), .crc_b_xorout(b_xo), .crc_b_residue(b_res),
      .coder_tx_cfg(ctx), .coder_rx_cfg(crx), .resync_cfg(rs), .crc_a_changed(a_chg), .crc_b_changed(b_chg),
      .coder_tx_changed(tx_chg), .coder_rx_changed(rx_chg));

  logic init = 1'b1;
  always @(posedge clk) init <= 1'b0;
  function automatic logic ok(input logic [5:0] w);
    ok = w >= 6'd1 && w <= 6'd32;
  endfunction
  function automatic logic ok16(input logic [5:0] w);   // bank B is at most 16 bits wide
    ok16 = w >= 6'd1 && w <= 6'd16;
  endfunction
  // the change pulses fire in the commit clk, one clk after the write, so the written value is the registered copy
  wire [5:0] post_a = (c_off_q == isa_pkg::REG_E_CRC_A_CTL_OFF) ? c_wdata_q[5:0] : a_ctl[5:0];
  wire [5:0] post_b = (c_off_q == isa_pkg::REG_E_CRC_B_CTL_OFF) ? c_wdata_q[5:0] : b_ctl[5:0];
  always @* begin
    if (init) assume (clear);
    if (!init) begin
      p1: assert (ok(a_ctl[5:0]) && ok16(b_ctl[5:0]));
      p2: assert (!a_chg || ok(post_a));
      p3: assert (!b_chg || ok16(post_b));
    end
  end
endmodule
