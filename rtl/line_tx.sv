// Line coder TX: 32-bit TX line buffer, NRZ/NRZI/Manchester (+inv) encoder with bit stuffing, differential pair,
// queued line force. Mirrors sw/polyglot/coder.py TxCoder and the TX half of sw/polyglot/engine_line.py LinePort
// (docs/isa.md "LINE port" and "Per-clk order").
//
// Configuration is owned by the regmap (no copies here): `cfg`/`en`/`f_*` are the EFFECTIVE values of this clk
// (post-write), and the regmap supplies one-clk event pulses computed at write time from old vs new values:
// ev_rst (CFG CODER_TX with mode change or en 0->1), ev_dis (CFG with en=0), ev_en_rise (CFG with en 0->1),
// ev_f_rise / ev_f_fall (LINE_FORCE en 0->1 / 1->0). `rebuild` (host reconfigure) resets all state; the regmap
// supplies the rebuilt config as the effective `cfg` in that clk.
// One clk, in model order: host `rebuild` (wins over everything) | CFG write events + `push_en` (OUT LINE / CRC EMIT, the engine guarantees ltx_cnt + push_n <= 32)
// -> then, if `tick` and line_tx_en, one TX slot that sees the post-write config/buffer (the instruction runs
// before the slot). Outputs are registered, i.e. the PRE-slot state of the next clk, which is what JMP conds
// (LTX_EMPTY ...) and the engine snapshot read.
//
// push_data is in wire order: bit k is the k-th bit sent (bit 0 first); bits at and above push_n are ignored.
// ltx_buf[i] is valid for i < ltx_cnt only (higher bits are don't-care).
// `st_ones` is a 5-bit counter saturating at 16 (the model's counter is unbounded; behaviour is identical
// because stuff_len <= 15).
module line_tx (
    input  logic        clk,
    input  logic        clear,
    input  logic        tick,         // divider tick: the TX slot runs
    input  logic        rebuild,
    input  logic [10:0] cfg,          // effective CODER_TX [3:0] mode [4] inv [5] idle [9:6] stuff_len [10] diff
    input  logic        en,           // effective line_tx_en
    input  logic        f_en,         // effective LINE_FORCE en/p/n/release_oe
    input  logic        f_p,
    input  logic        f_n,
    input  logic        f_rel,
    input  logic        ev_rst,
    input  logic        ev_dis,
    input  logic        ev_en_rise,
    input  logic        ev_f_rise,
    input  logic        ev_f_fall,
    input  logic        push_en,
    input  logic [5:0]  push_n,
    input  logic [31:0] push_data,
    input  logic        unf_clr,      // host W1C of line_unf
    output logic        p,            // line_out
    output logic        n,
    output logic        oe_release,   // force_active && release_oe: line pins Hi-Z
    output logic [5:0]  ltx_cnt,
    output logic [5:0]  ltx_cnt_nx,    // the value `ltx_cnt` takes at the next edge (timing: engine registers compares of it)
    output logic [31:0] ltx_buf,
    output logic        tx_empty,     // cond LTX_EMPTY (pre-slot state)
    output logic        force_pending,
    output logic        force_active,
    output logic        tx_sent,
    output logic        line_unf,
    output logic        st_level,
    output logic [4:0]  st_ones,
    output logic        st_slot,
    output logic        st_second,
    output logic        st_stuff
);
  // state
  logic        f_pend_q, f_act_q, sent_q;
  logic        lvl_q, half_q, second_q, sp_q;
  logic [4:0]  ones_q;
  logic [31:0] buf_q;
  logic [5:0]  cnt_q;
  logic        out_p_q, out_n_q, unf_q;

  // next state
  logic [10:0] cfg_a;
  logic        en_a, f_pend_a, f_act_a, sent_a;
  logic        lvl_a, half_a, second_a, sp_a;
  logic [4:0]  ones_a, ones_inc;
  logic [31:0] buf_a, shifted, therm;
  logic [5:0]  cnt_a;
  logic        out_p_a, out_n_a, unf_set;
  logic        idle_lvl, need, have_bit, eff, enc, first_v, pl;

  always_comb begin
    // ---- stage A: CFG / force / push effects of this clk's instruction ----
    cfg_a    = cfg;
    en_a     = en;
    f_pend_a = f_pend_q;
    f_act_a  = f_act_q;
    lvl_a    = lvl_q;
    half_a   = half_q;
    second_a = second_q;
    sp_a     = sp_q;
    ones_a   = ones_q;
    sent_a   = sent_q;
    idle_lvl = cfg_a[10] ? ~cfg_a[4] : cfg_a[5];  // diff: idle level forced so that p = 1 on the wire
    if (ev_rst) begin
      lvl_a    = idle_lvl;
      ones_a   = '0;
      half_a   = 1'b0;
      second_a = 1'b0;
      sp_a     = 1'b0;
      sent_a   = 1'b0;
    end
    if (ev_dis) begin
      f_pend_a = 1'b0;
      f_act_a  = 1'b0;
    end else if (ev_en_rise && f_en) begin
      f_pend_a = 1'b1;
    end
    if (ev_f_rise) begin
      f_pend_a = en_a;
    end else if (ev_f_fall) begin
      f_pend_a = 1'b0;
      f_act_a  = 1'b0;
      if (f_act_q) begin  // an active force ends: idle reset
        lvl_a    = idle_lvl;
        ones_a   = '0;
        half_a   = 1'b0;
        second_a = 1'b0;
        sp_a     = 1'b0;
        sent_a   = 1'b0;
      end
    end

    // push: append push_data at position cnt_q; bits below cnt_q keep the old buffer
    shifted = push_data << cnt_q[4:0];  // cnt_q == 32 only with push_n == 0
    for (int i = 0; i < 32; i++) therm[i] = (6'(i) < cnt_q);
    buf_a = (buf_q & therm) | (shifted & ~therm);
    cnt_a = push_en ? (cnt_q + push_n) : cnt_q;

    // ---- stage B: the TX slot ----
    out_p_a  = out_p_q;
    out_n_a  = out_n_q;
    unf_set  = 1'b0;
    need     = 1'b0;
    have_bit = 1'b0;
    eff      = 1'b0;
    enc      = 1'b0;
    first_v  = 1'b0;
    pl       = 1'b0;
    ones_inc = '0;
    if (tick && en_a) begin
      need = !half_a && !sp_a;
      if (f_act_a) begin
        out_p_a = f_p;
        out_n_a = f_n;
      end else if (f_pend_a && need && cnt_a == 6'd0) begin
        f_pend_a = 1'b0;
        f_act_a  = 1'b1;
        lvl_a    = idle_lvl;
        ones_a   = '0;
        half_a   = 1'b0;
        second_a = 1'b0;
        sp_a     = 1'b0;
        sent_a   = 1'b0;
        out_p_a  = f_p;
        out_n_a  = f_n;
      end else begin
        have_bit = need && (cnt_a != 6'd0);
        if (!have_bit && need && sent_a) unf_set = 1'b1;
        if (half_a) begin  // Manchester second half
          half_a  = 1'b0;
          pl      = second_a ^ cfg_a[4];
          out_p_a = pl;
          out_n_a = cfg_a[10] & ~pl;
        end else begin
          if (sp_a) begin  // stuff slot: a 0 bit
            eff    = 1'b0;
            enc    = 1'b1;
            sp_a   = 1'b0;
            ones_a = '0;
          end else if (have_bit) begin
            eff      = buf_a[0];
            enc      = 1'b1;
            sent_a   = 1'b1;
            ones_inc = (ones_a == 5'd16) ? 5'd16 : (ones_a + 5'd1);
            ones_a   = eff ? ones_inc : 5'd0;
            if (cfg_a[9:6] != 4'd0 && eff && !ones_inc[4] && ones_inc[3:0] == cfg_a[9:6]) sp_a = 1'b1;
          end else begin  // idle slot: coder resets to idle
            lvl_a    = idle_lvl;
            ones_a   = '0;
            second_a = 1'b0;
            pl       = idle_lvl ^ cfg_a[4];
            out_p_a  = pl;
            out_n_a  = cfg_a[10] & ~pl;
          end
          if (enc) begin
            if (cfg_a[1]) begin  // Manchester (2: normal, 3: inverted)
              first_v  = ~eff ^ cfg_a[0];
              second_a = ~first_v;
              half_a   = 1'b1;
              pl       = first_v ^ cfg_a[4];
            end else begin
              if (cfg_a[0]) begin  // NRZI: a 0 is a transition
                if (!eff) lvl_a = ~lvl_a;
              end else begin       // NRZ
                lvl_a = eff;
              end
              pl = lvl_a ^ cfg_a[4];
            end
            out_p_a = pl;
            out_n_a = cfg_a[10] & ~pl;
          end
          if (have_bit) begin  // pop
            buf_a = {1'b0, buf_a[31:1]};
            cnt_a = cnt_a - 6'd1;
          end
        end
      end
    end
  end

  always_ff @(posedge clk) begin
    if (clear || rebuild) begin
      f_pend_q <= 1'b0;
      f_act_q  <= 1'b0;
      sent_q   <= 1'b0;
      lvl_q    <= clear ? 1'b0 : (cfg[10] ? ~cfg[4] : cfg[5]);
      half_q   <= 1'b0;
      second_q <= 1'b0;
      sp_q     <= 1'b0;
      ones_q   <= '0;
      buf_q    <= '0;
      cnt_q    <= '0;
      out_p_q  <= 1'b0;
      out_n_q  <= 1'b0;
      unf_q    <= clear ? 1'b0 : (unf_q & ~unf_clr);
    end else begin
      f_pend_q <= f_pend_a;
      f_act_q  <= f_act_a;
      sent_q   <= sent_a;
      lvl_q    <= lvl_a;
      half_q   <= half_a;
      second_q <= second_a;
      sp_q     <= sp_a;
      ones_q   <= ones_a;
      buf_q    <= buf_a;
      cnt_q    <= cnt_a;
      out_p_q  <= out_p_a;
      out_n_q  <= out_n_a;
      unf_q    <= (unf_q & ~unf_clr) | unf_set;
    end
  end

  assign p             = out_p_q;
  assign n             = out_n_q;
  assign oe_release    = f_act_q && f_rel;
  assign ltx_cnt       = cnt_q;
  assign ltx_cnt_nx    = (clear || rebuild) ? 6'd0 : cnt_a;
  assign ltx_buf       = buf_q;
  assign tx_empty      = (cnt_q == 6'd0) && !half_q && !sp_q && !f_pend_q;
  assign force_pending = f_pend_q;
  assign force_active  = f_act_q;
  assign tx_sent       = sent_q;
  assign line_unf      = unf_q;
  assign st_level      = lvl_q;
  assign st_ones       = ones_q;
  assign st_slot       = half_q;
  assign st_second     = second_q;
  assign st_stuff      = sp_q;
  wire unused_ok = &{1'b0, cfg_a[3:2]};  // mode bits 3:2 are reserved
  // Port contract the engine must keep: a push must fit the 32-bit TX buffer (cnt_q + push_n <= 32). Simulation and
  // formal only (POLYGLOT_SIM / FORMAL); absent from the synthesized design. scripts/mutgen/classified.json relies on it.
`ifdef FORMAL
`define LINE_TX_CHECKS
`endif
`ifdef POLYGLOT_SIM
`define LINE_TX_CHECKS
`endif
`ifdef LINE_TX_CHECKS
  always @(posedge clk) begin
    if (!clear && !rebuild && push_en) assert ({1'b0, cnt_q} + {1'b0, push_n} <= 7'd32);
  end
`undef LINE_TX_CHECKS
`endif
endmodule
