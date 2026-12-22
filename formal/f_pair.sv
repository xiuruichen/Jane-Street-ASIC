// F1a (e) reset and (b) non-interference, engine level: two copies of the engine in one design.
//   F_RESET (reset.sby): every input identical. One clk after any clear, all flops and the pin outputs are equal in
//     both copies although the power-up states were independent and arbitrary: a flop that clear does not
//     define would differ. The clear may come at any clk and lasts 1 clk (the engine's `clear` is the already
//     synchronized chip reset; the 2-flop reset sync and the 3-clk budget belong to the chip level).
//   F_NI (ni.sby): same program, same pins, same host and config traffic, but the shared-resource inputs the
//     program does not read differ arbitrarily: irq_in and the DMEM TDM port (dm_gnt/rdata/rvalid). The pins,
//     the PC trace (imem_addr) and every output must stay identical, and so must the state.
//     The ring data bus (chain_tx_din) may also differ in every clk without a push into this engine, and the register write
//     bus (cfg_wdata) in every clk without a write to it.
// f_chip_ni.sv is the chip-level half: the logic that the engines share keeps this engine's inputs equal.
`include "f_state_eq.svh"
module f_pair (
    input logic                             clk,
    input logic                             clear,
    input logic [15:0]                      pins_in,
    input logic [7:0]                       irq_in_a,
    input logic [7:0]                       irq_in_b,
    input logic [31:0]                      imem_q,
    input logic                             imem_wr,
    input logic                             cfg_we,
    input logic [7:0]                       cfg_addr,
    input logic [31:0]                      cfg_wdata,
    input logic [31:0]                      cfg_idle_wdata,
    input logic                             host_run,
    input logic                             host_halt,
    input logic                             host_step,
    input logic                             host_restart,
    input logic                             host_exec_valid,
    input logic [31:0]                      host_exec_word,
    input logic                             host_tx_push,
    input logic [31:0]                      host_tx_din,
    input logic [7:0] crc_a_ctl,
    input logic [31:0] crc_a_poly,
    input logic [31:0] crc_a_init,
    input logic [31:0] crc_a_xorout,
    input logic [31:0] crc_a_residue,
    input logic [7:0] crc_b_ctl,
    input logic [31:0] crc_b_poly,
    input logic [31:0] crc_b_init,
    input logic [31:0] crc_b_xorout,
    input logic [31:0] crc_b_residue,
    input logic [10:0] coder_tx_cfg,
    input logic [10:0] coder_rx_cfg,
    input logic [4:0] resync_cfg,
    input logic crc_a_changed,
    input logic crc_b_changed,
    input logic line_changed,
    input logic st_ctx,
    input logic st_crx,
    input logic st_rs,
    input logic st_crc_ctl,
    input logic st_crc_init,
    input logic st_crc_bank,
    input logic                             chain_tx_push,
    input logic [31:0]                      chain_tx_din,
    input logic [31:0]                      chain_idle_din,
    input logic                             host_rx_pop,
    input logic                             dm_gnt_a,
    input logic [31:0]                      dm_rdata_a,
    input logic                             dm_rvalid_a,
    input logic                             dm_gnt_b,
    input logic [31:0]                      dm_rdata_b,
    input logic                             dm_rvalid_b
);
`ifdef F_RESET
  wire [7:0]  irq_a = irq_in_a, irq_b = irq_in_a;
  wire [31:0] cdin_b = chain_tx_din;
  wire [31:0] cwd_b = cfg_wdata;
  wire        gnt_a = dm_gnt_a, gnt_b = dm_gnt_a, rv_a = dm_rvalid_a, rv_b = dm_rvalid_a;
  wire [31:0] rd_a = dm_rdata_a, rd_b = dm_rdata_a;
