// Line coder TX: 32-bit TX line buffer, NRZ/NRZI/Manchester (+inv) encoder with bit stuffing, differential pair,
// queued line force. Mirrors sw/polyglot/coder.py TxCoder and the TX half of sw/polyglot/engine_line.py LinePort
// (docs/isa.md "LINE port" and "Per-clk order").
//
// One clk, in model order: host `rebuild` (wins over everything) | CFG write (`cfg_we` CODER_TX or `force_we`
// LINE_FORCE; one per instruction) + `push_en` (OUT LINE / CRC EMIT, the engine guarantees ltx_cnt + push_n <= 32)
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
    input  logic        rebuild,      // host reconfigure: rebuild the TX half of the LinePort from rebuild_cfg
    input  logic [10:0] rebuild_cfg,  // coder config (CODER_TX imm [10:0], line_tx_en = 0)
    input  logic        cfg_we,       // CFG CODER_TX
    input  logic [11:0] cfg_imm,      // [3:0] mode [4] inv [5] idle [9:6] stuff_len [10] diff [11] line_tx_en
    input  logic        force_we,     // CFG LINE_FORCE
    input  logic [3:0]  force_imm,    // [0] en [1] p [2] n [3] release_oe
    input  logic        push_en,
    input  logic [5:0]  push_n,
    input  logic [31:0] push_data,
    input  logic        unf_clr,      // host W1C of line_unf
    output logic        p,            // line_out
    output logic        n,
    output logic        oe_release,   // force_active && release_oe: line pins Hi-Z
    output logic [5:0]  ltx_cnt,
    output logic [31:0] ltx_buf,
    output logic        tx_empty,     // cond LTX_EMPTY (pre-slot state)
    output logic        tx_en,
    output logic        force_pending,
    output logic        force_active,
    output logic        tx_sent,
    output logic        line_unf,
    output logic [10:0] tx_imm,
    output logic [3:0]  force_imm_q,
    output logic        st_level,
    output logic [4:0]  st_ones,
    output logic        st_slot,
    output logic        st_second,
    output logic        st_stuff
);
  // state
  logic        en_q, f_en_q, f_p_q, f_n_q, f_rel_q, f_pend_q, f_act_q, sent_q;
  logic [10:0] cfg_q;
  logic        lvl_q, half_q, second_q, sp_q;
  logic [4:0]  ones_q;
  logic [31:0] buf_q;
  logic [5:0]  cnt_q;
  logic        out_p_q, out_n_q, unf_q;

  // next state
  logic [10:0] cfg_a;
  logic        en_a, f_en_a, f_p_a, f_n_a, f_rel_a, f_pend_a, f_act_a, sent_a;
  logic        lvl_a, half_a, second_a, sp_a;
  logic [4:0]  ones_a, ones_inc;
  logic [31:0] buf_a, shifted, therm;
  logic [5:0]  cnt_a;
  logic        out_p_a, out_n_a, unf_set;
  logic        idle_lvl, need, have_bit, eff, enc, first_v, rst_coder, pl;

  always_comb begin
    // ---- stage A: CFG / force / push effects of this clk's instruction ----
    cfg_a    = cfg_q;
    en_a     = en_q;
    f_en_a   = f_en_q;
    f_p_a    = f_p_q;
    f_n_a    = f_n_q;
    f_rel_a  = f_rel_q;
    f_pend_a = f_pend_q;
    f_act_a  = f_act_q;
    lvl_a    = lvl_q;
    half_a   = half_q;
    second_a = second_q;
    sp_a     = sp_q;
    ones_a   = ones_q;
    sent_a   = sent_q;
    if (cfg_we) begin
      cfg_a = cfg_imm[10:0];
      en_a  = cfg_imm[11];
    end
    idle_lvl  = cfg_a[10] ? ~cfg_a[4] : cfg_a[5];  // diff: idle level forced so that p = 1 on the wire
    rst_coder = cfg_we && ((cfg_imm[3:0] != cfg_q[3:0]) || (cfg_imm[11] && !en_q));
    if (rst_coder) begin
      lvl_a    = idle_lvl;
      ones_a   = '0;
      half_a   = 1'b0;
      second_a = 1'b0;
      sp_a     = 1'b0;
      sent_a   = 1'b0;
    end
    if (cfg_we) begin
      if (!cfg_imm[11]) begin
        f_pend_a = 1'b0;
        f_act_a  = 1'b0;
      end else if (!en_q && f_en_q) begin
        f_pend_a = 1'b1;
      end
    end
    if (force_we) begin
      f_en_a  = force_imm[0];
      f_p_a   = force_imm[1];
      f_n_a   = force_imm[2];
      f_rel_a = force_imm[3];
      if (force_imm[0] && !f_en_q) begin
        f_pend_a = en_a;
      end else if (!force_imm[0] && f_en_q) begin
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
        out_p_a = f_p_a;
        out_n_a = f_n_a;
      end else if (f_pend_a && need && cnt_a == 6'd0) begin
        f_pend_a = 1'b0;
        f_act_a  = 1'b1;
        lvl_a    = idle_lvl;
        ones_a   = '0;
        half_a   = 1'b0;
        second_a = 1'b0;
        sp_a     = 1'b0;
        sent_a   = 1'b0;
        out_p_a  = f_p_a;
        out_n_a  = f_n_a;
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
      cfg_q    <= clear ? 11'd0 : rebuild_cfg;
      en_q     <= 1'b0;
      f_en_q   <= 1'b0;
      f_p_q    <= 1'b0;
      f_n_q    <= 1'b0;
      f_rel_q  <= 1'b0;
      f_pend_q <= 1'b0;
      f_act_q  <= 1'b0;
      sent_q   <= 1'b0;
      lvl_q    <= clear ? 1'b0 : (rebuild_cfg[10] ? ~rebuild_cfg[4] : rebuild_cfg[5]);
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
      cfg_q    <= cfg_a;
      en_q     <= en_a;
      f_en_q   <= f_en_a;
      f_p_q    <= f_p_a;
      f_n_q    <= f_n_a;
      f_rel_q  <= f_rel_a;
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
  assign oe_release    = f_act_q && f_rel_q;
  assign ltx_cnt       = cnt_q;
  assign ltx_buf       = buf_q;
  assign tx_empty      = (cnt_q == 6'd0) && !half_q && !sp_q && !f_pend_q;
  assign tx_en         = en_q;
  assign force_pending = f_pend_q;
  assign force_active  = f_act_q;
  assign tx_sent       = sent_q;
  assign line_unf      = unf_q;
  assign tx_imm        = cfg_q;
  assign force_imm_q   = {f_rel_q, f_n_q, f_p_q, f_en_q};
  assign st_level      = lvl_q;
  assign st_ones       = ones_q;
  assign st_slot       = half_q;
  assign st_second     = second_q;
  assign st_stuff      = sp_q;
endmodule
