// Mirrors: sw/lyrebird/regmap.py Regmap._e_read / _e_write / _cfg_write for one engine block (offsets of
// docs/host.md "Engine block"). The per-engine LOCAL readback mux on addr[7:0] (ruling); `host_regs` does the
// N:1 select on addr[11:8].
//
// Three kinds of offset:
//   engine-owned  DIV, PIN_IN/OUT/SET/SIDE, SHIFT, WRAP, FLAGS (W1C), and the read-only PC and STATE: the
//                 engine owns the storage, validity check and `cfg_err`. A write is forwarded (`fwd_we`) on the
//                 engine's local bus, a read comes from `eng_rdata` (engine.cfg_rdata, a local mux on the same
//                 `cfg_addr`). FLAGS is forwarded too and must be accepted while the engine runs (W1C).
//   store-here    FIFO, RESYNC, CODER_TX/RX, CRC_A/B x5, TX/RX_RING_BASE/SIZE, RX_DEST: storage only for now
//                 (their consumers arrive in R4/Phase 3); validated here, refused while the engine runs.
//                 The raw CRC parameters are 32 bits (read back as written), CTL keeps {refout, refin, width}.
//   ring RO       TX/RX_RING_HEAD/TAIL and TX/RX_RING_COUNT: live pointers of the DMEM ring unit, `ring_ro`
//                 (6 x 16 bit: tx head, tx tail, rx head, rx tail, tx count, rx count).
// Two-stage write (docs/host.md "Register write commit"): clk k validates (`valid`, `is_store`, ...) from the
// unregistered `off`/`wdata`; the strobes `sw`, `fwd_we` and `err` are registered, and clk k+1 commits from the
// registered `c_off`/`c_wdata` (shared copies made in host_regs), so no path crosses the validation and the storage
// update in one clk. The read mux stays combinational on `off`.
// Anything else (reserved offset) is refused: wr_err, no forward. `err` covers a refused store-here write,
// a write to a read-only or unmapped offset (the engine's own refusals come back through eng_cfg_err).
module host_eng_regs #(
    parameter int N = 2,
    parameter int E = 0
) (
    input  logic        clk,
    input  logic        clear,
    input  logic        we,          // a write to this engine's block (block decode already done)
    input  logic [7:0]  off,         // word-aligned offset
    input  logic [31:0] wdata,
    input  logic [7:0]  c_off,       // `off` / `wdata` of the previous clk (commit stage)
    input  logic [31:0] c_wdata,
    input  logic        running,
    input  logic [31:0] eng_rdata,
    input  logic [95:0] ring_ro,
    output logic [31:0] rdata,
    output logic        fwd_we,
    output logic        err,
    // CRC bank and line coder configuration: this block is the single owner, the consumers (crc_bank, line_tx,
    // line_rx) keep no copy. `*_changed` is a one-clk pulse in the clk of an accepted host write that changes the
    // effective config (CRC: compared masked to the width, like the model's CrcConfig; line: a change of
    // CODER_TX, CODER_RX or RESYNC rebuilds the whole LINE port, so both line pulses are the same event).
    output logic [7:0]  crc_a_ctl,       // {refout, refin, width[5:0]}
    output logic [31:0] crc_a_poly,      // raw registers: the bank masks them to the width
    output logic [31:0] crc_a_init,
    output logic [31:0] crc_a_xorout,
    output logic [31:0] crc_a_residue,
    output logic [7:0]  crc_b_ctl,
    output logic [31:0] crc_b_poly,
    output logic [31:0] crc_b_init,
    output logic [31:0] crc_b_xorout,
    output logic [31:0] crc_b_residue,
    output logic [10:0] coder_tx_cfg,    // CFG CODER_TX imm
    output logic [10:0] coder_rx_cfg,
    output logic [4:0]  resync_cfg,
    output logic [3:0]  rx_dest,
    output logic [39:0] ring_cfg,    // {rx_size, rx_base, tx_size, tx_base}, 10 bits each (the OLD value in a set clk)
    output logic        set_tx,      // an accepted TX_RING_BASE/SIZE write commits this clk: pointers reset (dmem_rings)
    output logic        set_rx,
    output logic        crc_a_changed,
    output logic        crc_b_changed,
    output logic        coder_tx_changed,
    output logic        coder_rx_changed,
    // accepted store-here writes (the engine snoops the shared write data to build the post-write config of a rebuild)
    output logic        st_ctx,
    output logic        st_crx,
    output logic        st_rs,
    output logic        st_crc_ctl,
    output logic        st_crc_init,
    output logic        st_crc_bank
);
  localparam logic [7:0] O_FIFO = isa_pkg::REG_E_FIFO_OFF, O_RESYNC = isa_pkg::REG_E_RESYNC_OFF,
                         O_CTX = isa_pkg::REG_E_CODER_TX_OFF, O_CRX = isa_pkg::REG_E_CODER_RX_OFF,
                         O_TXB = isa_pkg::REG_E_TX_RING_BASE_OFF, O_TXS = isa_pkg::REG_E_TX_RING_SIZE_OFF,
                         O_RXB = isa_pkg::REG_E_RX_RING_BASE_OFF, O_RXS = isa_pkg::REG_E_RX_RING_SIZE_OFF,
                         O_DEST = isa_pkg::REG_E_RX_DEST_OFF;

  // storage
  logic        fifo4_q;
  logic [4:0]  resync_q;
  logic [8:0]  coder_tx_q, coder_rx_q;       // CFG imm bits {10:4, 1:0}: bits 3:2 must be 0
  logic [7:0]  crc_ctl_q [2];                // {refout, refin, 0, 0, width[5:0]} packed as {w[9:8], w[5:0]}
  logic [31:0] cqa_q [4];                    // bank A POLY, INIT, XOROUT, RESIDUE (raw)
  logic [15:0] cqb_q [4];                    // bank B: 16 bits (2026-12-15 ruling), the upper bits do not exist
  logic [9:0]  tx_base_q, tx_size_q, rx_base_q, rx_size_q;   // <= 512 (base + size <= 512)
  logic [3:0]  rx_dest_q;

  // ---- classification ---------------------------------------------------------------------------------
  logic is_owned_w, is_owned_r, is_store, is_ring_ro, is_crc, valid;
  always_comb begin
    is_owned_w = off == isa_pkg::REG_E_DIV_OFF || off == isa_pkg::REG_E_PIN_IN_OFF ||
                 off == isa_pkg::REG_E_PIN_OUT_OFF || off == isa_pkg::REG_E_PIN_SET_OFF ||
                 off == isa_pkg::REG_E_PIN_SIDE_OFF || off == isa_pkg::REG_E_SHIFT_OFF ||
                 off == isa_pkg::REG_E_WRAP_OFF || off == isa_pkg::REG_E_FLAGS_OFF;
    is_owned_r = is_owned_w || off == isa_pkg::REG_E_PC_OFF || off == isa_pkg::REG_E_STATE_OFF;
    is_crc     = off >= isa_pkg::REG_E_CRC_A_CTL_OFF && off <= isa_pkg::REG_E_CRC_B_RESIDUE_OFF;
    is_store   = off == O_FIFO || off == O_RESYNC || off == O_CTX || off == O_CRX || is_crc ||
                 off == O_TXB || off == O_TXS || off == O_RXB || off == O_RXS || off == O_DEST;
    is_ring_ro = off == isa_pkg::REG_E_TX_RING_HEAD_OFF || off == isa_pkg::REG_E_TX_RING_TAIL_OFF ||
                 off == isa_pkg::REG_E_RX_RING_HEAD_OFF || off == isa_pkg::REG_E_RX_RING_TAIL_OFF ||
                 off == isa_pkg::REG_E_TX_RING_COUNT_OFF || off == isa_pkg::REG_E_RX_RING_COUNT_OFF;
  end

  // CRC register index: 0x28 CTL_A, 0x2C POLY_A, 0x30 INIT_A, 0x34 XOROUT_A, 0x38 RESIDUE_A, 0x3C CTL_B ...
  logic [3:0] crc_k;       // word index from 0x28 (0..9)
  logic       crc_bank;
  logic [2:0] crc_f;       // 0 = CTL, 1..4 = POLY, INIT, XOROUT, RESIDUE
  always_comb begin
    crc_k    = 4'((off - isa_pkg::REG_E_CRC_A_CTL_OFF) >> 2);
    crc_bank = crc_k >= 4'd5;
    crc_f    = 3'(crc_bank ? crc_k - 4'd5 : crc_k);
  end

  // ---- validity of a store-here write (regmap._cfg_write / EngineConfig, coder, ring, dest checks) -----------
  logic [16:0] sum_base, sum_size;
  logic [5:0]  w6;
  assign w6 = wdata[5:0];
  assign sum_base = {1'b0, wdata[15:0]} + {7'd0, off == O_TXB ? tx_size_q : rx_size_q};
  assign sum_size = {1'b0, wdata[15:0]} + {7'd0, off == O_TXS ? tx_base_q : rx_base_q};
  always_comb begin
    valid = 1'b1;
    if (off == O_FIFO) valid = wdata[2:0] == 3'd2 || wdata[2:0] == 3'd4;
    else if (off == O_CTX || off == O_CRX) valid = wdata[31:11] == 21'd0 && wdata[3:2] == 2'd0;
    else if (is_crc && crc_f == 3'd0) valid = w6 >= 6'd1 && w6 <= 6'd32 && (!crc_bank || w6 <= 6'd16);
    else if (off == O_TXB || off == O_RXB) valid = sum_base <= 17'd512;
    else if (off == O_TXS || off == O_RXS) valid = sum_size <= 17'd512;
    else if (off == O_DEST) valid = wdata[3:0] == 4'd15 || (wdata[3:0] < 4'(N) && wdata[3:0] != 4'(E));
  end

  logic sw_n, sw_q, fwd_q, err_q;
  assign sw_n   = we & is_store & ~running & valid;
  always_ff @(posedge clk) begin
    if (clear) begin
      sw_q <= 1'b0; fwd_q <= 1'b0; err_q <= 1'b0;
    end else begin
      sw_q  <= sw_n;
      fwd_q <= we & is_owned_w;
      err_q <= we & ~is_owned_w & (~is_store | running | ~valid);
    end
  end
  assign fwd_we = fwd_q;
  assign err    = err_q;

  // commit-stage decode of the registered offset
  logic       is_crc_c, crc_bank_c;
  logic [3:0] crc_k_c;
  logic [2:0] crc_f_c;
  always_comb begin
    is_crc_c   = c_off >= isa_pkg::REG_E_CRC_A_CTL_OFF && c_off <= isa_pkg::REG_E_CRC_B_RESIDUE_OFF;
    crc_k_c    = 4'((c_off - isa_pkg::REG_E_CRC_A_CTL_OFF) >> 2);
    crc_bank_c = crc_k_c >= 4'd5;
    crc_f_c    = 3'(crc_bank_c ? crc_k_c - 4'd5 : crc_k_c);
  end

  always_ff @(posedge clk) begin
    if (clear) begin
      fifo4_q <= 1'b0; resync_q <= 5'd0; coder_tx_q <= 9'd0; coder_rx_q <= 9'd0;
      crc_ctl_q[0] <= 8'h20; crc_ctl_q[1] <= 8'h10;   // bank B is at most 16 bits wide (2026-12-15)
      for (int f = 0; f < 4; f++) begin cqa_q[f] <= 32'd0; cqb_q[f] <= 16'd0; end
      tx_base_q <= 10'd0; tx_size_q <= 10'd0; rx_base_q <= 10'd0; rx_size_q <= 10'd0; rx_dest_q <= 4'hF;
    end else if (sw_q) begin
      if (c_off == O_FIFO)   fifo4_q <= c_wdata[2];
      if (c_off == O_RESYNC) resync_q <= c_wdata[4:0];
      if (c_off == O_CTX)    coder_tx_q <= {c_wdata[10:4], c_wdata[1:0]};
      if (c_off == O_CRX)    coder_rx_q <= {c_wdata[10:4], c_wdata[1:0]};
      if (is_crc_c) begin
        if (crc_f_c == 3'd0) crc_ctl_q[crc_bank_c] <= {c_wdata[9:8], c_wdata[5:0]};
        else if (crc_bank_c) cqb_q[crc_f_c[1:0] - 2'd1] <= c_wdata[15:0];
        else                 cqa_q[crc_f_c[1:0] - 2'd1] <= c_wdata;
      end
      if (c_off == O_TXB) tx_base_q <= c_wdata[9:0];
      if (c_off == O_TXS) tx_size_q <= c_wdata[9:0];
      if (c_off == O_RXB) rx_base_q <= c_wdata[9:0];
      if (c_off == O_RXS) rx_size_q <= c_wdata[9:0];
      if (c_off == O_DEST) rx_dest_q <= c_wdata[3:0];
    end
  end

  // ---- config outputs and change pulses (compared at write time, no shadow flops) ----------------------------
  assign crc_a_ctl = crc_ctl_q[0];   assign crc_b_ctl = crc_ctl_q[1];
  assign crc_a_poly = cqa_q[0];   assign crc_a_init = cqa_q[1];
  assign crc_a_xorout = cqa_q[2]; assign crc_a_residue = cqa_q[3];
  assign crc_b_poly = {16'd0, cqb_q[0]};   assign crc_b_init = {16'd0, cqb_q[1]};
  assign crc_b_xorout = {16'd0, cqb_q[2]}; assign crc_b_residue = {16'd0, cqb_q[3]};
  assign coder_tx_cfg = {coder_tx_q[8:2], 2'b00, coder_tx_q[1:0]};
  assign coder_rx_cfg = {coder_rx_q[8:2], 2'b00, coder_rx_q[1:0]};
  assign resync_cfg = resync_q;
  assign rx_dest = rx_dest_q;
  assign ring_cfg = {rx_size_q, rx_base_q, tx_size_q, tx_base_q};
  assign set_tx = sw_q & (c_off == O_TXB || c_off == O_TXS);
  assign set_rx = sw_q & (c_off == O_RXB || c_off == O_RXS);

  function automatic logic [31:0] wmask(input logic [5:0] w);   // width 1..32
    wmask = w[5] ? 32'hFFFFFFFF : (32'd1 << w[4:0]) - 32'd1;
  endfunction

  logic        wb;                      // bank of the CRC write
  logic [7:0]  n_ctl;
  logic [31:0] m_old, f_old;
  logic        crc_diff, line_diff;
  always_comb begin
    wb    = crc_bank;
    n_ctl = {wdata[9:8], wdata[5:0]};
    m_old = wmask(crc_ctl_q[wb][5:0]);
    f_old = wb ? {16'd0, cqb_q[crc_f[1:0] - 2'd1]} : cqa_q[crc_f[1:0] - 2'd1];
    // CTL: any change of width/refin/refout is a change. POLY/INIT/XOROUT/RESIDUE: the width does not change, so only
    // the written field under the current mask can change the masked config (one compare instead of four).
    crc_diff = (crc_f == 3'd0) ? (n_ctl != crc_ctl_q[wb]) : (((wdata ^ f_old) & m_old) != 32'd0);
    line_diff = (off == O_CTX && {wdata[10:4], wdata[1:0]} != coder_tx_q) ||
                (off == O_CRX && {wdata[10:4], wdata[1:0]} != coder_rx_q) ||
                (off == O_RESYNC && wdata[4:0] != resync_q);
  end
  // the change flags are decided in the validation clk (the state they compare against cannot change in between:
  // register writes are at least 2 clks apart, docs/host.md) and registered, so they pulse in the commit clk
  logic crc_a_chg_q, crc_b_chg_q, line_chg_q;
  always_ff @(posedge clk) begin
    if (clear) begin
      crc_a_chg_q <= 1'b0; crc_b_chg_q <= 1'b0; line_chg_q <= 1'b0;
    end else begin
      crc_a_chg_q <= sw_n & is_crc & ~crc_bank & crc_diff;
      crc_b_chg_q <= sw_n & is_crc & crc_bank & crc_diff;
      line_chg_q  <= sw_n & line_diff;
    end
  end
  assign crc_a_changed    = crc_a_chg_q;
  assign crc_b_changed    = crc_b_chg_q;
  assign coder_tx_changed = line_chg_q;
  assign coder_rx_changed = line_chg_q;
  // the engine's view of the committing write (same clk as the change pulses): which register, from the committed copy
  assign st_ctx      = sw_q & (c_off == O_CTX);
  assign st_crx      = sw_q & (c_off == O_CRX);
  assign st_rs       = sw_q & (c_off == O_RESYNC);
  assign st_crc_ctl  = sw_q & is_crc_c & (crc_f_c == 3'd0);
  assign st_crc_init = sw_q & is_crc_c & (crc_f_c == 3'd2);
  assign st_crc_bank = crc_bank_c;

  // ---- local readback mux on off ---------------------------------------------------------------------------
  always_comb begin
    rdata = 32'd0;
    if (is_owned_r) rdata = eng_rdata;
    else if (off == O_FIFO) rdata = {29'd0, fifo4_q, ~fifo4_q, 1'b0};
    else if (off == O_RESYNC) rdata = {27'd0, resync_q};
    else if (off == O_CTX) rdata = {21'd0, coder_tx_q[8:2], 2'b00, coder_tx_q[1:0]};
    else if (off == O_CRX) rdata = {21'd0, coder_rx_q[8:2], 2'b00, coder_rx_q[1:0]};
    else if (is_crc) begin
      if (crc_f == 3'd0) rdata = {22'd0, crc_ctl_q[crc_bank][7:6], 2'b00, crc_ctl_q[crc_bank][5:0]};
      else               rdata = crc_bank ? {16'd0, cqb_q[crc_f[1:0] - 2'd1]} : cqa_q[crc_f[1:0] - 2'd1];
    end
    else if (off == O_TXB) rdata = {22'd0, tx_base_q};
    else if (off == O_TXS) rdata = {22'd0, tx_size_q};
    else if (off == O_RXB) rdata = {22'd0, rx_base_q};
    else if (off == O_RXS) rdata = {22'd0, rx_size_q};
    else if (off == O_DEST) rdata = {28'd0, rx_dest_q};
    else if (off == isa_pkg::REG_E_TX_RING_HEAD_OFF)  rdata = {16'd0, ring_ro[15:0]};
    else if (off == isa_pkg::REG_E_TX_RING_TAIL_OFF)  rdata = {16'd0, ring_ro[31:16]};
    else if (off == isa_pkg::REG_E_RX_RING_HEAD_OFF)  rdata = {16'd0, ring_ro[47:32]};
    else if (off == isa_pkg::REG_E_RX_RING_TAIL_OFF)  rdata = {16'd0, ring_ro[63:48]};
    else if (off == isa_pkg::REG_E_TX_RING_COUNT_OFF) rdata = {16'd0, ring_ro[79:64]};
    else if (off == isa_pkg::REG_E_RX_RING_COUNT_OFF) rdata = {16'd0, ring_ro[95:80]};
  end

  wire unused_ok = &{1'b0, is_ring_ro};
endmodule
