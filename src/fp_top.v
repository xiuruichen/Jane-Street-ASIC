/*
 * FP4 spike (throwaway, branch fp4-hybrid): hybrid N=3. Three REAL engines (rtl/engine.sv from main, with the
 * ALU adder replaced by a Kogge-Stone module, see src/engine_hyb.sv) plus per-engine skeleton filler
 * (src/filler.v: two CRC banks, two FIFOs, two line TX/RX pairs) standing in for the logic R4/Phase 3 will add
 * (about 57k um2 per engine). 3 x 256x32 IMEM, 1 x 512x32 DMEM (TDM). Timing / area / routability proxy only.
 * The filler is driven by registered input pins and is NOT wired into the engine's own datapath: it adds area
 * and routing demand, not engine timing paths.
 *
 * Host interface (ui_in registered), same as the FP3 spikes:
 *   ui_in[7:6] mode: 00 run, 01 set addr (uio_in), 10 shift byte into wlatch, 11 write + addr++
 *   ui_in[5:4] in write mode: target 0..2 = IMEM i, 3 = command (cmd = addr[7:6])
 *       cmd 0: engine cfg write      (engine = addr[5:4], cfg_sel = addr[3:0], data = wlatch)
 *       cmd 1: engine TX FIFO push   (engine = addr[5:4], data = wlatch)
 *       cmd 2: host control register (hc = wlatch[15:0]: per engine run, halt, step, restart)
 *       cmd 3: IRQ flag input register (wlatch[7:0]) and host EXEC word (valid pulse, engine = addr[5:4])
 *   ui_in[5:4] in run mode: uo_out select, 0..2 = engine next pc, 3 = DMEM dout[7:0]
 *   ui_in[0] in run mode: uio_oe all on
 */
