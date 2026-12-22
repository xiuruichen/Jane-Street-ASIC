// Mirrors: sw/lyrebird/chip.py class Chip (step(ui_in, uio_in) -> (uo_out, uio_out, uio_oe), snapshot()) and
// docs/isa.md "Chip model": 2-flop input synchronizers, N engines (parameter N_ENGINES, baseline 2), the pin
// merge (pinmux), the shared IRQ flags and IRQ_OUT, the SPI host (spi_target + regmap), and DMEM TDM. The
// SRAM macros (per-engine IMEM, shared DMEM) are not instantiated here: their ports (`imem_*`, `dmem_*`)
// are exposed so the top level can place the macros. `clear` is the synchronous reset from the top.
// host_if drives control, register access, IMEM writes, EXEC and direct FIFOs. DMEM queues are pending.
module chip #(
    parameter int N_ENGINES = 2,
    parameter int FIFO_DEPTH = 2
) (
    input  logic                       clk,
`ifdef LYREBIRD_SIM
    // sim-only back door (LYREBIRD_SIM; absent from the synthesized chip): host ctrl masks and one engine
    // config register write, each applied on the clk edge they are driven in; OR'd with / muxed over the
    // SPI+regmap path (R6)
    input  logic [N_ENGINES-1:0]       dbg_run,
    input  logic [N_ENGINES-1:0]       dbg_halt,
    input  logic [N_ENGINES-1:0]       dbg_step,
    input  logic [N_ENGINES-1:0]       dbg_restart,
    input  logic [N_ENGINES-1:0]       dbg_tx_push,    // host TX FIFO push (one word per engine per clk)
    input  logic [N_ENGINES*32-1:0]    dbg_tx_din,
    input  logic [N_ENGINES-1:0]       dbg_exec_valid, // host EXEC injection (one word per engine per clk)
    input  logic [N_ENGINES*32-1:0]    dbg_exec_word,
    input  logic [8:0]                 dbg_rd,         // {enable, offset}: engine cfg_rdata readback at that offset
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
    // per-engine IMEM read addresses, shared host write bus
    output logic [N_ENGINES-1:0]       imem_we,
    output logic [7:0]                 imem_waddr,
    output logic [31:0]                imem_wdata,
    output logic [N_ENGINES*isa_pkg::ISA_IMEM_AW-1:0] imem_addr,
    input  logic [N_ENGINES*32-1:0]    imem_q,
    // shared DMEM macro
    output logic                       dmem_en,
    output logic                       dmem_we,
    output logic [8:0]                 dmem_addr,
    output logic [31:0]                dmem_wdata,
    input  logic [31:0]                dmem_q
);
  localparam int N = N_ENGINES;
  localparam int SW_R = $clog2(N + 1);

  // host back door as seen by the engines: the debug ports in sim, constant 0 otherwise
  logic [N-1:0] h_run, h_halt, h_step, h_restart;
  logic         h_cfg_we;
  logic [N-1:0] h_tx_push, h_rx_pop;
  logic [N*32-1:0] h_tx_din;
  logic [N-1:0]   h_exec_valid;
  logic [N*32-1:0] h_exec_word;
  logic [8:0]     h_rd;
  logic [1:0]   h_cfg_eng;
  logic [7:0]   h_cfg_addr;
  logic [31:0]  h_cfg_wdata;
  logic         wr_err_q;
`ifdef LYREBIRD_SIM
  assign {h_run, h_halt, h_step, h_restart} = {dbg_run, dbg_halt, dbg_step, dbg_restart};
  assign {h_tx_push, h_tx_din, h_rx_pop} = {dbg_tx_push, dbg_tx_din, dbg_rx_pop};
  assign {h_exec_valid, h_exec_word} = {dbg_exec_valid, dbg_exec_word};
  assign h_rd = dbg_rd;
  assign {h_cfg_we, h_cfg_eng, h_cfg_addr, h_cfg_wdata} = {dbg_cfg_we, dbg_cfg_eng, dbg_cfg_addr, dbg_cfg_wdata};
`else
  assign {h_run, h_halt, h_step, h_restart} = '0;
  assign {h_tx_push, h_tx_din, h_rx_pop} = '0;
  assign {h_exec_valid, h_exec_word} = '0;
  assign h_rd = '0;
  assign {h_cfg_we, h_cfg_eng, h_cfg_addr, h_cfg_wdata} = '0;
`endif

  logic [15:0]    pin_in_raw, pin_in_s, pin_fb;
  logic [7:0]     ui_in_s;
  logic [N*16-1:0] eng_out, eng_oe;      // the engines' own pins (debug view)
  logic [N*16-1:0] eng_cout, eng_coe;    // what the chip merge sees (side-set mask shadowed one clk)
  logic [2:0]     uo_pins;
  logic [7:0]     irq_flags, irq_out_mask;
  logic [N-1:0]   e_running, e_exec_pending, e_cfg_we, e_cfg_err, e_ovf;
  logic [N*32-1:0] e_cfg_rdata;
  logic [7:0]     cfg_addr;
  logic [31:0]    cfg_wdata, exec_word, hq_wdata;
  logic           miso, irq_out, hq_valid;
  logic [7:0]     irq_flags_clr;
  logic [1:0]     hq_eng, hq_kind;
  logic [N-1:0]   host_run, host_halt, host_step, host_restart, exec_valid;
  logic [N*9-1:0] dm_addr_e;
  logic [N-1:0]   dm_req_e, dm_we_e;
  logic [N*32-1:0] dm_wdata_e;
  logic [N*8-1:0] e_irq_set, e_irq_clr;
  logic [N*32-1:0] e_rx_dout;
  logic [N*32-1:0] e_rx_second;
  logic [N-1:0] e_rx_two;
  logic [N*4-1:0] rx_dest;
  logic [N*40-1:0] ring_cfg;
  logic [N-1:0]   set_tx, set_rx;
  logic [15:0] hq_addr;
  logic [1:0] commit_eng;
  logic commit_valid, rd_req;
  logic [N-1:0]   e_rx_empty, e_tx_full, e_tx_room, e_tx_room2, e_host_room, host_ovf_q;
  // host ops (host_dmem) and the DMEM rings
  logic [N-1:0]   fd_unf_set;
  logic [N-1:0]   fifo_push, fifo_pop, commit_rx, hd_ovf_set, ring_rx_pop, tx_land, tx_chain, r_ovf_set, r_unf_set;
  logic [N*32-1:0] fifo_din;
  logic           hostq_ovf_set, host_ack, hp_next, res_valid, res_ok, host_rq_room;
  logic [2:0]     d_kind;
  logic [1:0]     d_e;
  logic [15:0]    d_a;
  logic [31:0]    d_w, res_word, chain_w, rd_data_q;
  logic           rd_valid_q, rd_ok_q;
  logic [N-1:0]   tx_ring_en, rx_ring_en, flush_tx;
  logic [N*9-1:0] r_tx_base, r_rx_base;
  logic [N*10-1:0] r_tx_size, r_rx_size, tx_cnt_o, rx_cnt_o;
  logic [N*9-1:0] tx_head_o, tx_tail_o, rx_head_o, rx_tail_o;
  logic [N*96-1:0] ring_ro;
  logic [N-1:0]   r_prio, unused_cfgbits, e_chain_valid;
  logic [N*32-1:0] e_chain_head;
  logic [SW_R-1:0] r_slot;
  logic           r_rdp_valid, r_hp_valid;
  logic [1:0]     r_rdp_e;

  sync2 #(.W(8)) u_sync_ui (.clk(clk), .clear(clear), .d(ui_in), .q(ui_in_s));
  sync2 #(.W(16)) u_sync_pins (.clk(clk), .clear(clear), .d(pin_in_raw), .q(pin_in_s));

  pinmux #(.N(N)) u_pinmux (
      .eng_out(eng_cout), .eng_oe(eng_coe), .ui_in_pins(ui_in[4:0]), .uio_in(uio_in),
      .pin_in(pin_in_raw), .fb(pin_fb), .uio_out(uio_out), .uio_oe(uio_oe), .uo_pins(uo_pins));

  // per-engine host config (host_eng_regs owns it; the engine keeps only its runtime state)
  logic [N*8-1:0]  hc_a_ctl, hc_b_ctl;
  logic [N*32-1:0] hc_a_poly, hc_a_init, hc_a_xor, hc_a_res, hc_b_poly, hc_b_init, hc_b_xor, hc_b_res;
  logic [N*11-1:0] hc_ctx, hc_crx;
  logic [N*5-1:0]  hc_rs;
  logic [N-1:0]    hc_a_chg, hc_b_chg, hc_ctx_chg, hc_crx_chg, hs_ctx, hs_crx, hs_rs, hs_crcctl, hs_crcinit, hs_crcbank;
  for (genvar e = 0; e < N; e++) begin : g_eng
    engine #(.FIFO_DEPTH(FIFO_DEPTH)) u_engine (
        .clk(clk), .clear(clear), .pins_in(pin_in_s | pin_fb), .pins_out(eng_out[e*16+:16]),
        .pins_oe(eng_oe[e*16+:16]),
        .chip_out(eng_cout[e*16+:16]), .chip_oe(eng_coe[e*16+:16]), .irq_in(irq_flags), .irq_set(e_irq_set[e*8+:8]), .irq_clr(e_irq_clr[e*8+:8]),
        .imem_addr(imem_addr[e*isa_pkg::ISA_IMEM_AW+:isa_pkg::ISA_IMEM_AW]), .imem_q(imem_q[e*32+:32]), .imem_wr(imem_we[e]),
        .cfg_we(e_cfg_we[e] | (h_cfg_we & (h_cfg_eng == 2'(e)))),
        .cfg_addr(h_cfg_we ? h_cfg_addr : h_rd[8] ? h_rd[7:0] : cfg_addr),
        .cfg_wdata(h_cfg_we ? h_cfg_wdata : cfg_wdata),
        .cfg_rdata(e_cfg_rdata[e*32+:32]), .cfg_err(e_cfg_err[e]), .host_run(h_run[e] | host_run[e]),
        .host_halt(h_halt[e] | host_halt[e]), .host_step(h_step[e] | host_step[e]), .host_restart(h_restart[e] | host_restart[e]),
        .host_exec_valid(h_exec_valid[e] | exec_valid[e]),
        .host_exec_word(exec_valid[e] ? exec_word : h_exec_word[e*32+:32]),
        .host_tx_push(fifo_push[e]), .chain_tx_push(tx_land[e] | tx_chain[e]), .chain_tx_din(tx_land[e] ? dmem_q : chain_w),
        .host_tx_din(fifo_din[e*32+:32]),
        .host_rx_pop(fifo_pop[e] | ring_rx_pop[e]),
        .chain_valid(e_chain_valid[e]), .chain_head(e_chain_head[e*32+:32]),
        .host_rx_second(e_rx_second[e*32+:32]), .host_rx_two(e_rx_two[e]),
        .host_rx_dout(e_rx_dout[e*32+:32]), .host_rx_empty(e_rx_empty[e]), .host_tx_full(e_tx_full[e]), .host_tx_room(e_host_room[e]), .tx_room1(e_tx_room[e]), .tx_room2(e_tx_room2[e]), .running(e_running[e]),
        .exec_pending(e_exec_pending[e]), .ovf_flag(e_ovf[e]), .dm_req(dm_req_e[e]),
        .dm_we(dm_we_e[e]), .dm_addr(dm_addr_e[e*9+:9]), .dm_wdata(dm_wdata_e[e*32+:32]),
        .dm_gnt(1'b0), .dm_rdata(32'd0), .dm_rvalid(1'b0),
        .crc_a_ctl(hc_a_ctl[e*8+:8]), .crc_a_poly(hc_a_poly[e*32+:32]), .crc_a_init(hc_a_init[e*32+:32]),
        .crc_a_xorout(hc_a_xor[e*32+:32]), .crc_a_residue(hc_a_res[e*32+:32]), .crc_b_ctl(hc_b_ctl[e*8+:8]),
        .crc_b_poly(hc_b_poly[e*32+:32]), .crc_b_init(hc_b_init[e*32+:32]), .crc_b_xorout(hc_b_xor[e*32+:32]),
        .crc_b_residue(hc_b_res[e*32+:32]), .coder_tx_cfg(hc_ctx[e*11+:11]), .coder_rx_cfg(hc_crx[e*11+:11]),
        .resync_cfg(hc_rs[e*5+:5]), .crc_a_changed(hc_a_chg[e]), .crc_b_changed(hc_b_chg[e]),
        .line_changed(hc_ctx_chg[e] | hc_crx_chg[e]), .st_ctx(hs_ctx[e]), .st_crx(hs_crx[e]), .st_rs(hs_rs[e]),
        .st_crc_ctl(hs_crcctl[e]), .st_crc_init(hs_crcinit[e]), .st_crc_bank(hs_crcbank[e]));
  end

  // ---- host ops, hostq / result queue, DMEM rings (docs/host.md "DMEM access and rings") ----------------------------
  for (genvar k = 0; k < N; k++) begin : g_ring_cfg
    assign r_tx_base[k*9+:9]  = ring_cfg[k*40 +: 9];
    assign r_tx_size[k*10+:10] = ring_cfg[k*40+10 +: 10];
    assign r_rx_base[k*9+:9]  = ring_cfg[k*40+20 +: 9];
    assign r_rx_size[k*10+:10] = ring_cfg[k*40+30 +: 10];
    assign unused_cfgbits[k] = ring_cfg[k*40+9] | ring_cfg[k*40+29];
    assign tx_ring_en[k] = |ring_cfg[k*40+10 +: 10];
    assign rx_ring_en[k] = |ring_cfg[k*40+30 +: 10];
    assign flush_tx[k] = h_restart[k] | host_restart[k];
    assign ring_ro[k*96 +: 96] = {6'd0, rx_cnt_o[k*10+:10], 6'd0, tx_cnt_o[k*10+:10], 7'd0, rx_tail_o[k*9+:9],
                                  7'd0, rx_head_o[k*9+:9], 7'd0, tx_tail_o[k*9+:9], 7'd0, tx_head_o[k*9+:9]};
  end
  assign hp_next = host_ack && (d_kind == 3'd2 || d_kind == 3'd3);
  host_dmem #(.N(N)) u_hostdm (
      .clk(clk), .clear(clear), .hq_valid, .hq_kind, .hq_eng, .hq_addr, .hq_wdata, .commit_valid, .commit_eng,
      .dbg_push(h_tx_push), .dbg_din(h_tx_din), .tx_ring_en, .rx_ring_en, .host_room(e_host_room),
      .rx_empty(e_rx_empty), .rx_dout(e_rx_dout), .rx_second(e_rx_second), .rx_two(e_rx_two),
      .dbg_pop(h_rx_pop), .chain_v(e_chain_valid), .chain_h(e_chain_head),
      .fifo_push, .fifo_din, .fifo_pop, .commit_rx, .ovf_set(hd_ovf_set), .fifo_unf_set(fd_unf_set), .hostq_ovf_set,
      .host_kind(d_kind), .host_e(d_e), .host_a(d_a), .host_w(d_w), .host_rq_room, .host_ack, .hp_next,
      .res_valid, .res_ok, .res_word, .rd_data(rd_data_q), .rd_valid(rd_valid_q), .rd_ok(rd_ok_q), .rd_req);
  // Unused coder outputs belong to the next integration slice.
  /* verilator lint_off PINCONNECTEMPTY */
  host_if #(.N(N)) u_host (
      .clk(clk), .clear(clear), .sck(ui_in_s[7]), .cs_n(ui_in_s[6]), .mosi(ui_in_s[5]),
      .miso(miso), .host_run, .host_halt, .host_step, .host_restart,
      .imem_we, .imem_waddr, .imem_wdata, .exec_valid, .exec_word,
      .hq_valid, .hq_kind, .hq_eng, .hq_addr, .hq_wdata, .commit_valid, .commit_eng, .rx_dest, .ring_cfg, .set_tx, .set_rx,
      .rd_data(rd_data_q), .rd_valid(rd_valid_q), .rd_ok(rd_ok_q), .rd_req, .ring_ro,
      .host_ovf_set(hd_ovf_set | r_ovf_set), .host_unf_set(r_unf_set | fd_unf_set), .hostq_ovf_set,
      .crc_a_ctl(hc_a_ctl), .crc_a_poly(hc_a_poly), .crc_a_init(hc_a_init), .crc_a_xorout(hc_a_xor),
      .crc_a_residue(hc_a_res), .crc_b_ctl(hc_b_ctl), .crc_b_poly(hc_b_poly), .crc_b_init(hc_b_init),
      .crc_b_xorout(hc_b_xor), .crc_b_residue(hc_b_res),
      .coder_tx_cfg(hc_ctx), .coder_rx_cfg(hc_crx), .resync_cfg(hc_rs), .crc_a_changed(hc_a_chg),
      .crc_b_changed(hc_b_chg), .coder_tx_changed(hc_ctx_chg), .coder_rx_changed(hc_crx_chg),
      .st_ctx(hs_ctx), .st_crx(hs_crx), .st_rs(hs_rs), .st_crc_ctl(hs_crcctl), .st_crc_init(hs_crcinit),
      .st_crc_bank(hs_crcbank), .eng_ovf(e_ovf),
      .eng_cfg_we(e_cfg_we), .eng_cfg_addr(cfg_addr),
      .eng_cfg_wdata(cfg_wdata), .eng_cfg_rdata(e_cfg_rdata), .eng_cfg_err(e_cfg_err),
      .eng_running(e_running), .eng_exec_pending(e_exec_pending), .irq_flags(irq_flags),
      .irq_flags_clr(irq_flags_clr), .irq_out_mask(irq_out_mask), .irq_out, .status(), .wr_err(wr_err_q), .host_ovf(host_ovf_q),
      .wr_err_ext(|(h_exec_valid & e_exec_pending)));
  /* verilator lint_on PINCONNECTEMPTY */

  dmem_rings #(.N(N)) u_rings (
      .clk(clk), .clear(clear), .rx_ne(e_chain_valid), .rx_head(e_chain_head), .tx_room1(e_tx_room), .tx_room2(e_tx_room2),
      .tx_base(r_tx_base), .tx_size(r_tx_size), .rx_base(r_rx_base), .rx_size(r_rx_size), .rx_dest,
      .set_tx, .set_rx, .commit_rx, .flush_tx, .rx_pop(ring_rx_pop), .tx_land, .tx_chain, .chain_w,
      .host_kind(d_kind), .host_e(d_e), .host_a(d_a), .host_w(d_w), .host_rq_room, .host_ack,
      .host_ovf_set(r_ovf_set), .host_unf_set(r_unf_set), .res_valid, .res_ok, .res_word,
      .ram_en(dmem_en), .ram_we(dmem_we), .ram_addr(dmem_addr), .ram_wdata(dmem_wdata), .ram_q(dmem_q),
      .slot_q(r_slot), .prio_q(r_prio), .rdp_valid(r_rdp_valid), .rdp_e(r_rdp_e), .hp_valid(r_hp_valid),
      .tx_head_o, .tx_tail_o, .rx_head_o, .rx_tail_o, .tx_cnt_o, .rx_cnt_o);

  // shared IRQ flags (model Chip.step): the engines saw last clk's flags; OR of all sets, then all clears, clear wins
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
    else       irq_flags <= (irq_flags | irq_set_all) & ~(irq_clr_all | irq_flags_clr);
  end
  // sticky wr_err and host_ovf (with their ERR_FLAGS W1C) live in host_if; the debug view reads them from there
  assign uo_out    = {miso, irq_out, uo_pins, 3'b000};
  wire unused_ok = &{1'b0, eng_out, eng_oe, wr_err_q, ui_in_s[4:0], irq_out_mask, e_tx_full, host_ovf_q, dm_req_e, dm_we_e,
                     dm_addr_e, dm_wdata_e, r_prio, r_slot, r_rdp_valid, r_rdp_e, r_hp_valid, ring_ro[0], unused_cfgbits};
endmodule
