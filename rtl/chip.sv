// Mirrors: sw/polyglot/chip.py class Chip (step(ui_in, uio_in) -> (uo_out, uio_out, uio_oe), snapshot()) and
// docs/isa.md "Chip model": 2-flop input synchronizers, N engines (parameter N_ENGINES, baseline 2), the pin
// merge (pinmux), the shared IRQ flags and IRQ_OUT, the SPI host (spi_target + regmap), and DMEM TDM. The
// SRAM macros (per-engine IMEM, shared DMEM) are not instantiated here: their ports (`imem_*`, `dmem_*`)
// are exposed so the top level can place the macros. `clear` is the synchronous reset from the top.
// R5: the SPI host interface is host_if (host_spi + host_regs); its IMEM write port leaves the chip as `imem_we`/
// `imem_waddr`/`imem_wdata` (polyglot_chip muxes it onto the macro), EXEC injection and the TX push / RX pop host
// ops go straight to the engines. The CRC / line coder configuration and change pulses of host_if are not
// consumed yet (engine.sv wiring is R4's, see the R5 report); they end in `unused_ok`.
// Not wired until the DMEM host path lands (dmem lane): DMEM read/write and RX peek results (the result queue
// reads as empty), TX/RX rings (ring_ro tied 0).
module chip #(
    parameter int N_ENGINES = 2,
    parameter int FIFO_DEPTH = 2
) (
    input  logic                       clk,
`ifdef POLYGLOT_SIM
    // sim-only back door (POLYGLOT_SIM; absent from the synthesized chip): host ctrl masks and one engine
    // config register write, each applied on the clk edge they are driven in; OR'd with / muxed over the
    // SPI+regmap path (R6)
    input  logic [N_ENGINES-1:0]       dbg_run,
    input  logic [N_ENGINES-1:0]       dbg_halt,
    input  logic [N_ENGINES-1:0]       dbg_step,
    input  logic [N_ENGINES-1:0]       dbg_restart,
    input  logic [N_ENGINES-1:0]       dbg_tx_push,    // host TX FIFO push (one word per engine per clk)
    input  logic [N_ENGINES*32-1:0]    dbg_tx_din,
    input  logic [N_ENGINES-1:0]       dbg_rx_pop,     // host RX FIFO pop
    input  logic                       dbg_cfg_we,
    input  logic [1:0]                 dbg_cfg_eng,
    input  logic [7:0]                 dbg_cfg_addr,
    input  logic [31:0]                dbg_cfg_wdata,
`endif
    input  logic                       clear,
    input  logic [7:0]                 ui_in,
    output logic [7:0]                 uo_out,
    input  logic [7:0]                 uio_in,
    output logic [7:0]                 uio_out,
    output logic [7:0]                 uio_oe,
    // per-engine IMEM macro read port (write port added with the macro in R5)
    output logic [N_ENGINES*isa_pkg::ISA_IMEM_AW-1:0] imem_addr,
    input  logic [N_ENGINES*32-1:0]    imem_q,
    // IMEM host write (refused by host_if while the engine runs); the top muxes it onto the macro port
    output logic [N_ENGINES-1:0]       imem_we,
    output logic [7:0]                 imem_waddr,
    output logic [31:0]                imem_wdata,
    // shared DMEM macro
    output logic                       dmem_en,
    output logic                       dmem_we,
    output logic [8:0]                 dmem_addr,
    output logic [31:0]                dmem_wdata,
    input  logic [31:0]                dmem_q
);
  localparam int N = N_ENGINES;

  // host back door as seen by the engines: the debug ports in sim, constant 0 otherwise
  logic [N-1:0] h_run, h_halt, h_step, h_restart;
  logic         h_cfg_we;
  logic [N-1:0] h_tx_push, h_rx_pop;
  logic [N*32-1:0] h_tx_din;
  logic [1:0]   h_cfg_eng;
  logic [7:0]   h_cfg_addr;
  logic [31:0]  h_cfg_wdata;
  logic         wr_err_q;