`default_nettype none

module fp_top (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [7:0] ui_in,
    input  wire [7:0] uio_in,
    output wire [7:0] uo_out,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe
);
  localparam NE = 3;

  // ---- registered inputs ----
  reg [7:0] ui_q;
  reg [7:0] data_q;
  reg       men_q;
  always @(posedge clk) begin
    ui_q   <= ui_in;
    data_q <= uio_in;
    men_q  <= rst_n;
  end
  wire [1:0] mode_q = ui_q[7:6];
  wire [1:0] tsel_q = ui_q[5:4];
  wire halted = (mode_q != 2'd0);
  wire is_run = ~halted;
  wire is_addr = (mode_q == 2'd1);
  wire is_shift = (mode_q == 2'd2);
  wire is_wr = (mode_q == 2'd3);
  wire clear = ~men_q;  // not held while halted: host FIFO pushes and cfg writes happen then

  // ---- load interface ----
  reg [7:0] ld_addr;
  reg [31:0] wlatch;
  always @(posedge clk) begin
    if (!men_q) ld_addr <= 8'd0;
    else if (is_addr | is_wr) ld_addr <= is_wr ? ld_addr + 8'd1 : data_q;
    if (is_shift) wlatch <= {wlatch[23:0], data_q};
  end
  wire cmd_wr = is_wr & (tsel_q == 2'd3);
  wire [1:0] cmd = ld_addr[7:6];
  wire [1:0] cmd_eng = ld_addr[5:4];
  wire [3:0] cmd_sel = ld_addr[3:0];

  // ---- host control registers ----
  reg [15:0] hc_q;
  reg [7:0]  irq_q;
  reg        exec_q;
  reg [2:0]  exec_e_q;
  always @(posedge clk) begin
    if (!men_q) begin
      hc_q <= 16'd0; irq_q <= 8'd0; exec_q <= 1'b0; exec_e_q <= 3'd0;
    end else begin
      if (cmd_wr & (cmd == 2'd2)) hc_q <= wlatch[15:0];
      if (cmd_wr & (cmd == 2'd3)) irq_q <= wlatch[7:0];
      exec_q <= cmd_wr & (cmd == 2'd3) & cmd_sel[0];
      exec_e_q <= {1'b0, cmd_eng};
    end
  end

  // ---- IMEM macros (explicit instances: instance names are MACROS paths) ----
  wire [95:0] imem_dout;
  wire [23:0] ia_flat;      // engine next-pc outputs (imem_addr)
  wire [7:0] ia0 = halted ? ld_addr : ia_flat[7:0];
  wire [7:0] ia1 = halted ? ld_addr : ia_flat[15:8];
  wire [7:0] ia2 = halted ? ld_addr : ia_flat[23:16];
  wire wen0 = is_wr & (tsel_q == 2'd0);
  wire wen1 = is_wr & (tsel_q == 2'd1);
  wire wen2 = is_wr & (tsel_q == 2'd2);

  RM_IHPSG13_1P_256x32_c2_bm_bist imem0 (
      .A_CLK(clk), .A_MEN(men_q), .A_WEN(wen0), .A_REN(~wen0), .A_ADDR(ia0), .A_DIN(wlatch),
      .A_DLY(1'b1), .A_DOUT(imem_dout[31:0]), .A_BM(32'hFFFFFFFF),
      .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0),
      .A_BIST_ADDR(8'd0), .A_BIST_DIN(32'd0), .A_BIST_BM(32'd0));
  RM_IHPSG13_1P_256x32_c2_bm_bist imem1 (
      .A_CLK(clk), .A_MEN(men_q), .A_WEN(wen1), .A_REN(~wen1), .A_ADDR(ia1), .A_DIN(wlatch),
      .A_DLY(1'b1), .A_DOUT(imem_dout[63:32]), .A_BM(32'hFFFFFFFF),
      .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0),
      .A_BIST_ADDR(8'd0), .A_BIST_DIN(32'd0), .A_BIST_BM(32'd0));
  RM_IHPSG13_1P_256x32_c2_bm_bist imem2 (
      .A_CLK(clk), .A_MEN(men_q), .A_WEN(wen2), .A_REN(~wen2), .A_ADDR(ia2), .A_DIN(wlatch),
      .A_DLY(1'b1), .A_DOUT(imem_dout[95:64]), .A_BM(32'hFFFFFFFF),
      .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0),
      .A_BIST_ADDR(8'd0), .A_BIST_DIN(32'd0), .A_BIST_BM(32'd0));

  // ---- DMEM TDM (slot = cycle mod 3); the requests come from the filler TX FIFOs ----
  reg [1:0] slot;
  always @(posedge clk) begin
    if (!men_q) slot <= 2'd0;
    else slot <= (slot == 2'd2) ? 2'd0 : slot + 2'd1;
  end
  wire [95:0] txf_flat;
  wire [2:0] txfe_flat;
  wire [31:0] d_req = (slot == 2'd0) ? txf_flat[31:0] : (slot == 2'd1) ? txf_flat[63:32] : txf_flat[95:64];
  wire d_empty = (slot == 2'd0) ? txfe_flat[0] : (slot == 2'd1) ? txfe_flat[1] : txfe_flat[2];
  wire dm_we = d_req[31] & ~d_empty;
  wire [8:0] dm_addr = d_req[8:0] & {9{~d_empty}};
  wire [31:0] dm_dout;

  RM_IHPSG13_1P_512x32_c2_bm_bist dmem (
      .A_CLK(clk), .A_MEN(men_q), .A_WEN(dm_we), .A_REN(~dm_we), .A_ADDR(dm_addr), .A_DIN(d_req),
      .A_DLY(1'b1), .A_DOUT(dm_dout), .A_BM(32'hFFFFFFFF),
      .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0),
      .A_BIST_ADDR(9'd0), .A_BIST_DIN(32'd0), .A_BIST_BM(32'd0));
  reg [1:0] slot_q;
  reg rd_q;
  always @(posedge clk) begin
    slot_q <= slot;
    rd_q   <= ~dm_we & ~d_empty;
  end

  // ---- engines ----
  wire [15:0] pool = {data_q, ui_q};          // engine inputs: all 16 input pins
  wire [47:0] pout_flat, poe_flat;
  wire [11:0] hash_flat;
  wire [95:0] cfgr_flat;

  genvar i;
  generate
    for (i = 0; i < NE; i = i + 1) begin : g_e
      wire [15:0] pins_out, pins_oe, chip_out, chip_oe;
      wire [7:0]  irq_set, irq_clr;
      wire [7:0]  imem_addr;
      wire [31:0] cfg_rdata, host_rx_dout, dm_wdata_e, dm_rdata_e;
      wire        cfg_err, host_rx_empty, host_tx_full, running, exec_pending, ovf_flag;
      wire        dm_req_e, dm_we_e, dm_gnt_e, dm_rvalid_e;
      wire [8:0]  dm_addr_e;

      wire cfgw   = cmd_wr & (cmd == 2'd0) & (cmd_eng == i);
      wire pushw  = cmd_wr & (cmd == 2'd1) & (cmd_eng == i);
      wire [3:0] hc = hc_q[4*i +: 4];       // run, halt, step, restart

      assign dm_gnt_e    = (slot == i);
      assign dm_rvalid_e = rd_q & (slot_q == i);
      assign dm_rdata_e  = dm_dout;

      engine #(.FIFO_DEPTH(2)) u_engine (
          .clk(clk), .clear(clear), .pins_in(pool), .pins_out(pins_out), .pins_oe(pins_oe),
          .chip_out(chip_out), .chip_oe(chip_oe), .irq_in(irq_q), .irq_set(irq_set), .irq_clr(irq_clr),
          .imem_addr(imem_addr), .imem_q(imem_dout[32*i +: 32]),
          .cfg_we(cfgw), .cfg_addr({4'd0, cmd_sel}), .cfg_wdata(wlatch), .cfg_rdata(cfg_rdata),
          .cfg_err(cfg_err),
          .host_run(hc[0]), .host_halt(hc[1]), .host_step(hc[2]), .host_restart(hc[3]),
          .host_exec_valid(exec_q & (exec_e_q == i)), .host_exec_word(wlatch),
          .host_tx_push(pushw), .host_tx_din(wlatch), .host_rx_pop(hc_q[12 + i]),
          .host_rx_dout(host_rx_dout), .host_rx_empty(host_rx_empty), .host_tx_full(host_tx_full),
          .running(running), .exec_pending(exec_pending), .ovf_flag(ovf_flag),
          .dm_req(dm_req_e), .dm_we(dm_we_e), .dm_addr(dm_addr_e), .dm_wdata(dm_wdata_e),
          .dm_gnt(dm_gnt_e), .dm_rdata(dm_rdata_e), .dm_rvalid(dm_rvalid_e));

      // ---- skeleton filler: the logic R4 / Phase 3 adds (CRC banks, FIFOs, line coders) ----
      wire [31:0] ca, cb, ra, rb, cfa, cfb;
      wire oka, okb;
      wire [5:0] caw, cbw; wire [31:0] cap, cbp, cai, cbi, cax, cbx, car, cbr; wire [1:0] cfr_a, cfr_b;
      wire crc_sel = cmd_sel[3];
      wire fcw = cfgw & cmd_sel[3];
      fill_crc_bank f_ca (.clk(clk), .rst(clear), .cfg_we(fcw & ~cmd_sel[2]), .cfg_sel(cmd_sel[2:0]),
          .cfg_data(wlatch), .step(pool[2] & running), .bit_in(pool[3]), .load_init(pool[4]),
          .crc(ca), .ok(oka), .result(ra), .width_o(caw), .poly_o(cap), .init_o(cai),
          .xorout_o(cax), .residue_o(car), .ref_o(cfr_a));
      fill_crc_bank f_cb (.clk(clk), .rst(clear), .cfg_we(fcw & cmd_sel[2]), .cfg_sel(cmd_sel[2:0]),
          .cfg_data(wlatch), .step(pool[5] & running), .bit_in(pool[6]), .load_init(pool[7]),
          .crc(cb), .ok(okb), .result(rb), .width_o(cbw), .poly_o(cbp), .init_o(cbi),
          .xorout_o(cbx), .residue_o(cbr), .ref_o(cfr_b));

      wire [31:0] tf_d, rf_d; wire tf_e, tf_f, rf_e, rf_f; wire [2:0] tf_c, rf_c;
      wire [31:0] l_buf_t, l_buf_r, m_buf_t, m_buf_r;
      wire [5:0] l_cnt_t, l_cnt_r, m_cnt_t, m_cnt_r; wire l_lvl, l_half, l_p, l_n, l_busy, m_lvl, m_half, m_p, m_n, m_busy;
      wire [3:0] l_st_t, l_st_r, m_st_t, m_st_r; wire l_prev, l_err, l_bl, m_prev, m_err, m_bl;
      fill_fifo32 f_tx (.clk(clk), .rst(clear), .push(pushw), .din(wlatch), .pop(is_run & pool[8]),
          .dout(tf_d), .empty(tf_e), .full(tf_f), .count(tf_c));
      fill_fifo32 f_rx (.clk(clk), .rst(clear), .push(l_busy & pool[9]), .din(l_buf_r), .pop(hc_q[12 + i]),
          .dout(rf_d), .empty(rf_e), .full(rf_f), .count(rf_c));
      fill_line_tx f_lt (.clk(clk), .rst(clear), .tick(pool[10]), .mode(wlatch[3:0]), .inv(wlatch[4]),
          .idle(wlatch[5]), .stuff_len(wlatch[9:6]), .diff(wlatch[10]), .load(pushw), .load_data(wlatch),
          .load_cnt(wlatch[21:16]), .force_en(wlatch[11]), .force_p(wlatch[12]), .force_n(wlatch[13]),
          .buf_o(l_buf_t), .cnt(l_cnt_t), .lvl(l_lvl), .stuff_cnt(l_st_t), .half(l_half), .p(l_p), .n(l_n),
          .busy(l_busy));
      fill_line_rx f_lr (.clk(clk), .rst(clear), .tick(pool[11]), .mode(wlatch[3:0]), .inv(wlatch[4]),
          .idle(wlatch[5]), .stuff_len(wlatch[9:6]), .diff(wlatch[10]), .p_in(pool[12] ^ l_p), .n_in(pool[13] ^ l_n),
          .buf_o(l_buf_r), .cnt(l_cnt_r), .prev(l_prev), .stuff_cnt(l_st_r), .stuff_err(l_err), .both_low(l_bl));
      fill_line_tx f_lt2 (.clk(clk), .rst(clear), .tick(pool[14]), .mode(wlatch[19:16]), .inv(wlatch[20]),
          .idle(wlatch[21]), .stuff_len(wlatch[25:22]), .diff(wlatch[26]), .load(pushw & pool[0]),
          .load_data(wlatch ^ {16'd0, pool}), .load_cnt(wlatch[5:0]), .force_en(wlatch[27]), .force_p(wlatch[28]),
          .force_n(wlatch[29]), .buf_o(m_buf_t), .cnt(m_cnt_t), .lvl(m_lvl), .stuff_cnt(m_st_t), .half(m_half),
          .p(m_p), .n(m_n), .busy(m_busy));
      fill_line_rx f_lr2 (.clk(clk), .rst(clear), .tick(pool[15]), .mode(wlatch[19:16]), .inv(wlatch[20]),
          .idle(wlatch[21]), .stuff_len(wlatch[25:22]), .diff(wlatch[26]), .p_in(pool[1] ^ m_p), .n_in(pool[7] ^ m_n),
          .buf_o(m_buf_r), .cnt(m_cnt_r), .prev(m_prev), .stuff_cnt(m_st_r), .stuff_err(m_err), .both_low(m_bl));

      assign txf_flat[32*i +: 32] = tf_d;
      assign txfe_flat[i] = tf_e;

      // Local observability: a 4-bit hash register of everything the engine and the filler produce
      // (engine-local XOR trees, no cross-engine nets).
      reg [3:0] hash;
      always @(posedge clk) begin
        if (clear) hash <= 4'd0;
        else hash <= {hash[2:0], hash[3]} ^ {
            ^{irq_set, irq_clr, cfg_err, host_rx_empty, host_tx_full, running, exec_pending, ovf_flag,
              chip_out, chip_oe},
            ^{cfg_rdata, host_rx_dout, dm_req_e, dm_we_e, dm_addr_e},
            ^{dm_wdata_e, ca, cb, ra, rb, oka, okb, caw, cbw, cfr_a, cfr_b},
            ^{l_buf_t, l_buf_r, m_buf_t, m_buf_r, l_cnt_t, l_cnt_r, m_cnt_t, m_cnt_r, l_lvl, l_half, l_n, m_lvl,
              m_half, m_n, l_st_t, l_st_r, m_st_t, m_st_r, l_prev, l_err, l_bl, m_prev, m_err, m_bl, m_busy,
              rf_d, rf_e, rf_f, rf_c, tf_f, tf_c, cap, cbp, cai, cbi, cax, cbx, car, cbr}};
      end
      assign hash_flat[4*i +: 4] = hash;
      assign ia_flat[8*i +: 8] = imem_addr;
      assign pout_flat[16*i +: 16] = pins_out;
      assign poe_flat[16*i +: 16] = pins_oe;
      assign cfgr_flat[32*i +: 32] = cfg_rdata;
    end
  endgenerate

  // ---- pin crossbar stub: pin j is owned by the engine selected by the low bits of cfg data ----
  reg [15:0] xo_p, xo_oe;
  integer j;
  always @* begin
    for (j = 0; j < 16; j = j + 1) begin
      case (wlatch[2*j +: 2])
        2'd0: begin xo_p[j] = pout_flat[j];      xo_oe[j] = poe_flat[j]; end
        2'd1: begin xo_p[j] = pout_flat[16 + j]; xo_oe[j] = poe_flat[16 + j]; end
        default: begin xo_p[j] = pout_flat[32 + j]; xo_oe[j] = poe_flat[32 + j]; end
      endcase
    end
  end

  // ---- outputs ----
  reg [7:0] pc_sel;
  always @* begin
    case (tsel_q)
      2'd0: pc_sel = ia_flat[7:0];
      2'd1: pc_sel = ia_flat[15:8];
      2'd2: pc_sel = ia_flat[23:16];
      default: pc_sel = dm_dout[7:0];
    endcase
  end
  reg [7:0] uo_q, uio_q;
  assign uo_out = uo_q;
  wire [7:0] dm_fold = dm_dout[7:0] ^ dm_dout[15:8] ^ dm_dout[23:16] ^ dm_dout[31:24];
  wire [7:0] cfg_fold = cfgr_flat[7:0] ^ cfgr_flat[39:32] ^ cfgr_flat[71:64] ^ cfgr_flat[15:8] ^ cfgr_flat[47:40]
                        ^ cfgr_flat[79:72] ^ cfgr_flat[23:16] ^ cfgr_flat[55:48] ^ cfgr_flat[87:80]
                        ^ cfgr_flat[31:24] ^ cfgr_flat[63:56] ^ cfgr_flat[95:88];
  wire [7:0] uio_d = dm_fold ^ xo_p[7:0] ^ xo_p[15:8] ^ xo_oe[7:0] ^ xo_oe[15:8] ^ cfg_fold
                     ^ {4'd0, hash_flat[3:0] ^ hash_flat[7:4] ^ hash_flat[11:8]};
  always @(posedge clk) begin
    uo_q  <= pc_sel;
    uio_q <= uio_d;
  end
  assign uio_out = uio_q;
  assign uio_oe = {8{is_run & ui_q[0]}};
endmodule
