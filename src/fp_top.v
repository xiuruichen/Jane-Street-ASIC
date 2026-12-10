/*
 * FP spike (throwaway, branch fp-spike): 3 engine skeletons, 3x 256x32 IMEM, 1x 512x32 DMEM (TDM).
 * Timing / area / power-connectivity proxy only; NOT the ISA implementation.
 *
 * Host interface (ui_in registered):
 *   ui_in[7:6] mode: 00 run, 01 set addr (uio_in), 10 shift byte into wlatch, 11 write + addr++
 *   ui_in[5:4] in write mode: target 0..2 = IMEM i, 3 = command (cmd = addr[7:6])
 *       cmd 0: engine cfg write  (engine = addr[5:4], cfg_sel = addr[3:0], data = wlatch)
 *       cmd 1: engine TX FIFO push (engine = addr[5:4], data = wlatch)
 *       cmd 2: crossbar owner write (owner[31:0] = wlatch)
 *   ui_in[5:4] in run mode: uo_out select, 0..2 = engine pc, 3 = DMEM dout[7:0]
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
  localparam BW = 1024;
  localparam NE = 2;  // run 3: engine 2 removed (ladder step 3, N=2); imem2 macro kept for the 4-macro floorplan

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
  wire eng_rst = ~men_q;  // not held in reset while halted: host FIFO pushes/cfg writes happen then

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

  // ---- crossbar owner regs ----
  reg [31:0] owner;
  always @(posedge clk) begin
    if (!men_q) owner <= 32'd0;
    else if (cmd_wr & (cmd == 2'd2)) owner <= wlatch;
  end

  // ---- IMEM macros (explicit instances: instance names are MACROS paths) ----
  wire [95:0] imem_dout;
  wire [23:0] pc_flat;
  wire [23:0] pcn_flat;
  wire [7:0] ia0 = halted ? ld_addr : pcn_flat[7:0];
  wire [7:0] ia1 = halted ? ld_addr : pcn_flat[15:8];
  wire [7:0] ia2 = halted ? ld_addr : 8'd0;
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

  // instruction valid one cycle after run starts (SRAM read latency)
  reg valid;
  always @(posedge clk) valid <= is_run;

  // ---- DMEM TDM (slot = cycle mod 3) ----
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
  // read data returns one cycle later to the requesting engine
  reg [1:0] slot_q;
  reg rd_q;
  always @(posedge clk) begin
    slot_q <= slot;
    rd_q   <= ~dm_we & ~d_empty;
  end

  // ---- pin crossbar stub ----
  wire [15:0] pool = {data_q, ui_q};          // engine inputs: all 16 input pins
  wire [47:0] pout_flat, poe_flat;
  reg [15:0] xo_p, xo_oe;
  integer j;
  always @* begin
    for (j = 0; j < 16; j = j + 1) begin
      case (owner[2*j +: 2])
        2'd0: begin xo_p[j] = pout_flat[j];      xo_oe[j] = poe_flat[j]; end
        2'd1: begin xo_p[j] = pout_flat[16 + j]; xo_oe[j] = poe_flat[16 + j]; end
        2'd2: begin xo_p[j] = pout_flat[32 + j]; xo_oe[j] = poe_flat[32 + j]; end
        default: begin xo_p[j] = 1'b0; xo_oe[j] = 1'b0; end
      endcase
    end
  end

  // ---- engines ----
  wire [23:0] obs_flat;
  genvar i;
  generate
    for (i = 0; i < NE; i = i + 1) begin : g_eng
      wire [31:0] instr = imem_dout[32*i +: 32] & {32{valid}};
      wire host_push = cmd_wr & (cmd == 2'd1) & (cmd_eng == i);
      wire ret_push = rd_q & (slot_q == i);
      wire cfg_we = cmd_wr & (cmd == 2'd0) & (cmd_eng == i);

      wire [7:0] pc_o, pc_next_o;
      wire [15:0] pins_out, pins_oe;
      wire [31:0] x_o, y_o, isr_o, osr_o;
      wire [5:0] isr_cnt_o, osr_cnt_o;
      wire [4:0] dly_o;
      wire [15:0] tmr_o, matchv_o, matchm_o;
      wire [31:0] alu_o;
      wire [23:0] div_acc_o;
      wire tick_o;
      wire [31:0] crc_a_o, crc_res_o;
      wire crc_ok_o;
      wire [5:0] crca_width_o;
      wire [31:0] crca_poly_o, crca_init_o, crca_xorout_o, crca_residue_o;
      wire [1:0] crca_ref_o;
      wire [31:0] crc_b_o;
      wire [5:0] crcb_width_o;
      wire [31:0] crcb_poly_o, crcb_init_o, crcb_xorout_o, crcb_residue_o;
      wire [1:0] crcb_ref_o;
      wire [31:0] ltx_buf_o, lrx_buf_o;
      wire [5:0] ltx_cnt_o, lrx_cnt_o;
      wire ltx_lvl_o, lrx_err_o;
      wire [3:0] ltx_stuff_o, lrx_stuff_o;
      wire [31:0] txf_dout, rxf_dout, cfg_tx_o, cfg_rx_o;
      wire [2:0] txf_count, rxf_count;
      wire txf_empty, txf_full, rxf_empty, rxf_full;
      wire [15:0] side_o;

      engine_skeleton eng (
          .clk(clk), .rst(eng_rst), .instr(instr),
          .pins_in(pool), .jmp_pin(ui_q[1 + i]), .irq_in({5'd0, ui_q[3:1]}),
          .cfg_we(cfg_we), .cfg_sel(cmd_sel), .cfg_data(wlatch),
          .tx_push(host_push | ret_push), .tx_din(host_push ? wlatch : dm_dout),
          .rx_pop(data_q[i]), .ltx_pop_host(data_q[3 + i]),
          .pc_o(pc_o), .pc_next_o(pc_next_o), .pins_out(pins_out), .pins_oe(pins_oe),
          .x_o(x_o), .y_o(y_o), .isr_o(isr_o), .osr_o(osr_o),
          .isr_cnt_o(isr_cnt_o), .osr_cnt_o(osr_cnt_o), .dly_o(dly_o), .tmr_o(tmr_o),
          .matchv_o(matchv_o), .matchm_o(matchm_o), .alu_o(alu_o), .div_acc_o(div_acc_o), .tick_o(tick_o),
          .crc_a_o(crc_a_o), .crc_res_o(crc_res_o), .crc_ok_o(crc_ok_o),
          .crca_width_o(crca_width_o), .crca_poly_o(crca_poly_o), .crca_init_o(crca_init_o),
          .crca_xorout_o(crca_xorout_o), .crca_residue_o(crca_residue_o), .crca_ref_o(crca_ref_o),
          .crc_b_o(crc_b_o),
          .crcb_width_o(crcb_width_o), .crcb_poly_o(crcb_poly_o), .crcb_init_o(crcb_init_o),
          .crcb_xorout_o(crcb_xorout_o), .crcb_residue_o(crcb_residue_o), .crcb_ref_o(crcb_ref_o),
          .ltx_buf_o(ltx_buf_o), .ltx_cnt_o(ltx_cnt_o), .ltx_lvl_o(ltx_lvl_o), .ltx_stuff_o(ltx_stuff_o),
          .lrx_buf_o(lrx_buf_o), .lrx_cnt_o(lrx_cnt_o), .lrx_stuff_o(lrx_stuff_o), .lrx_err_o(lrx_err_o),
          .txf_dout(txf_dout), .txf_count(txf_count), .txf_empty(txf_empty), .txf_full(txf_full),
          .rxf_dout(rxf_dout), .rxf_count(rxf_count), .rxf_empty(rxf_empty), .rxf_full(rxf_full),
          .cfg_tx_o(cfg_tx_o), .cfg_rx_o(cfg_rx_o), .side_o(side_o));

      assign pc_flat[8*i +: 8] = pc_o;
      assign pcn_flat[8*i +: 8] = pc_next_o;
      assign pout_flat[16*i +: 16] = pins_out;
      assign poe_flat[16*i +: 16] = pins_oe;
      assign txf_flat[32*i +: 32] = txf_dout;
      assign txfe_flat[i] = txf_empty;

      // Observability: OR-fold every engine output (keeps all state alive; cheap vs an XOR tree).
      // BW must be >= the concatenated width (checked by the flop count after synthesis).
      wire [BW-1:0] bus = {
          pc_o, pc_next_o, pins_out, pins_oe, x_o, y_o, isr_o, osr_o, isr_cnt_o, osr_cnt_o, dly_o,
          tmr_o, matchv_o, matchm_o, alu_o, div_acc_o, tick_o, crc_a_o, crc_res_o, crc_ok_o,
          crca_width_o, crca_poly_o, crca_init_o, crca_xorout_o, crca_residue_o, crca_ref_o,
          crc_b_o, crcb_width_o, crcb_poly_o, crcb_init_o, crcb_xorout_o, crcb_residue_o, crcb_ref_o,
          ltx_buf_o, ltx_cnt_o, ltx_lvl_o, ltx_stuff_o, lrx_buf_o, lrx_cnt_o, lrx_stuff_o, lrx_err_o,
          txf_dout, txf_count, txf_empty, txf_full, rxf_dout, rxf_count, rxf_empty, rxf_full,
          cfg_tx_o, cfg_rx_o, side_o};
      reg [7:0] fold;
      integer k;
      always @* begin
        fold = 8'd0;
        for (k = 0; k < BW; k = k + 8) fold = fold | bus[k +: 8];
      end
      assign obs_flat[8*i +: 8] = fold;
    end
  endgenerate
  // engine 2 absent: tie its flat slices
  assign pc_flat[23:16] = 8'd0;
  assign pcn_flat[23:16] = 8'd0;
  assign pout_flat[47:32] = 16'd0;
  assign poe_flat[47:32] = 16'd0;
  assign txf_flat[95:64] = 32'd0;
  assign txfe_flat[2] = 1'b1;
  assign obs_flat[23:16] = 8'd0;
  wire [7:0] i2_fold = imem_dout[71:64] ^ imem_dout[79:72] ^ imem_dout[87:80] ^ imem_dout[95:88];

  // ---- outputs ----
  reg [7:0] pc_sel;
  always @* begin
    case (tsel_q)
      2'd0: pc_sel = pc_flat[7:0];
      2'd1: pc_sel = pc_flat[15:8];
      2'd2: pc_sel = pc_flat[23:16];
      default: pc_sel = dm_dout[7:0];
    endcase
  end
  // outputs registered: the OR-fold observability tree must not be a port-timing path
  reg [7:0] uo_q, uio_q;
  assign uo_out = uo_q;
  wire [7:0] dm_fold = dm_dout[7:0] ^ dm_dout[15:8] ^ dm_dout[23:16] ^ dm_dout[31:24];
  wire [7:0] uio_d = (obs_flat[7:0] | obs_flat[15:8] | obs_flat[23:16]) ^ dm_fold ^ xo_p[7:0] ^ xo_p[15:8]
                     ^ xo_oe[7:0] ^ xo_oe[15:8] ^ i2_fold;
  always @(posedge clk) begin
    uo_q  <= pc_sel;
    uio_q <= uio_d;
  end
  assign uio_out = uio_q;
  assign uio_oe = {8{is_run & ui_q[0]}};
endmodule
