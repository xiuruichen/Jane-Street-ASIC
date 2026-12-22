// Timing wrapper for scripts/sta_engine.sh: one engine plus its IMEM macro (a black box in the netlist, timed
// from the macro's own liberty), exactly as lyrebird_chip connects them. Every other engine port is a top port so
// the paths into and out of the engine are constrained by the SDC. Not part of any flow.
module sta_top (
    input  logic        clk,
    input  logic        clear,
    input  logic [15:0] pins_in,
    output logic [15:0] pins_out,
    output logic [15:0] pins_oe,
    output logic [15:0] chip_out,
    output logic [15:0] chip_oe,
    input  logic [7:0]  irq_in,
    output logic [7:0]  irq_set,
    output logic [7:0]  irq_clr,
    input  logic        cfg_we,
    input  logic [7:0]  cfg_addr,
    input  logic [31:0] cfg_wdata,
    output logic [31:0] cfg_rdata,
    output logic        cfg_err,
    input  logic        host_run,
    input  logic        host_halt,
    input  logic        host_step,
    input  logic        host_restart,
    // host FIFO ports are top ports so both FIFOs stay live (tied off they would constant-fold away and take the
    // autopull -> shifter path and the push/pull stall terms out of the timing)
    input  logic        host_tx_push,
    input  logic [31:0] host_tx_din,
    input  logic [7:0] crc_a_ctl,
    input  logic [31:0] crc_a_poly,
    input  logic [31:0] crc_a_init,
    input  logic [31:0] crc_a_xorout,
    input  logic [31:0] crc_a_residue,
    input  logic [7:0] crc_b_ctl,
    input  logic [31:0] crc_b_poly,
    input  logic [31:0] crc_b_init,
    input  logic [31:0] crc_b_xorout,
    input  logic [31:0] crc_b_residue,
    input  logic [10:0] coder_tx_cfg,
    input  logic [10:0] coder_rx_cfg,
    input  logic [4:0] resync_cfg,
    input  logic crc_a_changed,
    input  logic crc_b_changed,
    input  logic line_changed,
    input  logic st_ctx,
    input  logic st_crx,
    input  logic st_rs,
    input  logic st_crc_ctl,
    input  logic st_crc_init,
    input  logic st_crc_bank,
    input  logic        chain_tx_push,
    input  logic [31:0] chain_tx_din,
    input  logic        host_rx_pop,
    output logic [31:0] host_rx_dout,
    output logic        host_rx_empty,
    output logic        host_tx_full,
    output logic        ovf_flag,
    output logic        running
);
  logic [7:0]  imem_addr;
  logic [31:0] imem_q;
  logic        unused_hr, unused_ep, unused_dr, unused_dw;
  logic [31:0] unused_dwd;
  logic [8:0]  unused_da;

  engine #(.FIFO_DEPTH(2)) u_engine (
      .clk(clk), .clear(clear), .pins_in(pins_in), .pins_out(pins_out), .pins_oe(pins_oe),
      .chip_out(chip_out), .chip_oe(chip_oe), .irq_in(irq_in), .irq_set(irq_set), .irq_clr(irq_clr),
      .imem_addr(imem_addr), .imem_q(imem_q), .imem_wr(1'b0), .cfg_we(cfg_we), .cfg_addr(cfg_addr), .cfg_wdata(cfg_wdata),
      .cfg_rdata(cfg_rdata), .cfg_err(cfg_err), .host_run(host_run), .host_halt(host_halt),
      .host_step(host_step), .host_restart(host_restart), .host_exec_valid(1'b0), .host_exec_word(32'd0),
      .host_tx_push(host_tx_push), .host_tx_din(host_tx_din), .chain_tx_push(chain_tx_push), .crc_a_ctl(crc_a_ctl), .crc_a_poly(crc_a_poly), .crc_a_init(crc_a_init), .crc_a_xorout(crc_a_xorout), .crc_a_residue(crc_a_residue), .crc_b_ctl(crc_b_ctl), .crc_b_poly(crc_b_poly), .crc_b_init(crc_b_init), .crc_b_xorout(crc_b_xorout), .crc_b_residue(crc_b_residue), .coder_tx_cfg(coder_tx_cfg), .coder_rx_cfg(coder_rx_cfg), .resync_cfg(resync_cfg), .crc_a_changed(crc_a_changed), .crc_b_changed(crc_b_changed), .line_changed(line_changed), .st_ctx(st_ctx), .st_crx(st_crx), .st_rs(st_rs), .st_crc_ctl(st_crc_ctl), .st_crc_init(st_crc_init), .st_crc_bank(st_crc_bank), .chain_tx_din(chain_tx_din), .host_rx_pop(host_rx_pop), .host_rx_dout(host_rx_dout),
      .host_rx_empty(host_rx_empty), .host_tx_full(host_tx_full), .running(running), .exec_pending(unused_ep),
      .ovf_flag(ovf_flag), .dm_req(unused_dr), .dm_we(unused_dw), .dm_addr(unused_da),
      .dm_wdata(unused_dwd), .dm_gnt(1'b0), .dm_rdata(32'd0), .dm_rvalid(1'b0));

  RM_IHPSG13_1P_256x32_c2_bm_bist u_imem (
      .A_CLK(clk), .A_MEN(~clear), .A_WEN(1'b0), .A_REN(1'b1), .A_ADDR(imem_addr), .A_DIN(32'd0),
      .A_DLY(1'b1), .A_DOUT(imem_q), .A_BM(32'hFFFFFFFF), .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0),
      .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0), .A_BIST_ADDR(8'd0), .A_BIST_DIN(32'd0),
      .A_BIST_BM(32'd0));

  wire unused_ok = &{1'b0, unused_hr, unused_ep, unused_dr, unused_dw, unused_dwd, unused_da};
endmodule
