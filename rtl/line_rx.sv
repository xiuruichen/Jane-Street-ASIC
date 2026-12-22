// Line coder RX: slot decoder (NRZ/NRZI/Manchester, +inv, diff pair, bit-stuff removal, idle hunt) and the 32-bit
// RX line buffer. Mirrors sw/lyrebird/coder.py RxCoder and the RX half of sw/lyrebird/engine_line.py LinePort.
//
// Configuration is owned by the regmap: `cfg`/`en` are the EFFECTIVE values of this clk (post-write); `ev_we` (any
// CFG CODER_RX write) and `ev_rst` (mode change or en 0->1) are one-clk pulses computed at write time. `rebuild`
// resets all state (flags kept); the regmap supplies the rebuilt config as the effective `cfg`.
// One clk, in model order: host `rebuild` (wins) | engine instruction effects (`ev_we`, `pop_en`
// IN LINE n) -> then, if `tick` and line_rx_en, one RX slot on (p_in, n_in) that sees the post-instruction
// config and buffer. `dec_valid`/`dec_bit` report the bit decoded in this clk's slot (for the CRC tap); they are
// combinational on the inputs and are not registered. Outputs other than those are the registered pre-slot state.
//
// rx_buf[0] is the oldest bit. IN LINE n takes rx_buf[n-1:0], oldest bit first (the engine shifts it into ISR);
// pop_n removes those n bits (the engine guarantees pop_n <= rx_cnt). rx_buf[i] is valid for i < rx_cnt only.
//
// Two layers of sticky error bits, exactly like the model: the coder's own `c_stuff_err` / `c_line_err` (cleared
// by CFG CODER_RX writes and rebuilds) set the port flags on every RX slot (so a host W1C of a flag is undone
// by the next slot while the coder bit still stands). st_ones saturates at 16 (the model counter is unbounded).
module line_rx (
    input  logic        clk,
    input  logic        clear,
    input  logic        tick,
    input  logic        rebuild,
    input  logic [10:0] cfg,           // effective CODER_RX [3:0] mode [4] inv [5] idle [9:6] stuff_len [10] diff
    input  logic        en,            // effective line_rx_en
    input  logic        ev_we,
    input  logic        ev_rst,
    input  logic        pop_en,
    input  logic [5:0]  pop_n,
    input  logic        p_in,          // pins_in[in_base]
    input  logic        n_in,          // pins_in[in_base + 1]
    input  logic [2:0]  flag_clr,      // host W1C: [0] line_ovf [1] stuff_err [2] line_err
    output logic        dec_valid,
    output logic        dec_bit,
    output logic [5:0]  rx_cnt,
    output logic [5:0]  rx_cnt_nx,     // the value `rx_cnt` takes at the next edge (timing: engine registers compares of it)
    output logic [31:0] rx_buf,
    output logic        both_low,
    output logic        flag_line_ovf,
    output logic        flag_stuff_err,
    output logic        flag_line_err,
    output logic        st_prev,
    output logic [4:0]  st_ones,
    output logic        st_slot,
    output logic        st_first,
    output logic        st_hunting
);
  logic        prev_q, slot_q, first_q, hunt_q, bl_q, cse_q, cle_q;
  logic [4:0]  ones_q;
  logic [31:0] buf_q;
  logic [5:0]  cnt_q;
  logic        f_ovf_q, f_se_q, f_le_q;

  logic [10:0] cfg_a;  // [3:2] unused here (mode bits 3:2 are reserved)
  logic        en_a, prev_a, slot_a, first_a, hunt_a, bl_a, cse_a, cle_a, f_se_a, f_ovf_a, f_le_a;
  logic [4:0]  ones_a, ones_inc;
  logic [31:0] buf_a;
  logic [5:0]  cnt_a;
  logic        lg, bit_v, bit_x, skip_bit;

  always_comb begin
    cfg_a   = cfg;
    en_a    = en;
    prev_a  = prev_q;
    slot_a  = slot_q;
    first_a = first_q;
    hunt_a  = hunt_q;
    bl_a    = bl_q;
    cse_a   = cse_q;
    cle_a   = cle_q;
    ones_a  = ones_q;
    f_se_a  = f_se_q & ~flag_clr[1];
    f_ovf_a = f_ovf_q & ~flag_clr[0];
    f_le_a  = f_le_q & ~flag_clr[2];
    // ---- instruction effects ----
    if (ev_we) begin
      if (ev_rst) begin  // _build_rx: fresh RxCoder, hunting
        prev_a  = cfg_a[5];
        ones_a  = '0;
        slot_a  = 1'b0;
        first_a = 1'b0;
        hunt_a  = 1'b1;
        bl_a    = 1'b0;
        cse_a   = 1'b0;
        cle_a   = 1'b0;
      end else begin
        cse_a = 1'b0;
      end
      f_se_a = 1'b0;  // every CFG CODER_RX write clears STUFF_ERR
    end
    cnt_a = cnt_q;
    buf_a = buf_q;
    if (pop_en) begin
      buf_a = buf_q >> pop_n;
      cnt_a = cnt_q - pop_n;
    end

    // ---- RX slot ----
    dec_valid = 1'b0;
    dec_bit   = 1'b0;
    bit_v     = 1'b0;
    bit_x     = 1'b0;
    lg        = 1'b0;
    skip_bit  = 1'b0;
    ones_inc  = '0;
    if (tick && en_a && !rebuild && !clear) begin
      bl_a = cfg_a[10] && !p_in && !n_in;
      if (bl_a) begin
        prev_a  = cfg_a[5];  // _reset
        ones_a  = '0;
        slot_a  = 1'b0;
        first_a = 1'b0;
        hunt_a  = 1'b1;
      end else if (cfg_a[10] && p_in == n_in) begin
        cle_a = 1'b1;  // (1,1) in diff mode
      end else begin
        lg = p_in ^ cfg_a[4];
        if (hunt_a && lg == cfg_a[5]) begin
          bit_x = 1'b0;  // still idle: no bit
        end else begin
          hunt_a = 1'b0;
          if (cfg_a[1]) begin  // Manchester
            if (!slot_a) begin
              first_a = lg;
              slot_a  = 1'b1;
            end else begin
              // two equal slots span a bit boundary: this one is the first half of the next bit, so slot_a stays 1
              if (lg != first_a) begin
                slot_a = 1'b0;
                bit_v  = 1'b1;
                bit_x  = lg ^ cfg_a[0];
              end
            end
          end else if (cfg_a[0]) begin  // NRZI: 1 = no transition
            bit_v  = 1'b1;
            bit_x  = (lg == prev_a);
            prev_a = lg;
          end else begin
            bit_v = 1'b1;
            bit_x = lg;
          end
          if (bit_v && cfg_a[9:6] != 4'd0) begin  // destuff
            if (!ones_a[4] && ones_a[3:0] == cfg_a[9:6]) begin
              ones_a   = '0;
              skip_bit = 1'b1;
              if (bit_x) cse_a = 1'b1;
            end else begin
              ones_inc = (ones_a == 5'd16) ? 5'd16 : (ones_a + 5'd1);
              ones_a   = bit_x ? ones_inc : 5'd0;
            end
          end
        end
      end
      dec_valid = bit_v && !skip_bit;
      dec_bit   = bit_x;
      if (cse_a) f_se_a = 1'b1;
      if (cle_a) f_le_a = 1'b1;
      if (dec_valid) begin
        if (cnt_a < 6'd32) begin
          for (int i = 0; i < 32; i++) if (6'(i) == cnt_a) buf_a[i] = bit_x;
          cnt_a = cnt_a + 6'd1;
        end else begin
          f_ovf_a = 1'b1;
        end
      end
    end
  end

  always_ff @(posedge clk) begin
    if (clear || rebuild) begin
      prev_q  <= clear ? 1'b0 : cfg[5];
      slot_q  <= 1'b0;
      first_q <= 1'b0;
      hunt_q  <= 1'b1;
      bl_q    <= 1'b0;
      cse_q   <= 1'b0;
      cle_q   <= 1'b0;
      ones_q  <= '0;
      buf_q   <= '0;
      cnt_q   <= '0;
      f_ovf_q <= clear ? 1'b0 : f_ovf_q & ~flag_clr[0];
      f_se_q  <= clear ? 1'b0 : f_se_q & ~flag_clr[1];
      f_le_q  <= clear ? 1'b0 : f_le_q & ~flag_clr[2];
    end else begin
      prev_q  <= prev_a;
      slot_q  <= slot_a;
      first_q <= first_a;
      hunt_q  <= hunt_a;
      bl_q    <= bl_a;
      cse_q   <= cse_a;
      cle_q   <= cle_a;
      ones_q  <= ones_a;
      buf_q   <= buf_a;
      cnt_q   <= cnt_a;
      f_ovf_q <= f_ovf_a;
      f_se_q  <= f_se_a;
      f_le_q  <= f_le_a;
    end
  end

  assign rx_cnt         = cnt_q;
  assign rx_cnt_nx      = (clear || rebuild) ? 6'd0 : cnt_a;
  assign rx_buf         = buf_q;
  assign both_low       = bl_q;
  assign flag_line_ovf  = f_ovf_q;
  assign flag_stuff_err = f_se_q;
  assign flag_line_err  = f_le_q;
  assign st_prev        = prev_q;
  assign st_ones        = ones_q;
  assign st_slot        = slot_q;
  assign st_first       = first_q;
  assign st_hunting     = hunt_q;
  wire unused_ok = &{1'b0, cfg_a[3:2]};  // mode bits 3:2 are reserved
  // Port contract the engine must keep (docs/isa.md IN LINE): never pop more bits than the buffer holds. Simulation and
  // formal only (LYREBIRD_SIM / FORMAL); absent from the synthesized design. scripts/mutgen/classified.json relies on it.
`ifdef FORMAL
`define LINE_RX_CHECKS
`endif
`ifdef LYREBIRD_SIM
`define LINE_RX_CHECKS
`endif
`ifdef LINE_RX_CHECKS
  always @(posedge clk) begin
    if (!clear && !rebuild && pop_en) assert (pop_n <= cnt_q);
  end
`undef LINE_RX_CHECKS
`endif
endmodule
