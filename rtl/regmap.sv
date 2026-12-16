// Mirrors: sw/polyglot/regmap.py class Regmap (read/write, status_word, _g_read/_e_read, _g_write/_e_write) and
// the register tables of docs/host.md. Readback structure (RTL contract): each engine has a local mux on
// addr[7:0] (host_eng_regs, backed by engine.cfg_rdata for the engine-owned registers); this block does one
// (N+1):1 select on addr[11:8] (0 = global block, e+1 = engine e). Writes to an engine block go to that
// engine's cfg bus; the engine accepts them only while halted (store-here registers are checked in
// host_eng_regs). chip.sv-compatible shell around `host_regs`, which has two more ports (`ring_ro`: ring
// pointers for the read-only ring registers, tied 0 here; `err_clr`: ERR_FLAGS W1C mask, dropped here).
// The chip assembly instantiates `host_if` (spi + regs + flags) instead of this shell.
module regmap #(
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
    // global state
    input  logic [7:0]      irq_flags,
    output logic [7:0]      irq_flags_clr,
    output logic [7:0]      irq_out_mask,
    input  logic [31:0]     status,
    output logic            ctrl_we,
    output logic [31:0]     ctrl_val,
    output logic            wr_err_set
);
  logic [31:0] err_clr;
  logic [N*8-1:0] c8a, c8b;
  logic [N*32-1:0] c32 [8];
  logic [N*11-1:0] c11t, c11r;
  logic [N*5-1:0] c5;
  logic [N-1:0] chg [4];
  logic [N-1:0] st [6];
  logic [N*4-1:0] unused_rx_dest;
  logic [N*40-1:0] unused_ring_cfg;
  logic [N-1:0] unused_set_tx, unused_set_rx;
  host_regs #(.N(N)) u_core (
      .rx_dest(unused_rx_dest), .ring_cfg(unused_ring_cfg), .set_tx(unused_set_tx), .set_rx(unused_set_rx),
      .clk(clk), .clear(clear), .reg_we(reg_we), .reg_addr(reg_addr), .reg_wdata(reg_wdata),
      .reg_rdata(reg_rdata), .eng_cfg_we(eng_cfg_we), .eng_cfg_addr(eng_cfg_addr),
      .eng_cfg_wdata(eng_cfg_wdata), .eng_cfg_rdata(eng_cfg_rdata), .eng_cfg_err(eng_cfg_err),
      .eng_running(eng_running), .eng_exec_pending(eng_exec_pending), .ring_ro('0),
      .irq_flags(irq_flags), .irq_flags_clr(irq_flags_clr), .irq_out_mask(irq_out_mask), .status(status),
      .err_clr(err_clr), .ctrl_we(ctrl_we), .ctrl_val(ctrl_val), .wr_err_set(wr_err_set),
      .crc_a_ctl(c8a), .crc_a_poly(c32[0]), .crc_a_init(c32[1]), .crc_a_xorout(c32[2]),
      .crc_a_residue(c32[3]), .crc_b_ctl(c8b), .crc_b_poly(c32[4]), .crc_b_init(c32[5]),
      .crc_b_xorout(c32[6]), .crc_b_residue(c32[7]), .coder_tx_cfg(c11t), .coder_rx_cfg(c11r),
      .resync_cfg(c5), .crc_a_changed(chg[0]), .crc_b_changed(chg[1]), .coder_tx_changed(chg[2]),
      .coder_rx_changed(chg[3]), .st_ctx(st[0]), .st_crx(st[1]), .st_rs(st[2]), .st_crc_ctl(st[3]), .st_crc_init(st[4]),
      .st_crc_bank(st[5]));
  wire unused_ok = &{1'b0, err_clr, c8a, c8b, c32[0], c32[1], c32[2], c32[3], c32[4], c32[5], c32[6], c32[7],
                     c11t, c11r, c5, chg[0], chg[1], chg[2], chg[3], unused_rx_dest, unused_ring_cfg, unused_set_tx, unused_set_rx, st[0], st[1], st[2], st[3], st[4], st[5]};
endmodule
