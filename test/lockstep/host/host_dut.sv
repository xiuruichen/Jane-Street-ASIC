// Standalone lockstep DUT for the SPI host interface (R6a): the chip's input synchronizer, the real `host_if`
// (host_spi + host_regs + sticky flags + STATUS), a test stand-in per engine for the engine-owned registers and
// the host run/halt flop (host_eng_stub), and the chip-level flag registers the interface clears (shared IRQ
// flags). Everything that the model computes elsewhere (DMEM result queue head, TX overflow, engine flags) is
// an input driven from the Python Chip every clk, so the interface is checked against the model's exact
// timing without the DMEM/FIFO RTL. All observability (the `o_*` outputs) lives here, nothing in rtl/.
module host_dut #(
    parameter int N = 2
) (
    input  logic        clk,
    input  logic        clear,
    input  logic [7:0]  ui,
    input  logic [7:0]  irq_poke,
    input  logic [31:0] flag_poke,     // 8 bits per engine (low 6 used)
    input  logic [3:0]  ovf_set,
    input  logic        hostq_set,
    input  logic        rd_valid,
    input  logic        rd_ok,
    input  logic [31:0] rd_data,
    // pre-edge strobes
    output logic        o_op_valid,
    output logic [7:0]  o_op_cmd,
    output logic [1:0]  o_op_eng,
    output logic [15:0] o_op_addr,
    output logic [31:0] o_op_wdata,
    output logic        o_commit_valid,
    output logic        o_unf_valid,
    output logic        o_rd_req,
    output logic        o_spi_wr_err,
    output logic [3:0]  o_run,
    output logic [3:0]  o_halt,
    output logic [3:0]  o_step,
    output logic [3:0]  o_restart,
    output logic [3:0]  o_imem_we,
    output logic [7:0]  o_imem_waddr,
    output logic [31:0] o_imem_wdata,
    output logic [3:0]  o_exec_valid,
    output logic [31:0] o_exec_word,
    output logic        o_hq_valid,
    output logic [1:0]  o_hq_kind,
    output logic [1:0]  o_hq_eng,
    output logic [15:0] o_hq_addr,
    output logic [31:0] o_hq_wdata,
    output logic        o_commit,
    output logic [1:0]  o_commit_eng,
    output logic [7:0]  o_irq_clr,
    // post-edge state
    output logic        o_miso,
    output logic [31:0] o_status,
    output logic [7:0]  o_irq_flags,
    output logic [7:0]  o_irq_mask,
    output logic [2:0]  o_bitc,
    output logic [2:0]  o_nbyte,
    output logic [7:0]  o_sh,
    output logic [7:0]  o_h0,
    output logic [3:0]  o_cmd,
    output logic        o_bad,
    output logic [15:0] o_addr,
    output logic [31:0] o_acc,
    output logic [1:0]  o_wb,
    output logic        o_wdone,
    output logic        o_hdone,
    output logic [4:0]  o_dbit,
    output logic        o_dstart,
    output logic [31:0] o_out_sr,
    output logic [1:0]  o_cur,
    output logic        o_sck_prev,
    output logic [2:0]  o_outst,
    output logic [2:0]  o_discard,
    output logic [7:0] o_e0_crc_a_ctl,
    output logic [7:0] o_e1_crc_a_ctl,
    output logic [31:0] o_e0_crc_a_poly,
    output logic [31:0] o_e1_crc_a_poly,
    output logic [31:0] o_e0_crc_a_init,
    output logic [31:0] o_e1_crc_a_init,
    output logic [31:0] o_e0_crc_a_xorout,
    output logic [31:0] o_e1_crc_a_xorout,
    output logic [31:0] o_e0_crc_a_residue,
    output logic [31:0] o_e1_crc_a_residue,
    output logic [7:0] o_e0_crc_b_ctl,
    output logic [7:0] o_e1_crc_b_ctl,
    output logic [31:0] o_e0_crc_b_poly,
    output logic [31:0] o_e1_crc_b_poly,
    output logic [31:0] o_e0_crc_b_init,
    output logic [31:0] o_e1_crc_b_init,
    output logic [31:0] o_e0_crc_b_xorout,
    output logic [31:0] o_e1_crc_b_xorout,
    output logic [31:0] o_e0_crc_b_residue,
    output logic [31:0] o_e1_crc_b_residue,
    output logic [10:0] o_e0_coder_tx_cfg,
    output logic [10:0] o_e1_coder_tx_cfg,
    output logic [10:0] o_e0_coder_rx_cfg,
    output logic [10:0] o_e1_coder_rx_cfg,
    output logic [4:0] o_e0_resync_cfg,
    output logic [4:0] o_e1_resync_cfg,
    output logic [3:0]  o_crc_a_chg,
    output logic [3:0]  o_crc_b_chg,
    output logic [3:0]  o_ltx_chg,
    output logic [3:0]  o_lrx_chg
);
  logic [7:0] ui_s;
  sync2 #(.W(8)) u_sync (.clk(clk), .clear(clear), .d(ui), .q(ui_s));

  logic [N-1:0]    e_we, e_err, e_run, e_ovf;
  logic [7:0]      e_addr;
  logic [31:0]     e_wdata;
  logic [N*32-1:0] e_rdata;
  logic [N-1:0]    h_run, h_halt, h_step, h_restart, imem_we, exec_valid;
  logic [7:0]      irq_q, irq_clr, irq_mask;
  logic            irq_out, miso, hq_valid, commit_valid, rd_req;
  logic [31:0]     status;
  logic            wr_err_unused;
  logic [N-1:0]    host_ovf_unused;
  logic [N*(7+1)-1:0] x_crc_a_ctl;
  logic [N*(31+1)-1:0] x_crc_a_poly;
  logic [N*(31+1)-1:0] x_crc_a_init;
  logic [N*(31+1)-1:0] x_crc_a_xorout;
  logic [N*(31+1)-1:0] x_crc_a_residue;
  logic [N*(7+1)-1:0] x_crc_b_ctl;
  logic [N*(31+1)-1:0] x_crc_b_poly;
  logic [N*(31+1)-1:0] x_crc_b_init;
  logic [N*(31+1)-1:0] x_crc_b_xorout;
  logic [N*(31+1)-1:0] x_crc_b_residue;
  logic [N*(10+1)-1:0] x_coder_tx_cfg;
  logic [N*(10+1)-1:0] x_coder_rx_cfg;
  logic [N*(4+1)-1:0] x_resync_cfg;
  logic [N-1:0] x_ca, x_cb, x_tx, x_rx;

  logic [N*4-1:0] unused_rx_dest;
  logic [N*40-1:0] unused_ring_cfg;
  logic [N-1:0] unused_set_tx, unused_set_rx;
  host_if #(.N(N)) u_if (
      .rx_dest(unused_rx_dest), .ring_cfg(unused_ring_cfg), .set_tx(unused_set_tx), .set_rx(unused_set_rx),
      .host_unf_set('0),
      .clk(clk), .clear(clear), .sck(ui_s[7]), .cs_n(ui_s[6]), .mosi(ui_s[5]), .miso(miso),
      .eng_cfg_we(e_we), .eng_cfg_addr(e_addr), .eng_cfg_wdata(e_wdata), .eng_cfg_rdata(e_rdata),
      .eng_cfg_err(e_err), .eng_running(e_run), .eng_exec_pending('0), .eng_ovf(e_ovf), .ring_ro('0),
      .host_run(h_run), .host_halt(h_halt), .host_step(h_step), .host_restart(h_restart),
      .imem_we(imem_we), .imem_waddr(o_imem_waddr), .imem_wdata(o_imem_wdata), .exec_valid(exec_valid),
      .exec_word(o_exec_word), .hq_valid(hq_valid), .hq_kind(o_hq_kind), .hq_eng(o_hq_eng),
      .hq_addr(o_hq_addr), .hq_wdata(o_hq_wdata), .commit_valid(commit_valid), .commit_eng(o_commit_eng),
      .rd_data(rd_data), .rd_valid(rd_valid), .rd_ok(rd_ok), .rd_req(rd_req), .irq_flags(irq_q),
      .irq_flags_clr(irq_clr), .irq_out_mask(irq_mask), .irq_out(irq_out), .host_ovf_set(ovf_set[N-1:0]),
      .hostq_ovf_set(hostq_set), .wr_err_ext(1'b0), .status(status), .wr_err(wr_err_unused), .host_ovf(host_ovf_unused),
      .crc_a_ctl(x_crc_a_ctl),      .crc_a_poly(x_crc_a_poly),      .crc_a_init(x_crc_a_init),      .crc_a_xorout(x_crc_a_xorout),      .crc_a_residue(x_crc_a_residue),      .crc_b_ctl(x_crc_b_ctl),      .crc_b_poly(x_crc_b_poly),      .crc_b_init(x_crc_b_init),      .crc_b_xorout(x_crc_b_xorout),      .crc_b_residue(x_crc_b_residue),      .coder_tx_cfg(x_coder_tx_cfg),      .coder_rx_cfg(x_coder_rx_cfg),      .resync_cfg(x_resync_cfg),
      .crc_a_changed(x_ca), .crc_b_changed(x_cb), .coder_tx_changed(x_tx), .coder_rx_changed(x_rx));

  for (genvar e = 0; e < N; e++) begin : g_eng
    host_eng_stub u_stub (
        .clk(clk), .clear(clear), .cfg_we(e_we[e]), .cfg_addr(e_addr), .cfg_wdata(e_wdata),
        .cfg_rdata(e_rdata[e*32+:32]), .cfg_err(e_err[e]), .host_run(h_run[e]), .host_halt(h_halt[e]),
        .flag_poke(flag_poke[e*8+:6]), .running(e_run[e]), .ovf(e_ovf[e]));
  end

  // shared IRQ flags (the chip owns them): set by the test, W1C by the host
  always_ff @(posedge clk) begin
    if (clear) irq_q <= 8'd0;
    else       irq_q <= (irq_q & ~irq_clr) | irq_poke;
  end

  // ---- observability -----------------------------------------------------------------------------------------
  assign o_op_valid     = u_if.u_spi.op_valid;
  assign o_op_cmd       = u_if.u_spi.op_cmd;
  assign o_op_eng       = u_if.u_spi.op_eng;
  assign o_op_addr      = u_if.u_spi.op_addr;
  assign o_op_wdata     = u_if.u_spi.op_wdata;
  assign o_commit_valid = u_if.u_spi.commit_valid;
  assign o_unf_valid    = u_if.u_spi.unf_valid;
  assign o_rd_req       = rd_req;
  assign o_spi_wr_err   = u_if.u_spi.wr_err_set;
  assign o_run          = 4'(h_run);
  assign o_halt         = 4'(h_halt);
  assign o_step         = 4'(h_step);
  assign o_restart      = 4'(h_restart);
  assign o_imem_we      = 4'(imem_we);
  assign o_exec_valid   = 4'(exec_valid);
  assign o_hq_valid     = hq_valid;
  assign o_commit       = commit_valid;
  assign o_irq_clr      = irq_clr;
  assign o_miso         = miso;
  assign o_status       = status;
  assign o_irq_flags    = irq_q;
  assign o_irq_mask     = irq_mask;
  assign o_bitc         = u_if.u_spi.bitc_q;
  assign o_nbyte        = u_if.u_spi.nbyte_q;
  assign o_sh           = u_if.u_spi.sh_q;
  assign o_h0           = u_if.u_spi.h0_q;
  assign o_cmd          = u_if.u_spi.cmd_q;
  assign o_bad          = u_if.u_spi.bad_q;
  assign o_addr         = u_if.u_spi.addr_q;
  assign o_acc          = u_if.u_spi.acc_q;
  assign o_wb           = u_if.u_spi.wb_q;
  assign o_wdone        = u_if.u_spi.wdone_q;
  assign o_hdone        = u_if.u_spi.hdone_q;
  assign o_dbit         = u_if.u_spi.dbit_q;
  assign o_dstart       = u_if.u_spi.dstart_q;
  assign o_out_sr       = u_if.u_spi.out_sr_q;
  assign o_cur          = u_if.u_spi.cur_q;
  assign o_sck_prev     = u_if.u_spi.sck_prev_q;
  assign o_outst        = u_if.u_spi.outst_q;
  assign o_discard      = u_if.u_spi.discard_q;
  assign o_e0_crc_a_ctl = x_crc_a_ctl[0*8+:8];
  assign o_e1_crc_a_ctl = x_crc_a_ctl[1*8+:8];
  assign o_e0_crc_a_poly = x_crc_a_poly[0*32+:32];
  assign o_e1_crc_a_poly = x_crc_a_poly[1*32+:32];
  assign o_e0_crc_a_init = x_crc_a_init[0*32+:32];
  assign o_e1_crc_a_init = x_crc_a_init[1*32+:32];
  assign o_e0_crc_a_xorout = x_crc_a_xorout[0*32+:32];
  assign o_e1_crc_a_xorout = x_crc_a_xorout[1*32+:32];
  assign o_e0_crc_a_residue = x_crc_a_residue[0*32+:32];
  assign o_e1_crc_a_residue = x_crc_a_residue[1*32+:32];
  assign o_e0_crc_b_ctl = x_crc_b_ctl[0*8+:8];
  assign o_e1_crc_b_ctl = x_crc_b_ctl[1*8+:8];
  assign o_e0_crc_b_poly = x_crc_b_poly[0*32+:32];
  assign o_e1_crc_b_poly = x_crc_b_poly[1*32+:32];
  assign o_e0_crc_b_init = x_crc_b_init[0*32+:32];
  assign o_e1_crc_b_init = x_crc_b_init[1*32+:32];
  assign o_e0_crc_b_xorout = x_crc_b_xorout[0*32+:32];
  assign o_e1_crc_b_xorout = x_crc_b_xorout[1*32+:32];
  assign o_e0_crc_b_residue = x_crc_b_residue[0*32+:32];
  assign o_e1_crc_b_residue = x_crc_b_residue[1*32+:32];
  assign o_e0_coder_tx_cfg = x_coder_tx_cfg[0*11+:11];
  assign o_e1_coder_tx_cfg = x_coder_tx_cfg[1*11+:11];
  assign o_e0_coder_rx_cfg = x_coder_rx_cfg[0*11+:11];
  assign o_e1_coder_rx_cfg = x_coder_rx_cfg[1*11+:11];
  assign o_e0_resync_cfg = x_resync_cfg[0*5+:5];
  assign o_e1_resync_cfg = x_resync_cfg[1*5+:5];
  assign o_crc_a_chg = 4'(x_ca);
  assign o_crc_b_chg = 4'(x_cb);
  assign o_ltx_chg = 4'(x_tx);
  assign o_lrx_chg = 4'(x_rx);
  wire unused_ok = &{1'b0, irq_out, ui_s[4:0]};
endmodule
