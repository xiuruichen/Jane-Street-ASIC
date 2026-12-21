// Mirrors: sw/polyglot/regmap.py class Regmap (read, write, status_word, _g_read/_g_write) and the register
// tables of docs/host.md "Register map (P7c)". Core of `regmap` (the shell wraps it with the chip.sv port list;
// `host_if` uses it directly). Constants come from isa_pkg (generated from the model).
//
// Address: addr[15:12] must be 0; addr[11:8] selects the block (0 = global, e+1 = engine e, above N reads 0 and
// a write sets wr_err); addr[7:0] is the word-aligned offset. Readback structure (RTL contract, ruling): every
// engine block has a local mux on the offset (`host_eng_regs`), this block does one (N+1):1 select on
// addr[11:8]. `reg_rdata` is combinational in `reg_addr` (the SPI target reads at the latch edge).
// Writes (`reg_we`) commit one clk later than the op (docs/host.md "Register write commit"): clk k validates and
// registers the strobe, offset and data, clk k+1 applies them (storage, engine forward, global effects, wr_err).
// Engine-owned registers are forwarded on
// the engines' shared local bus (eng_cfg_addr/wdata, one eng_cfg_we per engine); eng_cfg_addr always carries the
// offset of reg_addr so the engines' local readback mux (eng_cfg_rdata) follows the read address too.
//
// Ports beyond the chip.sv shell (the shell `regmap` ties them off):
//   ring_ro  per engine 6 x 16 bit ring pointers (tx head, tx tail, rx head, rx tail, tx count, rx count)
//   err_clr  W1C mask for ERR_FLAGS in STATUS bit positions (isa_pkg::REG_ERR_W1C), cleared by the chip's flags
// `wr_err_set` covers: invalid block or address, a write to a read-only or unmapped register, a refused
// store-here write (running engine or invalid value), and any engine `eng_cfg_err`.
module host_regs #(
    parameter int N = 2
) (
    input  logic            clk,
    input  logic            clear,
    // host register port (from spi_target)
    input  logic            reg_we,
    input  logic [15:0]     reg_addr,
    input  logic [31:0]     reg_wdata,
    output logic [31:0]     reg_rdata,
    // per-engine local register bus
    output logic [N-1:0]    eng_cfg_we,
    output logic [7:0]      eng_cfg_addr,
    output logic [31:0]     eng_cfg_wdata,
    input  logic [N*32-1:0] eng_cfg_rdata,
    input  logic [N-1:0]    eng_cfg_err,
    input  logic [N-1:0]    eng_running,
    input  logic [N-1:0]    eng_exec_pending,
    input  logic [N*96-1:0] ring_ro,
    // CRC bank / line coder configuration per engine (single owner), change pulses (see host_eng_regs)
    output logic [N*(7+1)-1:0] crc_a_ctl,
    output logic [N*(31+1)-1:0] crc_a_poly,
    output logic [N*(31+1)-1:0] crc_a_init,
    output logic [N*(31+1)-1:0] crc_a_xorout,
    output logic [N*(31+1)-1:0] crc_a_residue,
    output logic [N*(7+1)-1:0] crc_b_ctl,
    output logic [N*(31+1)-1:0] crc_b_poly,
    output logic [N*(31+1)-1:0] crc_b_init,
    output logic [N*(31+1)-1:0] crc_b_xorout,
    output logic [N*(31+1)-1:0] crc_b_residue,
    output logic [N*(10+1)-1:0] coder_tx_cfg,
    output logic [N*(10+1)-1:0] coder_rx_cfg,
    output logic [N*(4+1)-1:0] resync_cfg,
    output logic [N*4-1:0] rx_dest,
    output logic [N*40-1:0] ring_cfg,
    output logic [N-1:0]   set_tx,
    output logic [N-1:0]   set_rx,
    output logic [N-1:0]    crc_a_changed,
    output logic [N-1:0]    crc_b_changed,
    output logic [N-1:0]    coder_tx_changed,
    output logic [N-1:0]    coder_rx_changed,
    output logic [N-1:0]    st_ctx,
    output logic [N-1:0]    st_crx,
    output logic [N-1:0]    st_rs,
    output logic [N-1:0]    st_crc_ctl,
    output logic [N-1:0]    st_crc_init,
    output logic [N-1:0]    st_crc_bank,
    // global state
    input  logic [7:0]      irq_flags,
    output logic [7:0]      irq_flags_clr,
    output logic [7:0]      irq_out_mask,
    input  logic [31:0]     status,
    output logic [31:0]     err_clr,
    output logic            ctrl_we,
    output logic [31:0]     ctrl_val,
    output logic            wr_err_set
);
  logic [3:0] sel;
  logic [7:0] off;
  logic       blk_ok, g_we, e_hit;
  logic [31:0] g_rd;
  logic [N*32-1:0] e_rd;
  logic [N-1:0] e_err, e_fwd;
  logic g_err;
  logic        g_we_q, bad_q, gerr_q;   // commit stage (clk k+1)
  logic [7:0]  off_q;
  logic [31:0] wdata_q;

  assign sel = reg_addr[11:8];
  assign off = {reg_addr[7:2], 2'b00};
  assign blk_ok = reg_addr[15:12] == 4'd0 && sel <= 4'(N);
  assign g_we = reg_we & blk_ok & (sel == 4'd0);
  assign e_hit = reg_we & blk_ok & (sel != 4'd0);

  always_ff @(posedge clk) begin
    off_q   <= off;
    wdata_q <= reg_wdata;
    if (clear) begin
      g_we_q <= 1'b0; bad_q <= 1'b0; gerr_q <= 1'b0;
    end else begin
      g_we_q <= g_we && (off == isa_pkg::REG_G_IRQ_FLAGS_OFF || off == isa_pkg::REG_G_IRQ_OUT_MASK_OFF ||
                         off == isa_pkg::REG_G_ERR_FLAGS_OFF || off == isa_pkg::REG_G_CTRL_OFF);
      bad_q  <= reg_we & ~blk_ok;
      gerr_q <= g_err;
    end
  end

  // the engines' local bus carries the committing write's offset during the commit clk, else the read offset
  assign eng_cfg_addr  = (|e_fwd) ? off_q : off;
  assign eng_cfg_wdata = wdata_q;
  assign eng_cfg_we    = e_fwd;

  for (genvar e = 0; e < N; e++) begin : g_e
    host_eng_regs #(.N(N), .E(e)) u_regs (
        .clk(clk), .clear(clear), .we(e_hit && sel == 4'(e + 1)), .off(off), .wdata(reg_wdata), .c_off(off_q), .c_wdata(wdata_q),
        .running(eng_running[e]), .eng_rdata(eng_cfg_rdata[e*32+:32]), .ring_ro(ring_ro[e*96+:96]),
        .rdata(e_rd[e*32+:32]), .fwd_we(e_fwd[e]), .err(e_err[e]),
        .crc_a_ctl(crc_a_ctl[e*8+:8]), .crc_a_poly(crc_a_poly[e*32+:32]), .crc_a_init(crc_a_init[e*32+:32]),
        .crc_a_xorout(crc_a_xorout[e*32+:32]), .crc_a_residue(crc_a_residue[e*32+:32]), .crc_b_ctl(crc_b_ctl[e*8+:8]),
        .crc_b_poly(crc_b_poly[e*32+:32]), .crc_b_init(crc_b_init[e*32+:32]), .crc_b_xorout(crc_b_xorout[e*32+:32]),
        .crc_b_residue(crc_b_residue[e*32+:32]), .coder_tx_cfg(coder_tx_cfg[e*11+:11]), .coder_rx_cfg(coder_rx_cfg[e*11+:11]),
        .resync_cfg(resync_cfg[e*5+:5]), .crc_a_changed(crc_a_changed[e]), .crc_b_changed(crc_b_changed[e]),
        .rx_dest(rx_dest[e*4+:4]), .ring_cfg(ring_cfg[e*40+:40]), .set_tx(set_tx[e]), .set_rx(set_rx[e]),
        .coder_tx_changed(coder_tx_changed[e]), .coder_rx_changed(coder_rx_changed[e]),
        .st_ctx(st_ctx[e]), .st_crx(st_crx[e]), .st_rs(st_rs[e]), .st_crc_ctl(st_crc_ctl[e]),
        .st_crc_init(st_crc_init[e]), .st_crc_bank(st_crc_bank[e]));
  end

  // ---- global block -----------------------------------------------------------------------------------------
  logic [7:0] mask_q;
  always_ff @(posedge clk) begin
    if (clear) mask_q <= 8'd0;
    else if (g_we_q && off_q == isa_pkg::REG_G_IRQ_OUT_MASK_OFF) mask_q <= wdata_q[7:0];
  end
  assign irq_out_mask = mask_q;
  assign irq_flags_clr = (g_we_q && off_q == isa_pkg::REG_G_IRQ_FLAGS_OFF) ? wdata_q[7:0] : 8'd0;
  assign err_clr = (g_we_q && off_q == isa_pkg::REG_G_ERR_FLAGS_OFF) ? (wdata_q & isa_pkg::REG_ERR_W1C) : 32'd0;
  assign ctrl_we = g_we_q && off_q == isa_pkg::REG_G_CTRL_OFF;
  assign ctrl_val = wdata_q;
  assign g_err = g_we && !(off == isa_pkg::REG_G_IRQ_FLAGS_OFF || off == isa_pkg::REG_G_IRQ_OUT_MASK_OFF ||
                           off == isa_pkg::REG_G_ERR_FLAGS_OFF || off == isa_pkg::REG_G_CTRL_OFF);

  always_comb begin
    g_rd = 32'd0;
    case (off)
      isa_pkg::REG_G_ID_OFF:          g_rd = isa_pkg::REG_G_ID_RST;
      isa_pkg::REG_G_VERSION_OFF:     g_rd = isa_pkg::REG_G_VERSION_RST;
      isa_pkg::REG_G_CTRL_STATUS_OFF: g_rd = {12'd0, 4'(eng_exec_pending), 4'd0, 4'(N), 4'd0, status[3:0]};
      isa_pkg::REG_G_IRQ_FLAGS_OFF:   g_rd = {24'd0, irq_flags};
      isa_pkg::REG_G_IRQ_OUT_MASK_OFF: g_rd = {24'd0, mask_q};
      isa_pkg::REG_G_ERR_FLAGS_OFF:   g_rd = status & isa_pkg::REG_ERR_BITS;
      isa_pkg::REG_G_STATUS_OFF:      g_rd = status;
      default:                        g_rd = 32'd0;
    endcase
  end

  // ---- (N+1):1 select on addr[11:8] -------------------------------------------------------------------------
  always_comb begin
    reg_rdata = 32'd0;
    if (blk_ok) begin
      if (sel == 4'd0) reg_rdata = g_rd;
      else
        for (int e = 0; e < N; e++) if (sel == 4'(e + 1)) reg_rdata = e_rd[e*32+:32];
    end
  end

  assign wr_err_set = bad_q | gerr_q | (|e_err) | (|eng_cfg_err);
  wire unused_ok = &{1'b0, reg_addr[1:0]};
endmodule