`else
  wire [7:0]  irq_a = irq_in_a, irq_b = irq_in_b;
  // the ring data bus is shared: it carries the other engine's words while this engine is not addressed
  wire [31:0] cdin_b = chain_tx_push ? chain_tx_din : chain_idle_din;
  // so is the register write bus: it carries the other engine's data while no write to this engine commits
  wire [31:0] cwd_b = cfg_we || st_ctx || st_crx || st_rs || st_crc_ctl || st_crc_init ? cfg_wdata : cfg_idle_wdata;
  wire        gnt_a = dm_gnt_a, gnt_b = dm_gnt_b, rv_a = dm_rvalid_a, rv_b = dm_rvalid_b;
  wire [31:0] rd_a = dm_rdata_a, rd_b = dm_rdata_b;
`endif

  // the program does not read the shared IRQ flags: no WAIT IRQ, no JMP IRQ_SET, no IRQ op, in IMEM or EXEC
  function automatic logic reads_irq(input logic [31:0] w);
    logic [4:0] op;
    op = w[isa_pkg::ISA_OP_LSB+:isa_pkg::ISA_OP_W];
    return (op == isa_pkg::OP_IRQ) ||
           (op == isa_pkg::OP_WAIT && w[isa_pkg::F_WAIT_SRC_LSB+:isa_pkg::F_WAIT_SRC_W] == isa_pkg::WAITSRC_IRQ) ||
           (op == isa_pkg::OP_JMP && w[isa_pkg::F_JMP_COND_LSB+:isa_pkg::F_JMP_COND_W] == isa_pkg::COND_IRQ_SET);
  endfunction
  always_comb begin
    assume (!reads_irq(imem_q));
    assume (!reads_irq(host_exec_word));
  end

  // host config inputs obey what host_eng_regs guarantees: CRC widths 1..32, coder bits 3:2 are zero, and a LINE rebuild
  // (a host config write, which needs a halted engine and a whole SPI frame) never meets pending CRC bits
  // (they drain in at most 32 clks, a frame is longer)
  always_comb begin
    assume (crc_a_ctl[5:0] >= 6'd1 && crc_a_ctl[5:0] <= 6'd32 && crc_b_ctl[5:0] >= 6'd1 && crc_b_ctl[5:0] <= 6'd16);   // bank B is at most 16 bits wide
    assume (coder_tx_cfg[3:2] == 2'd0 && coder_rx_cfg[3:2] == 2'd0);
    assume (!line_changed || a.cp_cnt_q == 6'd0 && b.cp_cnt_q == 6'd0);
  end

  logic seen_clear_q = 1'b0;   // 1 from the clk after the first clear
  always_ff @(posedge clk) if (clear) seen_clear_q <= 1'b1;

  logic [15:0] po_a, po_b, oe_a, oe_b, co_a, co_b, ce_a, ce_b;
  logic [7:0]  is_a, is_b, ic_a, ic_b;
  logic [isa_pkg::ISA_IMEM_AW-1:0] ia_a, ia_b;
  logic [31:0] cr_a, cr_b, rxd_a, rxd_b, dmw_a, dmw_b;
  logic        err_a, err_b, rxe_a, rxe_b, txf_a, txf_b, run_a, run_b, ep_a, ep_b, ovf_a, ovf_b;
  logic        room_a, room_b, r1_a, r1_b, r2_a, r2_b;
  logic        two_a, two_b;
  logic        valid_a, valid_b;
  logic [31:0] head_a, head_b;
  logic [31:0] second_a, second_b;
  logic        dmr_a, dmr_b, dmwe_a, dmwe_b;
  logic [8:0]  dma_a, dma_b;

  engine a (.clk(clk), .clear(clear), .pins_in(pins_in), .pins_out(po_a), .pins_oe(oe_a), .chip_out(co_a),
            .chip_oe(ce_a), .irq_in(irq_a), .irq_set(is_a), .irq_clr(ic_a), .imem_addr(ia_a), .imem_q(imem_q), .imem_wr(imem_wr),
            .cfg_we(cfg_we), .cfg_addr(cfg_addr), .cfg_wdata(cfg_wdata), .cfg_rdata(cr_a), .cfg_err(err_a),
            .host_run(host_run), .host_halt(host_halt), .host_step(host_step), .host_restart(host_restart),
            .host_exec_valid(host_exec_valid), .host_exec_word(host_exec_word), .host_tx_push(host_tx_push),
            .host_tx_din(host_tx_din), .chain_tx_push(chain_tx_push), .crc_a_ctl(crc_a_ctl), .crc_a_poly(crc_a_poly), .crc_a_init(crc_a_init), .crc_a_xorout(crc_a_xorout), .crc_a_residue(crc_a_residue), .crc_b_ctl(crc_b_ctl), .crc_b_poly(crc_b_poly), .crc_b_init(crc_b_init), .crc_b_xorout(crc_b_xorout), .crc_b_residue(crc_b_residue), .coder_tx_cfg(coder_tx_cfg), .coder_rx_cfg(coder_rx_cfg), .resync_cfg(resync_cfg), .crc_a_changed(crc_a_changed), .crc_b_changed(crc_b_changed), .line_changed(line_changed), .st_ctx(st_ctx), .st_crx(st_crx), .st_rs(st_rs), .st_crc_ctl(st_crc_ctl), .st_crc_init(st_crc_init), .st_crc_bank(st_crc_bank), .chain_tx_din(chain_tx_din), .host_rx_pop(host_rx_pop), .host_rx_dout(rxd_a),
            .host_rx_two(two_a), .host_rx_second(second_a),
            .chain_valid(valid_a), .chain_head(head_a),
            .host_rx_empty(rxe_a), .host_tx_full(txf_a), .host_tx_room(room_a), .tx_room1(r1_a), .tx_room2(r2_a), .running(run_a), .exec_pending(ep_a),
            .ovf_flag(ovf_a), .dm_req(dmr_a), .dm_we(dmwe_a), .dm_addr(dma_a), .dm_wdata(dmw_a),
            .dm_gnt(gnt_a), .dm_rdata(rd_a), .dm_rvalid(rv_a));
  engine b (.clk(clk), .clear(clear), .pins_in(pins_in), .pins_out(po_b), .pins_oe(oe_b), .chip_out(co_b),
            .chip_oe(ce_b), .irq_in(irq_b), .irq_set(is_b), .irq_clr(ic_b), .imem_addr(ia_b), .imem_q(imem_q), .imem_wr(imem_wr),
            .cfg_we(cfg_we), .cfg_addr(cfg_addr), .cfg_wdata(cwd_b), .cfg_rdata(cr_b), .cfg_err(err_b),
            .host_run(host_run), .host_halt(host_halt), .host_step(host_step), .host_restart(host_restart),
            .host_exec_valid(host_exec_valid), .host_exec_word(host_exec_word), .host_tx_push(host_tx_push),
            .host_tx_din(host_tx_din), .chain_tx_push(chain_tx_push), .crc_a_ctl(crc_a_ctl), .crc_a_poly(crc_a_poly), .crc_a_init(crc_a_init), .crc_a_xorout(crc_a_xorout), .crc_a_residue(crc_a_residue), .crc_b_ctl(crc_b_ctl), .crc_b_poly(crc_b_poly), .crc_b_init(crc_b_init), .crc_b_xorout(crc_b_xorout), .crc_b_residue(crc_b_residue), .coder_tx_cfg(coder_tx_cfg), .coder_rx_cfg(coder_rx_cfg), .resync_cfg(resync_cfg), .crc_a_changed(crc_a_changed), .crc_b_changed(crc_b_changed), .line_changed(line_changed), .st_ctx(st_ctx), .st_crx(st_crx), .st_rs(st_rs), .st_crc_ctl(st_crc_ctl), .st_crc_init(st_crc_init), .st_crc_bank(st_crc_bank), .chain_tx_din(cdin_b), .host_rx_pop(host_rx_pop), .host_rx_dout(rxd_b),
            .host_rx_two(two_b), .host_rx_second(second_b),
            .chain_valid(valid_b), .chain_head(head_b),
            .host_rx_empty(rxe_b), .host_tx_full(txf_b), .host_tx_room(room_b), .tx_room1(r1_b), .tx_room2(r2_b), .running(run_b), .exec_pending(ep_b),
            .ovf_flag(ovf_b), .dm_req(dmr_b), .dm_we(dmwe_b), .dm_addr(dma_b), .dm_wdata(dmw_b),
            .dm_gnt(gnt_b), .dm_rdata(rd_b), .dm_rvalid(rv_b));

  logic p_clear_q = 1'b0;     // the previous clk was a clear
  always_ff @(posedge clk) p_clear_q <= clear;

