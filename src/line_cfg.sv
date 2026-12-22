// Runtime configuration of the LINE port of one engine: CODER_TX, CODER_RX, LINE_FORCE and RESYNC as a program
// sets them with CFG instructions, the effective (post-write) values of this clk for line_tx / line_rx, and the
// one-clk event pulses they expect (docs/isa.md "CFG", "LINE port"). Mirrors sw/lyrebird/engine_line.py
// LinePort.set_tx / set_rx / set_force and Engine.reconfigure.
//
// A host config write that changes CODER_TX, CODER_RX or RESYNC rebuilds the whole LINE port (`rebuild`): both
// enables and the force go low and the runtime configs take the host's (post-write) values `reb_*`. `rebuild`
// wins over a CFG instruction of the same clk (the model applies host ops after the tick).
// The `*_nr` outputs are the effective values WITHOUT the rebuild override: the chip merge shows the pins as they
// were before the host op of the clk (see engine.sv, `chip_out`).
module line_cfg (
    input  logic        clk,
    input  logic        clear,
    input  logic        rebuild,
    input  logic [10:0] reb_tx,        // host-written coder configs and RESYNC, post-write
    input  logic [10:0] reb_rx,
    input  logic [4:0]  reb_rs,
    input  logic        tx_we,         // CFG CODER_TX executes this clk
    input  logic [11:0] tx_imm,
    input  logic        rx_we,
    input  logic [11:0] rx_imm,
    input  logic        force_we,
    input  logic [3:0]  force_imm,
    input  logic        rs_we,
    input  logic [4:0]  rs_imm,
    // effective values of this clk (rebuild applied)
    output logic [10:0] tx_cfg,
    output logic [10:0] rx_cfg,
    output logic        tx_en,
    output logic        rx_en,
    output logic        f_en,
    output logic        f_p,
    output logic        f_n,
    output logic        f_rel,
    output logic [4:0]  rs_cfg,
    // effective values without the rebuild override
    output logic [10:0] tx_cfg_nr,
    output logic        tx_en_nr,
    // event pulses
    output logic        ev_rst,
    output logic        ev_dis,
    output logic        ev_en_rise,
    output logic        ev_f_rise,
    output logic        ev_f_fall,
    output logic        rx_ev_we,
    output logic        rx_ev_rst,
    // registered values (snapshot, RESYNC gate, pins)
    output logic [10:0] tx_q,
    output logic [10:0] rx_q,
    output logic [4:0]  rs_q,
    output logic        ten_q,
    output logic        ren_q,
    output logic [3:0]  force_q
);
  logic [10:0] tcfg_q, rcfg_q;
  logic [4:0]  rs_r;
  logic        ten_r, ren_r, fen_r, fp_r, fn_r, frel_r;
  logic        fen_n, fp_n, fn_n, frel_n, ten_n, ren_n;
  logic [10:0] tcfg_n, rcfg_n;
  logic [4:0]  rs_n;

  assign ev_rst     = tx_we && ((tx_imm[3:0] != tcfg_q[3:0]) || (tx_imm[11] && !ten_r));
  assign ev_dis     = tx_we && !tx_imm[11];
  assign ev_en_rise = tx_we && tx_imm[11] && !ten_r;
  assign ev_f_rise  = force_we && force_imm[0] && !fen_r;
  assign ev_f_fall  = force_we && !force_imm[0] && fen_r;
  assign rx_ev_we   = rx_we;
  assign rx_ev_rst  = rx_we && ((rx_imm[3:0] != rcfg_q[3:0]) || (rx_imm[11] && !ren_r));

  assign tcfg_n = tx_we ? tx_imm[10:0] : tcfg_q;
  assign rcfg_n = rx_we ? rx_imm[10:0] : rcfg_q;
  assign ten_n  = tx_we ? tx_imm[11] : ten_r;
  assign ren_n  = rx_we ? rx_imm[11] : ren_r;
  assign fen_n  = force_we ? force_imm[0] : fen_r;
  assign fp_n   = force_we ? force_imm[1] : fp_r;
  assign fn_n   = force_we ? force_imm[2] : fn_r;
  assign frel_n = force_we ? force_imm[3] : frel_r;
  assign rs_n   = rs_we ? rs_imm : rs_r;

  assign tx_cfg_nr = tcfg_n;
  assign tx_en_nr  = ten_n;
  assign tx_cfg = rebuild ? reb_tx : tcfg_n;
  assign rx_cfg = rebuild ? reb_rx : rcfg_n;
  assign tx_en  = rebuild ? 1'b0 : ten_n;
  assign rx_en  = rebuild ? 1'b0 : ren_n;
  assign f_en   = rebuild ? 1'b0 : fen_n;
  assign f_p    = rebuild ? 1'b0 : fp_n;
  assign f_n    = rebuild ? 1'b0 : fn_n;
  assign f_rel  = rebuild ? 1'b0 : frel_n;
  assign rs_cfg = rebuild ? reb_rs : rs_n;

  always_ff @(posedge clk) begin
    if (clear) begin
      tcfg_q <= '0; rcfg_q <= '0; rs_r <= '0;
      ten_r <= 1'b0; ren_r <= 1'b0; fen_r <= 1'b0; fp_r <= 1'b0; fn_r <= 1'b0; frel_r <= 1'b0;
    end else begin
      tcfg_q <= tx_cfg; rcfg_q <= rx_cfg; rs_r <= rs_cfg;
      ten_r <= tx_en; ren_r <= rx_en;
      fen_r <= f_en; fp_r <= f_p; fn_r <= f_n; frel_r <= f_rel;
    end
  end

  assign tx_q    = tcfg_q;
  assign rx_q    = rcfg_q;
  assign rs_q    = rs_r;
  assign ten_q   = ten_r;
  assign ren_q   = ren_r;
  assign force_q = {frel_r, fn_r, fp_r, fen_r};
endmodule