`ifdef POLYGLOT_SIM
  assign {h_run, h_halt, h_step, h_restart} = {dbg_run, dbg_halt, dbg_step, dbg_restart};
  assign {h_tx_push, h_tx_din, h_rx_pop} = {dbg_tx_push, dbg_tx_din, dbg_rx_pop};
  assign {h_cfg_we, h_cfg_eng, h_cfg_addr, h_cfg_wdata} = {dbg_cfg_we, dbg_cfg_eng, dbg_cfg_addr, dbg_cfg_wdata};
`else
  assign {h_run, h_halt, h_step, h_restart} = '0;
  assign {h_tx_push, h_tx_din, h_rx_pop} = '0;
  assign {h_cfg_we, h_cfg_eng, h_cfg_addr, h_cfg_wdata} = '0;
`endif

  logic [15:0]    pin_in_raw, pin_in_s, pin_fb;
  logic [7:0]     ui_in_s;
  logic [N*16-1:0] eng_out, eng_oe;      // the engines' own pins (debug view)
  logic [N*16-1:0] eng_cout, eng_coe;    // what the chip merge sees (side-set mask shadowed one clk)
  logic [2:0]     uo_pins;
  logic [7:0]     irq_flags, irq_out_mask, irq_flags_clr;
  logic [N-1:0]   e_running, e_exec_pending, e_cfg_we, e_cfg_err, e_ovf;
  logic [N*32-1:0] e_cfg_rdata;
  logic [7:0]     cfg_addr;
  logic [31:0]    cfg_wdata;
  logic           miso, rd_req, irq_out;
  logic [31:0]    status;
  logic [N-1:0]   s_run, s_halt, s_step, s_restart, s_exec_valid;
  logic [31:0]    s_exec_word;
  logic           hq_valid, commit_valid;
  logic [1:0]     hq_kind, hq_eng, commit_eng;
  logic [15:0]    hq_addr;
  logic [31:0]    hq_wdata;
  logic [N-1:0]   s_tx_push, e_tx_push, host_ovf_set, e_rx_pop;
  logic [N*32-1:0] e_tx_din;
  // CRC bank / line coder configuration owned by the regmap (consumed by the engines once R4 wires them)
  logic [N*8-1:0]  crc_a_ctl, crc_b_ctl;
  logic [N*32-1:0] crc_a_poly, crc_a_init, crc_a_xorout, crc_a_residue;
  logic [N*32-1:0] crc_b_poly, crc_b_init, crc_b_xorout, crc_b_residue;
  logic [N*11-1:0] coder_tx_cfg, coder_rx_cfg;
  logic [N*5-1:0]  resync_cfg;
  logic [N-1:0]    crc_a_changed, crc_b_changed, coder_tx_changed, coder_rx_changed;
  logic [N*9-1:0] dm_addr_e;
  logic [N-1:0]   dm_req_e, dm_we_e, dm_gnt_e, dm_rvalid_e;
  logic [N*32-1:0] dm_wdata_e, dm_rdata_e;
  logic [N*8-1:0] e_irq_set, e_irq_clr;
  logic [N*32-1:0] e_rx_dout;
  logic [N-1:0]   e_rx_empty, e_tx_full;
  logic [31:0]    host_rdata;
  logic           host_rvalid;

  sync2 #(.W(8)) u_sync_ui (.clk(clk), .clear(clear), .d(ui_in), .q(ui_in_s));
  sync2 #(.W(16)) u_sync_pins (.clk(clk), .clear(clear), .d(pin_in_raw), .q(pin_in_s));

  pinmux #(.N(N)) u_pinmux (
      .eng_out(eng_cout), .eng_oe(eng_coe), .ui_in_pins(ui_in[4:0]), .uio_in(uio_in),
      .pin_in(pin_in_raw), .fb(pin_fb), .uio_out(uio_out), .uio_oe(uio_oe), .uo_pins(uo_pins));

  for (genvar e = 0; e < N; e++) begin : g_eng
    engine #(.FIFO_DEPTH(FIFO_DEPTH)) u_engine (
        .clk(clk), .clear(clear), .pins_in(pin_in_s | pin_fb), .pins_out(eng_out[e*16+:16]),
        .pins_oe(eng_oe[e*16+:16]),
        .chip_out(eng_cout[e*16+:16]), .chip_oe(eng_coe[e*16+:16]), .irq_in(irq_flags), .irq_set(e_irq_set[e*8+:8]), .irq_clr(e_irq_clr[e*8+:8]),
        .imem_addr(imem_addr[e*isa_pkg::ISA_IMEM_AW+:isa_pkg::ISA_IMEM_AW]), .imem_q(imem_q[e*32+:32]),
        .cfg_we(e_cfg_we[e] | (h_cfg_we & (h_cfg_eng == 2'(e)))),
        .cfg_addr(h_cfg_we ? h_cfg_addr : cfg_addr),
        .cfg_wdata(h_cfg_we ? h_cfg_wdata : cfg_wdata),
        .cfg_rdata(e_cfg_rdata[e*32+:32]), .cfg_err(e_cfg_err[e]), .host_run(h_run[e] | s_run[e]),
        .host_halt(h_halt[e] | s_halt[e]), .host_step(h_step[e] | s_step[e]),
        .host_restart(h_restart[e] | s_restart[e]),
        .host_exec_valid(s_exec_valid[e]),
        .host_exec_word(s_exec_word), .host_tx_push(e_tx_push[e]), .host_tx_din(e_tx_din[e*32+:32]),
        .host_rx_pop(e_rx_pop[e]),
        .host_rx_dout(e_rx_dout[e*32+:32]), .host_rx_empty(e_rx_empty[e]), .host_tx_full(e_tx_full[e]), .running(e_running[e]),
        .exec_pending(e_exec_pending[e]), .ovf_flag(e_ovf[e]), .dm_req(dm_req_e[e]),
        .dm_we(dm_we_e[e]), .dm_addr(dm_addr_e[e*9+:9]), .dm_wdata(dm_wdata_e[e*32+:32]),
        .dm_gnt(dm_gnt_e[e]), .dm_rdata(dm_rdata_e[e*32+:32]), .dm_rvalid(dm_rvalid_e[e]));
  end

  host_if #(.N(N)) u_hif (
      .clk(clk), .clear(clear), .sck(ui_in_s[7]), .cs_n(ui_in_s[6]), .mosi(ui_in_s[5]), .miso(miso),
      .eng_cfg_we(e_cfg_we), .eng_cfg_addr(cfg_addr), .eng_cfg_wdata(cfg_wdata), .eng_cfg_rdata(e_cfg_rdata),
      .eng_cfg_err(e_cfg_err), .eng_running(e_running), .eng_exec_pending(e_exec_pending), .eng_ovf(e_ovf),
      .ring_ro('0), .host_run(s_run), .host_halt(s_halt), .host_step(s_step), .host_restart(s_restart),
      .imem_we(imem_we), .imem_waddr(imem_waddr), .imem_wdata(imem_wdata), .exec_valid(s_exec_valid),
      .exec_word(s_exec_word), .hq_valid(hq_valid), .hq_kind(hq_kind), .hq_eng(hq_eng), .hq_addr(hq_addr),
      .hq_wdata(hq_wdata), .commit_valid(commit_valid), .commit_eng(commit_eng), .rd_data(host_rdata),
      .rd_valid(host_rvalid), .rd_ok(1'b1), .rd_req(rd_req),
      .crc_a_ctl(crc_a_ctl), .crc_a_poly(crc_a_poly), .crc_a_init(crc_a_init), .crc_a_xorout(crc_a_xorout),
      .crc_a_residue(crc_a_residue), .crc_b_ctl(crc_b_ctl), .crc_b_poly(crc_b_poly), .crc_b_init(crc_b_init),
      .crc_b_xorout(crc_b_xorout), .crc_b_residue(crc_b_residue), .coder_tx_cfg(coder_tx_cfg),
      .coder_rx_cfg(coder_rx_cfg), .resync_cfg(resync_cfg), .crc_a_changed(crc_a_changed),
      .crc_b_changed(crc_b_changed), .coder_tx_changed(coder_tx_changed), .coder_rx_changed(coder_rx_changed),
      .irq_flags(irq_flags), .irq_flags_clr(irq_flags_clr), .irq_out_mask(irq_out_mask), .irq_out(irq_out),
      .host_ovf_set(host_ovf_set), .hostq_ovf_set(1'b0), .status(status), .wr_err(wr_err_q));

  // host TX push (op kind 3, ring disabled) and RX pop commit go to the engine FIFOs; a push into a full FIFO is
  // the model's host_ovf. The sim back door (h_tx_push ...) has priority on the data bus.
  always_comb begin
    for (int e = 0; e < N; e++) begin
      s_tx_push[e]    = hq_valid && hq_kind == 2'd3 && hq_eng == 2'(e);
      host_ovf_set[e] = s_tx_push[e] && e_tx_full[e];
      e_tx_push[e]    = h_tx_push[e] | s_tx_push[e];
      e_tx_din[e*32+:32] = h_tx_push[e] ? h_tx_din[e*32+:32] : hq_wdata;
      e_rx_pop[e]     = h_rx_pop[e] | (commit_valid && commit_eng == 2'(e));
    end
  end

  // DMEM: DRD / DWR of the host go to the host slot; the result queue (peek / read results) arrives with the
  // dmem lane (host_rvalid stays 0 on the shell)
  dmem_tdm #(.N(N)) u_dmem (
      .clk(clk), .clear(clear), .eng_req(dm_req_e), .eng_we(dm_we_e), .eng_addr(dm_addr_e),
      .eng_wdata(dm_wdata_e), .eng_gnt(dm_gnt_e), .eng_rdata(dm_rdata_e),
      .eng_rvalid(dm_rvalid_e), .host_req(hq_valid && hq_kind[1] == 1'b0), .host_we(hq_kind[0]),
      .host_addr(hq_addr[8:0]), .host_wdata(hq_wdata), .host_rdata(host_rdata), .host_rvalid(host_rvalid),
      .ram_en(dmem_en), .ram_we(dmem_we), .ram_addr(dmem_addr), .ram_wdata(dmem_wdata), .ram_q(dmem_q));

  // shared IRQ flags (model Chip.step): the engines saw last clk's flags; OR of all sets, then all clears, clear wins; then the host W1C (applied at the end of the step)
  logic [7:0] irq_set_all, irq_clr_all;
  always_comb begin
    irq_set_all = '0;
    irq_clr_all = '0;
    for (int k = 0; k < N; k++) begin
      irq_set_all |= e_irq_set[k*8+:8];
      irq_clr_all |= e_irq_clr[k*8+:8];
    end
  end
  always_ff @(posedge clk) begin
    if (clear) irq_flags <= '0;
    else       irq_flags <= ((irq_flags | irq_set_all) & ~irq_clr_all) & ~irq_flags_clr;  // host W1C after the tick
  end
  assign uo_out    = {miso, irq_out, uo_pins, 3'b000};
  wire unused_ok = &{1'b0, eng_out, eng_oe, ui_in_s[4:0], rd_req, status, irq_out_mask, wr_err_q, hq_addr[15:9], crc_a_ctl, crc_b_ctl,
                     crc_a_poly, crc_a_init, crc_a_xorout, crc_a_residue, crc_b_poly, crc_b_init, crc_b_xorout,
                     crc_b_residue, coder_tx_cfg, coder_rx_cfg, resync_cfg, crc_a_changed, crc_b_changed,
                     coder_tx_changed, coder_rx_changed, e_rx_dout, e_rx_empty, hq_kind[1:0]};
endmodule