`ifdef F_RESET
  // E1: one clk after a clear every flop (and so every output) is the same in both copies, whatever the power-up or
  // previous state was. This is a 1-step property (no history), proven by 1-induction, hence unbounded.
  always_comb begin
    if (p_clear_q) begin
      assert (`F_STATE_EQ(a, b));
      assert (`F_FIFO_WORDS_EQ(a, b, u_txf, 0) && `F_FIFO_WORDS_EQ(a, b, u_txf, 1));
      assert (`F_FIFO_WORDS_EQ(a, b, u_rxf, 0) && `F_FIFO_WORDS_EQ(a, b, u_rxf, 1));
      assert (po_a == po_b && oe_a == oe_b && co_a == co_b && ce_a == ce_b && ia_a == ia_b);
    end
  end
`else
  always_comb assume (`F_CONGR(a, b));
  always_comb begin
    if (seen_clear_q) begin
      // strengthening: FIFO pointer/count consistency (also proven alone in f_fifo.sv, C1/C2) so that the live-slot
      // words are exactly the slots a push writes next
      assert (`F_FIFO_PTR_OK(a, u_txf) && `F_FIFO_PTR_OK(b, u_txf) && `F_FIFO_PTR_OK(a, u_rxf) && `F_FIFO_PTR_OK(b, u_rxf));
      // state: the other engine/IRQ traffic changed none (F_NI)
      assert (`F_STATE_EQ(a, b));
      // Carry the input restriction through the pending EXEC queue.
      // predecode (engine.pd_q): the registered flags are the predecode of the current instruction word
      assert (a.pd_q == a.pd_chk && b.pd_q == b.pd_chk);
      // CRC step pipeline flops (registered parameters, RX bit stage): equal between the copies. Not part of F_STATE_EQ:
      // they depend on pre-clear garbage in the first clear clk, which the reset check (one clear) cannot exclude.
      assert (a.rx_pend_q == b.rx_pend_q && a.rx_bit_q == b.rx_bit_q && a.rx_bank_q == b.rx_bank_q);
      assert (a.crc_poly_w == b.crc_poly_w && a.crc_width_w == b.crc_width_w && a.crc_refout_w == b.crc_refout_w);
      // registered stall compares (engine oln_q/iln_q/emq_q): equal between the copies; their equality with the live
      // compares is checked in simulation (engine.sv $error), the chk wires being too heavy for the 1-induction proof
      assert (a.n6_dat == a.n6 && a.n6_ltx == a.n6 && a.n6_rx == a.n6 && a.n6_cp == a.n6);
      assert (b.n6_dat == b.n6 && b.n6_ltx == b.n6 && b.n6_rx == b.n6 && b.n6_cp == b.n6);
      assert (a.oln_q == b.oln_q && a.iln_q == b.iln_q && a.emq_q == b.emq_q);
      assert (a.oln_q == a.oln_chk && a.iln_q == a.iln_chk && a.emq_q == a.emq_chk);
      assert (b.oln_q == b.oln_chk && b.iln_q == b.iln_chk && b.emq_q == b.emq_chk);
      // adv_nw drops the WAIT stall: for every op-gated enable (all ops but WAIT) it equals adv
      assert ((a.is_wait || a.adv_nw == a.adv) && (b.is_wait || b.adv_nw == b.adv));
      // registered delay_left == 0
      assert (a.dl_zero_q == (a.delay_left_q == '0) && b.dl_zero_q == (b.delay_left_q == '0));
      assert (a.ps_dup == {a.pd_chk[13], a.pd_chk[8], a.pd_chk[7]} && b.ps_dup == {b.pd_chk[13], b.pd_chk[8], b.pd_chk[7]});
      // the current word is IRQ-free: ir_q is the previous clk's imem_q or the held EXEC word, both assumed so above
      assert (!reads_irq(a.u_fetch.ir_q) && !reads_irq(b.u_fetch.ir_q));
      assert (`F_FIFO_WORDS_EQ(a, b, u_txf, 0) && `F_FIFO_WORDS_EQ(a, b, u_txf, 1));
      assert (`F_FIFO_WORDS_EQ(a, b, u_rxf, 0) && `F_FIFO_WORDS_EQ(a, b, u_rxf, 1));
      // observable: the pins (engine view and chip view), the PC trace, and every other output
      assert (po_a == po_b);
      assert (oe_a == oe_b);
      assert (co_a == co_b);
      assert (ce_a == ce_b);
      assert (ia_a == ia_b);
      assert (is_a == is_b && ic_a == ic_b);
      assert (cr_a == cr_b && err_a == err_b && (rxe_a || rxd_a == rxd_b) && rxe_a == rxe_b && txf_a == txf_b);
      // A full FIFO can still accept a push if this cycle also pops.
      assert (room_a == room_b && r1_a == r1_b && r2_a == r2_b);
      assert (two_a == two_b && (!two_a || second_a == second_b));
      assert (valid_a == valid_b && (!valid_a || head_a == head_b));
      assert (run_a == run_b && ep_a == ep_b && ovf_a == ovf_b);
      assert (dmr_a == dmr_b && dmwe_a == dmwe_b && dma_a == dma_b && dmw_a == dmw_b);
    end
  end
`endif
  always_comb cover (seen_clear_q && run_a && co_a != '0);
endmodule
