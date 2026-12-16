// TEST-SIDE stand-in for the regmap's CRC and coder configuration storage (single owner of the config in the real
// chip). Not synthesized for the chip: it only feeds the standalone wrapper with effective values and the one-clk
// event pulses the modules expect, computed at write time (old vs new), exactly as the model's reconfigure/set_*.
module crc_cfg_store (
    input  logic        clk,
    input  logic        clear,
    input  logic        we,
    input  logic        wbank,
    input  logic [2:0]  sel,
    input  logic [31:0] wdata,
    output logic [5:0]  width_a, width_b,
    output logic        refout_a, refout_b,
    output logic [31:0] poly_a, poly_b, init_a, init_b, xorout_a, xorout_b, residue_a, residue_b,
    output logic        changed,        // masked config of the written bank changes (reload init)
    output logic [5:0]  width_eff,      // written bank, post-write
    output logic [31:0] init_eff,
    output logic [31:0] rdata           // read-back of (wbank, sel)
);
  logic [5:0]  w_q[2];
  logic        ri_q[2], ro_q[2];
  logic [31:0] poly_q[2], init_q[2], xo_q[2], res_q[2];
  always_comb begin
    case (sel)
      3'd0:    rdata = {22'd0, ro_q[wbank], ri_q[wbank], 2'd0, w_q[wbank]};
      3'd1:    rdata = poly_q[wbank];
      3'd2:    rdata = init_q[wbank];
      3'd3:    rdata = xo_q[wbank];
      3'd4:    rdata = res_q[wbank];
      default: rdata = '0;
    endcase
  end
  wire we_ctl = we && sel == 3'd0;
  assign width_eff = we_ctl ? wdata[5:0] : w_q[wbank];
  assign init_eff  = (we && sel == 3'd2) ? wdata : init_q[wbank];
  logic [31:0] m_cur;
  for (genvar i = 0; i < 32; i++) begin : g_m
    assign m_cur[i] = w_q[wbank][5] | (6'(i) < w_q[wbank]);
  end
  assign changed = we && ((sel == 3'd0) ? ((wdata[5:0] != w_q[wbank]) || (wdata[8] != ri_q[wbank]) ||
                                           (wdata[9] != ro_q[wbank]))
                                        : (sel >= 3'd1 && sel <= 3'd4 && (((wdata ^ rdata) & m_cur) != 32'd0)));
  always_ff @(posedge clk) begin
    if (clear) begin
      for (int b = 0; b < 2; b++) begin
        w_q[b] <= (b == 1) ? 6'd16 : 6'd32; ri_q[b] <= 1'b0; ro_q[b] <= 1'b0;
        poly_q[b] <= '0; init_q[b] <= '0; xo_q[b] <= '0; res_q[b] <= '0;
      end
    end else if (we) begin
      case (sel)
        3'd0: begin w_q[wbank] <= wdata[5:0]; ri_q[wbank] <= wdata[8]; ro_q[wbank] <= wdata[9]; end
        3'd1: poly_q[wbank] <= wbank ? {16'd0, wdata[15:0]} : wdata;
        3'd2: init_q[wbank] <= wbank ? {16'd0, wdata[15:0]} : wdata;
        3'd3: xo_q[wbank]   <= wbank ? {16'd0, wdata[15:0]} : wdata;
        3'd4: res_q[wbank]  <= wbank ? {16'd0, wdata[15:0]} : wdata;
        default: ;
      endcase
    end
  end
  assign width_a = w_q[0];  assign width_b = w_q[1];
  assign refout_a = ro_q[0]; assign refout_b = ro_q[1];
  assign poly_a = poly_q[0]; assign poly_b = poly_q[1];
  assign init_a = init_q[0]; assign init_b = init_q[1];
  assign xorout_a = xo_q[0]; assign xorout_b = xo_q[1];
  assign residue_a = res_q[0]; assign residue_b = res_q[1];
endmodule

module line_cfg_store (
    input  logic        clk,
    input  logic        clear,
    input  logic        rebuild,
    input  logic [10:0] tx_rebuild_cfg,
    input  logic [10:0] rx_rebuild_cfg,
    input  logic        tx_cfg_we,
    input  logic [11:0] tx_cfg_imm,
    input  logic        force_we,
    input  logic [3:0]  force_imm,
    input  logic        rx_cfg_we,
    input  logic [11:0] rx_cfg_imm,
    // effective (post-write) values
    output logic [10:0] tx_cfg, rx_cfg,
    output logic        tx_en, rx_en, f_en, f_p, f_n, f_rel,
    output logic        ev_rst, ev_dis, ev_en_rise, ev_f_rise, ev_f_fall, rx_ev_we, rx_ev_rst,
    // stored (registered) values
    output logic [10:0] tx_imm, rx_imm,
    output logic        tx_en_q, rx_en_q,
    output logic [3:0]  force_imm_q
);
  logic [10:0] tcfg_q, rcfg_q;
  logic        ten_q, ren_q, fen_q, fp_q, fn_q, frel_q;
  assign ev_rst     = tx_cfg_we && ((tx_cfg_imm[3:0] != tcfg_q[3:0]) || (tx_cfg_imm[11] && !ten_q));
  assign ev_dis     = tx_cfg_we && !tx_cfg_imm[11];
  assign ev_en_rise = tx_cfg_we && tx_cfg_imm[11] && !ten_q;
  assign ev_f_rise  = force_we && force_imm[0] && !fen_q;
  assign ev_f_fall  = force_we && !force_imm[0] && fen_q;
  assign rx_ev_we   = rx_cfg_we;
  assign rx_ev_rst  = rx_cfg_we && ((rx_cfg_imm[3:0] != rcfg_q[3:0]) || (rx_cfg_imm[11] && !ren_q));
  assign tx_cfg = rebuild ? tx_rebuild_cfg : (tx_cfg_we ? tx_cfg_imm[10:0] : tcfg_q);
  assign rx_cfg = rebuild ? rx_rebuild_cfg : (rx_cfg_we ? rx_cfg_imm[10:0] : rcfg_q);
  assign tx_en  = rebuild ? 1'b0 : (tx_cfg_we ? tx_cfg_imm[11] : ten_q);
  assign rx_en  = rebuild ? 1'b0 : (rx_cfg_we ? rx_cfg_imm[11] : ren_q);
  assign f_en   = rebuild ? 1'b0 : (force_we ? force_imm[0] : fen_q);
  assign f_p    = rebuild ? 1'b0 : (force_we ? force_imm[1] : fp_q);
  assign f_n    = rebuild ? 1'b0 : (force_we ? force_imm[2] : fn_q);
  assign f_rel  = rebuild ? 1'b0 : (force_we ? force_imm[3] : frel_q);
  always_ff @(posedge clk) begin
    if (clear || rebuild) begin
      tcfg_q <= clear ? 11'd0 : tx_rebuild_cfg;
      rcfg_q <= clear ? 11'd0 : rx_rebuild_cfg;
      ten_q <= 1'b0; ren_q <= 1'b0; fen_q <= 1'b0; fp_q <= 1'b0; fn_q <= 1'b0; frel_q <= 1'b0;
    end else begin
      tcfg_q <= tx_cfg; rcfg_q <= rx_cfg; ten_q <= tx_en; ren_q <= rx_en;
      fen_q <= f_en; fp_q <= f_p; fn_q <= f_n; frel_q <= f_rel;
    end
  end
  assign tx_imm = tcfg_q; assign rx_imm = rcfg_q; assign tx_en_q = ten_q; assign rx_en_q = ren_q;
  assign force_imm_q = {frel_q, fn_q, fp_q, fen_q};
endmodule
