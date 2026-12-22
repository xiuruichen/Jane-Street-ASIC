// Mirrors: sw/polyglot/engine.py class Engine (step(pins_in, irq), snapshot()) with engine_ops.py and
// engine_line.py (LINE port, coders), per docs/isa.md "Engine model". One bit-engine: fetch, ALU/shifter, ISR/OSR,
// X/Y, TMR/MATCH, two FIFOs, two CRC banks, divider, line coder. `imem_*` is the SRAM macro read port,
// `cfg_*` the local register bus (the engine owns a local readback mux selected by cfg_addr[7:0]; the chip
// does the N:1 select), `dm_*` the DMEM TDM request port, `host_*` the host control and FIFO ops.
//
// R3 scope (lockstep-checked against the model): fetch/delay/stall framework, divider, JMP (ALWAYS, NOT_X, X_DEC,
// NOT_Y, Y_DEC, X_NE_Y, PIN, NOT_PIN, MATCH, NOT_MATCH, TMR_Z), SET, SETR, MOV (all MovReg, NONE/INV/REV),
// ADD/SUB/AND/OR/XOR, JTAB, WAIT PIN and WAIT GPIO with the timeout, TMR, side-set with the pin priority (line >
// side > OUT/SET; the line lands in Phase 3), the sticky `illegal` flag, host run/halt/step/restart and the config
// registers DIV, PIN_IN, PIN_OUT, PIN_SET, PIN_SIDE, SHIFT, WRAP (written through cfg_*; a write to a running
// engine or with an invalid value raises cfg_err and changes nothing).
// R4 scope: IN and OUT (src PINS/X/Y/NULL/ISR/OSR, dst PINS/X/Y/NULL/PINDIRS/PC/ISR; LINE and CRC are Phase 3),
// PUSH and PULL (blocking, non-blocking, IfFull/IfEmpty), autopush and autopull, the TX and RX FIFOs (depth
// parameter), the sticky `overflow` flag, WAIT IRQ, IRQ set/clear/wait and the OSRE and ISRF conds. IN, OUT and
// the ISR/OSR counters use the ONE shared funnel shifter (IN PINS gathers through rot16). Stalling ops decide
// from flop-only terms (`need_q` etc.) so that imem_q drives only a small compare into `adv` (fetch path).
// Every other legal op (CFG, CRC, WAIT EDGE, IN LINE/CRC, OUT LINE) acts as a NOP until Phase 3.
//
// Tick model (docs/isa.md "Per-clk order"): `go` is the divider tick (or the pending host step while halted);
// `execute` = go with delay_left == 0 runs the instruction in `f_instr` (= imem[pc], see fetch.sv). A stalling
// instruction (`stall_now`) holds pc and keeps delay_left at 0. A reserved encoding sets `illegal_q` and runs as
// `MOV Y,Y` with its own delay and side fields. State written by an instruction is written whatever a same-clk
// host restart does (restart only resets pc, delay and the stall: the model applies host ops after the tick).
// Model quirk mirrored on purpose: the DIV register keeps a shadow of the last host-written value
// (`div_cfg_*_q`, the model's EngineConfig); a host write that equals the shadow leaves the live divider alone
// (even after SETR DIV changed it), a different one reloads it and clears the accumulator.
module engine #(
    parameter int FIFO_DEPTH = 2
) (
    input  logic                    clk,
    input  logic                    clear,
    // pins (already synchronized by the chip)
    input  logic [15:0]             pins_in,
    output logic [15:0]             pins_out,
    output logic [15:0]             pins_oe,
    // the same outputs as the chip merge sees them (side-set mask delayed one clk, see `smask_sh_q`)
    output logic [15:0]             chip_out,
    output logic [15:0]             chip_oe,
    // shared IRQ flags
    input  logic [7:0]              irq_in,
    output logic [7:0]              irq_set,
    output logic [7:0]              irq_clr,
    // IMEM read port
    output logic [isa_pkg::ISA_IMEM_AW-1:0]  imem_addr,
    input  logic [31:0]             imem_q,
    input  logic                    imem_wr,        // host IMEM write to this engine (refetch, see fetch.sv)
    // local register bus
    input  logic                    cfg_we,
    input  logic [7:0]              cfg_addr,
    input  logic [31:0]             cfg_wdata,
    output logic [31:0]             cfg_rdata,
    output logic                    cfg_err,
    // CRC bank / line coder configuration (single owner: host_eng_regs; ctl = {refout, refin, 0, 0, width[5:0]}),
    // host change pulses and accepted store-write strobes (the shared write data is on cfg_wdata)
    input  logic [7:0]              crc_a_ctl,
    input  logic [31:0]             crc_a_poly,
    input  logic [31:0]             crc_a_init,
    input  logic [31:0]             crc_a_xorout,
    input  logic [31:0]             crc_a_residue,
    input  logic [7:0]              crc_b_ctl,
    input  logic [31:0]             crc_b_poly,
    input  logic [31:0]             crc_b_init,
    input  logic [31:0]             crc_b_xorout,
    input  logic [31:0]             crc_b_residue,
    input  logic [10:0]             coder_tx_cfg,
    input  logic [10:0]             coder_rx_cfg,
    input  logic [4:0]              resync_cfg,
    input  logic                    crc_a_changed,
    input  logic                    crc_b_changed,
    input  logic                    line_changed,    // coder_tx/rx or RESYNC config changed: the LINE port is rebuilt
    input  logic                    st_ctx,
    input  logic                    st_crx,
    input  logic                    st_rs,
    input  logic                    st_crc_ctl,
    input  logic                    st_crc_init,
    input  logic                    st_crc_bank,
    // host control (applied at the end of the clk)
    input  logic                    host_run,
    input  logic                    host_halt,
    input  logic                    host_step,
    input  logic                    host_restart,
    input  logic                    host_exec_valid,
    input  logic [31:0]             host_exec_word,
    input  logic                    host_tx_push,     // TX FIFO port B: the host push (served second)
    input  logic [31:0]             host_tx_din,
    input  logic                    chain_tx_push,    // TX FIFO port A: a chain move or ring landing (served first)
    input  logic [31:0]             chain_tx_din,
    input  logic                    host_rx_pop,
    output logic [31:0]             host_rx_dout,
    output logic                    host_rx_empty,
    output logic [31:0]             host_rx_second,
    output logic                    host_rx_two,
    output logic                    chain_valid,
    output logic [31:0]             chain_head,
    output logic                    host_tx_full,
    output logic                    host_tx_room,   // a host TX push this clk is accepted (room after the engine pop and a port-A word)
    output logic                    tx_room1,       // port A accepted: len after the engine's pop < depth (dmem_rings tx_room1)
    output logic                    tx_room2,       // len after the pop + 1 < depth (dmem_rings tx_room2)
    output logic                    running,
    output logic                    exec_pending,
    output logic                    ovf_flag,
    // DMEM TDM port
    output logic                    dm_req,
    output logic                    dm_we,
    output logic [8:0]              dm_addr,
    output logic [31:0]             dm_wdata,
    input  logic                    dm_gnt,
    input  logic [31:0]             dm_rdata,
    input  logic                    dm_rvalid
);
  localparam int AW = isa_pkg::ISA_IMEM_AW;
  localparam int DW = isa_pkg::ISA_DELAY_W;

  // the register fields and the instruction fields must fit the widths used below
  if (isa_pkg::F_JMP_TARGET_W < AW) begin : g_chk_target
    $error("JMP target field is narrower than the IMEM address");
  end
  if (isa_pkg::REG_E_WRAP_WRAP_BOTTOM_W != AW || isa_pkg::REG_E_WRAP_WRAP_TOP_W != AW) begin : g_chk_wrap
    $error("WRAP register fields must be IMEM-address wide");
  end
  if (isa_pkg::REG_E_DIV_DIV_INT_W != 16 || isa_pkg::REG_E_DIV_DIV_FRAC_W != 8) begin : g_chk_div
    $error("divider is built for a 16.8 period");
  end
  if (isa_pkg::REG_E_PIN_IN_IN_BASE_W != 4 || isa_pkg::REG_E_PIN_IN_JMP_PIN_W != 4 ||
      isa_pkg::REG_E_PIN_OUT_OUT_BASE_W != 4 || isa_pkg::REG_E_PIN_SET_SET_BASE_W != 4 ||
      isa_pkg::REG_E_PIN_SIDE_SIDE_BASE_W != 4) begin : g_chk_pinbase
    $error("pin base fields are 4 bits");
  end
  if (isa_pkg::REG_E_PIN_OUT_OUT_COUNT_W != 5 || isa_pkg::REG_E_PIN_SET_SET_COUNT_W != 5 ||
      isa_pkg::REG_E_PIN_SIDE_SIDE_COUNT_W != 5) begin : g_chk_pincount
    $error("pin count fields are 5 bits");
  end
  if (isa_pkg::REG_E_SHIFT_PUSH_THRESH_W != 6 || isa_pkg::REG_E_SHIFT_PULL_THRESH_W != 6) begin : g_chk_thresh
    $error("threshold fields are 6 bits");
  end
  if (isa_pkg::F_SET_IMM_W != 16 || isa_pkg::F_SETR_IMM_W != 16 || isa_pkg::F_ADD_IMM_W != 16) begin : g_chk_imm
    $error("SET/SETR/ALU immediates are 16 bits");
  end
  if (isa_pkg::F_WAIT_ALT_W < AW || isa_pkg::F_JTAB_BASE_W < AW) begin : g_chk_addr
    $error("WAIT alt / JTAB base fields are narrower than the IMEM address");
  end

  // ---- reset values of the config registers (generated from a fresh model) -----------------------------
  localparam logic [3:0] RST_IN_BASE   = isa_pkg::REG_E_PIN_IN_RST[isa_pkg::REG_E_PIN_IN_IN_BASE_LSB+:4];
  localparam logic [3:0] RST_JMP_PIN   = isa_pkg::REG_E_PIN_IN_RST[isa_pkg::REG_E_PIN_IN_JMP_PIN_LSB+:4];
  localparam logic [3:0] RST_OUT_BASE  = isa_pkg::REG_E_PIN_OUT_RST[isa_pkg::REG_E_PIN_OUT_OUT_BASE_LSB+:4];
  localparam logic [4:0] RST_OUT_COUNT = isa_pkg::REG_E_PIN_OUT_RST[isa_pkg::REG_E_PIN_OUT_OUT_COUNT_LSB+:5];
  localparam logic [3:0] RST_SET_BASE  = isa_pkg::REG_E_PIN_SET_RST[isa_pkg::REG_E_PIN_SET_SET_BASE_LSB+:4];
  localparam logic [4:0] RST_SET_COUNT = isa_pkg::REG_E_PIN_SET_RST[isa_pkg::REG_E_PIN_SET_SET_COUNT_LSB+:5];
  localparam logic [3:0] RST_SIDE_BASE = isa_pkg::REG_E_PIN_SIDE_RST[isa_pkg::REG_E_PIN_SIDE_SIDE_BASE_LSB+:4];
  localparam logic [4:0] RST_SIDE_COUNT = isa_pkg::REG_E_PIN_SIDE_RST[isa_pkg::REG_E_PIN_SIDE_SIDE_COUNT_LSB+:5];
  localparam logic       RST_IN_SHR    = isa_pkg::REG_E_SHIFT_RST[isa_pkg::REG_E_SHIFT_IN_SHIFT_RIGHT_LSB];
  localparam logic       RST_OUT_SHR   = isa_pkg::REG_E_SHIFT_RST[isa_pkg::REG_E_SHIFT_OUT_SHIFT_RIGHT_LSB];
  localparam logic       RST_AUTOPUSH  = isa_pkg::REG_E_SHIFT_RST[isa_pkg::REG_E_SHIFT_AUTOPUSH_LSB];
  localparam logic       RST_AUTOPULL  = isa_pkg::REG_E_SHIFT_RST[isa_pkg::REG_E_SHIFT_AUTOPULL_LSB];
  localparam logic [5:0] RST_PUSH_THR  = isa_pkg::REG_E_SHIFT_RST[isa_pkg::REG_E_SHIFT_PUSH_THRESH_LSB+:6];
  localparam logic [5:0] RST_PULL_THR  = isa_pkg::REG_E_SHIFT_RST[isa_pkg::REG_E_SHIFT_PULL_THRESH_LSB+:6];
  localparam logic [15:0] RST_DIV_INT  = isa_pkg::REG_E_DIV_RST[isa_pkg::REG_E_DIV_DIV_INT_LSB+:16];
  localparam logic [7:0]  RST_DIV_FRAC = isa_pkg::REG_E_DIV_RST[isa_pkg::REG_E_DIV_DIV_FRAC_LSB+:8];
  localparam logic [31:0] OSR_EMPTY_CNT = 32'd32;  // reset: OSR empty (docs/isa.md "Engine model")

  // ---- shell wires (crc banks and FIFOs arrive in R4 / Phase 3) ----------------------------------------
  logic [AW-1:0]          f_pc;
  logic [31:0]            f_instr;
  logic                   tick;
  logic [23:0]            div_acc;
  // CRC bank, line coder and edge nets (the instances are further down; the decode and conds need them early)
  logic                   crc_ok_w, crc_refin_w, crc_en_q, crc_bank_q, ltx_empty_w, both_low_w, stuff_err_w;
  logic [31:0]            crc_val_w, rx_buf_w;
  logic [5:0]             crc_width_w, ltx_cnt_w, rx_cnt_w, cp_cnt_q, ltx_cnt_nx_w, rx_cnt_nx_w;
  logic [5:0]             crc_width_s;
  logic                   cur_in, rs_prev_q, prev_in_q, resync_w, ltx_p_w, ltx_n_w, ltx_rel_w, line_diff_w;
  logic                   ltx_en_q, line_unf_w, line_ovf_w, line_err_w;
  logic [31:0]            txf_dout, rxf_dout;
  logic                   ovf_q, ovf_set, isrf, osre;
  logic [7:0]             irq_set_q, irq_clr_q;
  logic                   txf_empty, txf_full, rxf_empty, rxf_full;
  logic [$clog2(FIFO_DEPTH+1)-1:0] txf_count, rxf_count;

  // ---- state ----------------------------------------------------------------------------------------
  logic          running_q, step_pend_q, stalled_q, illegal_q;
  // host EXEC injection (model Engine.inject): the word waits in the instruction register (u_fetch.ir_q, which holds it
  // instead of following imem_q) until a tick that executes an instruction completes it; `inj_started_q` marks that it
  // has already run once (a stalling word is retried). exec_sel_d is the next value of exec_q: it steers the instruction register and its predecode, so no mux sits behind those flops.
  logic          exec_q, inj_started_q, exec_done, exec_acc, stalled_e, exec_sel_d;
  logic [DW-1:0] delay_left_q;
  logic [31:0]   x_q, y_q, isr_q, osr_q, x_n, y_n;
  logic [5:0]    isr_cnt_q, osr_cnt_q;
  logic [15:0]   tmr_q, matchv_q, matchm_q;
  logic [15:0]   out_q, oe_q, side_pins_q;
  logic          side_on_q;
  // config registers (host written, see the cfg_* write block)
  logic [15:0]   div_int_q, div_cfg_int_q;
  logic [7:0]    div_frac_q, div_cfg_frac_q;
  logic [AW-1:0] wrap_bottom_q, wrap_top_q;
  logic          wrap_en_q;
  logic [3:0]    in_base_q, jmp_pin_q, out_base_q, set_base_q, side_base_q;
  logic [4:0]    out_count_q, set_count_q, side_count_q;
  logic          in_shr_q, out_shr_q, autopush_q, autopull_q;
  logic [5:0]    push_thr_q, pull_thr_q;

  // ---- instruction decode -----------------------------------------------------------------------------
  logic [isa_pkg::ISA_OP_W-1:0] i_op;
  logic [DW-1:0]                i_delay;
  logic [isa_pkg::ISA_SIDE_W-1:0] i_side;
  logic [isa_pkg::F_JMP_COND_W-1:0] j_cond;
  logic [AW-1:0]                j_target;
  logic                         w_pol, w_to_en;
  logic [isa_pkg::F_WAIT_SRC_W-1:0] w_src;
  logic [isa_pkg::F_WAIT_IDX_W-1:0] w_idx;
  logic [AW-1:0]                w_alt;
  logic [isa_pkg::F_MOV_DST_W-1:0]  m_dst, m_src;
  logic [isa_pkg::F_MOV_OP_W-1:0]   m_op;
  logic                         q_clr, q_wait;
  logic [isa_pkg::F_SET_DST_W-1:0]  s_dst, r_dst;
  logic [15:0]                  s_imm, r_imm, a_imm;
  logic                         a_dst_y, a_use_reg;
  logic [isa_pkg::F_CFG_SEL_W-1:0]  c_sel;
  logic [isa_pkg::F_CFG_IMM_W-1:0]  c_imm;
  logic [AW-1:0]                t_base;
  logic [4:0]                   t_lo;
  logic [2:0]                   t_w;
  logic [isa_pkg::F_IN_SRC_W-1:0]  in_src;
  logic [isa_pkg::F_OUT_DST_W-1:0] out_dst;
  logic [4:0]                   io_cnt;
  logic                         pp_pull, pp_ife, pp_block;
  logic [isa_pkg::F_IRQ_IDX_W-1:0] q_idx;

  assign i_op     = f_instr[isa_pkg::ISA_OP_LSB+:isa_pkg::ISA_OP_W];
  assign i_delay  = f_instr[isa_pkg::ISA_DELAY_LSB+:DW];
  assign i_side   = f_instr[isa_pkg::ISA_SIDE_LSB+:isa_pkg::ISA_SIDE_W];
  assign j_cond   = f_instr[isa_pkg::F_JMP_COND_LSB+:isa_pkg::F_JMP_COND_W];
  assign j_target = f_instr[isa_pkg::F_JMP_TARGET_LSB+:AW];
  assign w_pol    = f_instr[isa_pkg::F_WAIT_POL_LSB];
  assign w_src    = f_instr[isa_pkg::F_WAIT_SRC_LSB+:isa_pkg::F_WAIT_SRC_W];
  assign w_idx    = f_instr[isa_pkg::F_WAIT_IDX_LSB+:isa_pkg::F_WAIT_IDX_W];
  assign w_to_en  = f_instr[isa_pkg::F_WAIT_TIMEOUT_EN_LSB];
  assign w_alt    = f_instr[isa_pkg::F_WAIT_ALT_LSB+:AW];
  assign m_dst    = f_instr[isa_pkg::F_MOV_DST_LSB+:isa_pkg::F_MOV_DST_W];
  assign m_op     = f_instr[isa_pkg::F_MOV_OP_LSB+:isa_pkg::F_MOV_OP_W];
  assign m_src    = f_instr[isa_pkg::F_MOV_SRC_LSB+:isa_pkg::F_MOV_SRC_W];
  assign q_clr    = f_instr[isa_pkg::F_IRQ_CLR_LSB];
  assign q_wait   = f_instr[isa_pkg::F_IRQ_WAIT_LSB];
  assign s_dst    = f_instr[isa_pkg::F_SET_DST_LSB+:isa_pkg::F_SET_DST_W];
  assign s_imm    = f_instr[isa_pkg::F_SET_IMM_LSB+:16];
  assign r_dst    = f_instr[isa_pkg::F_SETR_DST_LSB+:isa_pkg::F_SETR_DST_W];
  assign r_imm    = f_instr[isa_pkg::F_SETR_IMM_LSB+:16];
  assign a_dst_y  = f_instr[isa_pkg::F_ADD_DST_LSB];
  assign a_use_reg = f_instr[isa_pkg::F_ADD_USE_REG_LSB];
  assign a_imm    = f_instr[isa_pkg::F_ADD_IMM_LSB+:16];
  assign c_sel    = f_instr[isa_pkg::F_CFG_SEL_LSB+:isa_pkg::F_CFG_SEL_W];
  assign c_imm    = f_instr[isa_pkg::F_CFG_IMM_LSB+:isa_pkg::F_CFG_IMM_W];
  assign t_base   = f_instr[isa_pkg::F_JTAB_BASE_LSB+:AW];
  assign t_lo     = f_instr[isa_pkg::F_JTAB_LO_LSB+:5];
  assign t_w      = f_instr[isa_pkg::F_JTAB_WIDTH_LSB+:3];
  assign in_src   = f_instr[isa_pkg::F_IN_SRC_LSB+:isa_pkg::F_IN_SRC_W];
  assign out_dst  = f_instr[isa_pkg::F_OUT_DST_LSB+:isa_pkg::F_OUT_DST_W];
  assign io_cnt   = f_instr[isa_pkg::F_IN_COUNT_LSB+:isa_pkg::F_IN_COUNT_W];   // same field position for OUT
  assign pp_pull  = f_instr[isa_pkg::F_PUSHPULL_DIR_LSB];   // DIR_PULL = 1
  assign pp_ife   = f_instr[isa_pkg::F_PUSHPULL_IF_FULLEMPTY_LSB];
  assign pp_block = f_instr[isa_pkg::F_PUSHPULL_BLOCK_LSB];
  assign q_idx    = f_instr[isa_pkg::F_IRQ_IDX_LSB+:isa_pkg::F_IRQ_IDX_W];

  // ---- predecode (timing, 2026-12-17): every control term that depends only on the instruction word is computed
  // from the word that will be `f_instr` in the NEXT clk (the macro output or the EXEC word, exactly the fetch mux
  // one clk earlier) and registered, so the opcode bits no longer fan out through decode trees in the execute clk.
  // Same equations as before (isa.py check_reserved, plus opcodes above SETR: a reserved encoding runs as MOV Y,Y and
  // sets `illegal`). Timing note: the ops on the fetch path (JMP, WAIT alt, MOV PC, JTAB) depend only on their OWN
  // reserved-encoding term, never on the full `illegal` (which includes the CFG mask check).
  localparam int PDW = 38;
  function automatic logic [PDW-1:0] pd_fn(input logic [31:0] w);
    logic [isa_pkg::ISA_OP_W-1:0]        op;
    logic [isa_pkg::F_CFG_SEL_W-1:0]     cs;
    logic [isa_pkg::F_CFG_IMM_W-1:0]     ci, cm;
    logic [1:0]                          cop;
    logic                                bad, i_jmp, i_wait, i_mov, i_irq, qc, qw, i_crc;
    op  = w[isa_pkg::ISA_OP_LSB+:isa_pkg::ISA_OP_W];
    cs  = w[isa_pkg::F_CFG_SEL_LSB+:isa_pkg::F_CFG_SEL_W];
    ci  = w[isa_pkg::F_CFG_IMM_LSB+:isa_pkg::F_CFG_IMM_W];
    cop = w[isa_pkg::F_CRC_OP_LSB+:isa_pkg::F_CRC_OP_W];
    qc  = w[isa_pkg::F_IRQ_CLR_LSB];
    qw  = w[isa_pkg::F_IRQ_WAIT_LSB];
    case (cs)
      isa_pkg::CFGSEL_CODER_TX:   cm = isa_pkg::CFG_MASK_CODER_TX;
      isa_pkg::CFGSEL_CODER_RX:   cm = isa_pkg::CFG_MASK_CODER_RX;
      isa_pkg::CFGSEL_CRC_CTL:    cm = isa_pkg::CFG_MASK_CRC_CTL;
      isa_pkg::CFGSEL_RESYNC:     cm = isa_pkg::CFG_MASK_RESYNC;
      isa_pkg::CFGSEL_DIV_FRAC:   cm = isa_pkg::CFG_MASK_DIV_FRAC;
      isa_pkg::CFGSEL_LINE_FORCE: cm = isa_pkg::CFG_MASK_LINE_FORCE;
      default:                    cm = '0;
    endcase
    bad = (cs > isa_pkg::CFGSEL_LINE_FORCE) || ((ci & ~cm) != '0) ||
          ((cs == isa_pkg::CFGSEL_CODER_TX || cs == isa_pkg::CFGSEL_CODER_RX) &&
           ci[3:0] > 4'(isa_pkg::ISA_MAX_CODER_MODE));
    i_jmp  = op == isa_pkg::OP_JMP  && !(w[isa_pkg::F_JMP_COND_LSB+:isa_pkg::F_JMP_COND_W] > 5'(isa_pkg::ISA_MAX_COND));
    i_wait = op == isa_pkg::OP_WAIT &&
             !((w[isa_pkg::F_WAIT_SRC_LSB+:isa_pkg::F_WAIT_SRC_W] == isa_pkg::WAITSRC_EDGE &&
                w[isa_pkg::F_WAIT_IDX_LSB+:isa_pkg::F_WAIT_IDX_W] > 5'(isa_pkg::ISA_EDGE_IDX_MAX)) ||
               (w[isa_pkg::F_WAIT_SRC_LSB+:isa_pkg::F_WAIT_SRC_W] == isa_pkg::WAITSRC_IRQ &&
                w[isa_pkg::F_WAIT_IDX_LSB+:isa_pkg::F_WAIT_IDX_W] > 5'd7));
    i_mov  = op == isa_pkg::OP_MOV  && !(w[isa_pkg::F_MOV_OP_LSB+:isa_pkg::F_MOV_OP_W] == 2'd3);
    i_irq  = op == isa_pkg::OP_IRQ  && !(qc && qw);
    i_crc  = op == isa_pkg::OP_CRC;
    pd_fn[0]  = i_jmp;
    pd_fn[1]  = i_wait;
    pd_fn[2]  = i_mov;
    pd_fn[3]  = op == isa_pkg::OP_SET;
    pd_fn[4]  = op == isa_pkg::OP_SETR;
    pd_fn[5]  = op == isa_pkg::OP_JTAB;
    pd_fn[6]  = op >= isa_pkg::OP_ADD && op <= isa_pkg::OP_XOR;
    pd_fn[7]  = op == isa_pkg::OP_IN;
    pd_fn[8]  = op == isa_pkg::OP_OUT;
    pd_fn[9]  = op == isa_pkg::OP_PUSHPULL;
    pd_fn[10] = i_irq;
    pd_fn[11] = op == isa_pkg::OP_CFG && !bad;
    pd_fn[12] = i_crc;
    pd_fn[13] = i_crc && cop == isa_pkg::CRCOP_EMIT;
    pd_fn[14] = i_crc && cop == isa_pkg::CRCOP_RESET;
    pd_fn[15] = i_crc && cop == isa_pkg::CRCOP_ENABLE;
    pd_fn[16] = i_crc && cop == isa_pkg::CRCOP_DISABLE;
    pd_fn[17] = op == isa_pkg::OP_SUB;
    pd_fn[18] = op == isa_pkg::OP_AND;
    pd_fn[19] = op == isa_pkg::OP_OR;
    pd_fn[20] = op == isa_pkg::OP_XOR;
    // reserved: opcode above SETR, or a reserved field of JMP / WAIT / MOV / IRQ / CFG
    // stall-class flags and the operand count: one dedicated flop per consumer of the stall tree (timing: the stall
    // net fed every enable mux and the decode flags fanned out through 5 buffer levels before it)
    pd_fn[22] = op == isa_pkg::OP_PUSHPULL && !w[isa_pkg::F_PUSHPULL_DIR_LSB] && w[isa_pkg::F_PUSHPULL_BLOCK_LSB];
    pd_fn[23] = op == isa_pkg::OP_PUSHPULL && w[isa_pkg::F_PUSHPULL_DIR_LSB] && w[isa_pkg::F_PUSHPULL_BLOCK_LSB];
    pd_fn[24] = op == isa_pkg::OP_PUSHPULL && !w[isa_pkg::F_PUSHPULL_DIR_LSB] && w[isa_pkg::F_PUSHPULL_IF_FULLEMPTY_LSB];
    pd_fn[25] = op == isa_pkg::OP_PUSHPULL && w[isa_pkg::F_PUSHPULL_DIR_LSB] && w[isa_pkg::F_PUSHPULL_IF_FULLEMPTY_LSB];
    pd_fn[26] = i_irq && qw;
    pd_fn[27] = (i_crc && cop != isa_pkg::CRCOP_ENABLE) ||
                (i_jmp && (w[isa_pkg::F_JMP_COND_LSB+:isa_pkg::F_JMP_COND_W] == isa_pkg::COND_CRC_OK ||
                           w[isa_pkg::F_JMP_COND_LSB+:isa_pkg::F_JMP_COND_W] == isa_pkg::COND_NOT_CRC_OK)) ||
                (op == isa_pkg::OP_IN && w[isa_pkg::F_IN_SRC_LSB+:isa_pkg::F_IN_SRC_W] == isa_pkg::INSRC_CRC) ||
                (op == isa_pkg::OP_CFG && !bad && cs == isa_pkg::CFGSEL_CRC_CTL);
    pd_fn[28] = op == isa_pkg::OP_OUT && w[isa_pkg::F_OUT_DST_LSB+:isa_pkg::F_OUT_DST_W] == isa_pkg::OUTDST_LINE;
    pd_fn[29] = op == isa_pkg::OP_IN && w[isa_pkg::F_IN_SRC_LSB+:isa_pkg::F_IN_SRC_W] == isa_pkg::INSRC_LINE;
    pd_fn[30] = i_wait && !w[isa_pkg::F_WAIT_TIMEOUT_EN_LSB];
    pd_fn[31] = i_wait && w[isa_pkg::F_WAIT_TIMEOUT_EN_LSB];
    pd_fn[37:32] = {w[isa_pkg::F_IN_COUNT_LSB+:isa_pkg::F_IN_COUNT_W] == 5'd0, w[isa_pkg::F_IN_COUNT_LSB+:isa_pkg::F_IN_COUNT_W]};
    pd_fn[21] = (op > isa_pkg::OP_SETR) ||
                (op == isa_pkg::OP_JMP  && !i_jmp)  || (op == isa_pkg::OP_WAIT && !i_wait) ||
                (op == isa_pkg::OP_MOV  && !i_mov)  || (op == isa_pkg::OP_IRQ  && !i_irq)  ||
                (op == isa_pkg::OP_CFG  && bad);
  endfunction

  // pd_q is the predecode of next clk's `f_instr`: the macro word, or the EXEC word while an injection is active.
  // It follows fetch.ir_q step by step: the same select, hold and load, so pd_q == pd_fn(ir_q) in every clk.
  logic [PDW-1:0] pd_q, pd_d, pd_imem, pd_exh;
  assign pd_imem = pd_fn(imem_q);
  assign pd_exh  = pd_fn(host_exec_word);
  assign pd_d    = exec_sel_d ? (exec_acc ? pd_exh : pd_q) : pd_imem;
  // consistency probe for the formal invariant (formal/f_pair.sv): pd_q is the predecode of the current word; unused in
  // synthesis
  wire [PDW-1:0] pd_chk      = pd_fn(f_instr);
  wire unused_pd = &{1'b0, pd_chk, w_idx[4], c_imm[13:12], io_cnt};
  always_ff @(posedge clk) begin
    pd_q <= pd_d;
  end

  logic illegal, ok;
  logic is_jmp, is_wait, is_mov, is_set, is_setr, is_jtab, is_alu, is_in, is_out, is_pp, is_irq;
  logic is_cfg, is_crc, is_emit, is_crc_rst, is_crc_ena, is_crc_dis, alu_sub, alu_and, alu_or, alu_xor;
  assign is_jmp  = pd_q[0];
  assign is_wait = pd_q[1];
  assign is_mov  = pd_q[2];
  assign is_set  = pd_q[3];
  assign is_setr = pd_q[4];
  assign is_jtab = pd_q[5];
  assign is_alu  = pd_q[6];
  assign is_in   = pd_q[7];
  assign is_out  = pd_q[8];
  assign is_pp   = pd_q[9];
  assign is_irq  = pd_q[10];
  assign is_cfg  = pd_q[11];
  assign is_crc  = pd_q[12];
  assign is_emit = pd_q[13];
  assign is_crc_rst = pd_q[14];
  assign is_crc_ena = pd_q[15];
  assign is_crc_dis = pd_q[16];
  assign alu_sub = pd_q[17];
  assign alu_and = pd_q[18];
  assign alu_or  = pd_q[19];
  assign alu_xor = pd_q[20];
  assign illegal = pd_q[21];
  // stall-class flags (see pd_fn) and kept copies of IN / OUT / EMIT for the stall tree only
  logic ps_pushb, ps_pullb, ps_ife_push, ps_ife_pull, ps_irqw, ps_obs, ps_out_line, ps_in_line, ps_wait_nto, ps_wait_to;
  logic [2:0] ps_dup;
  assign ps_pushb = pd_q[22];  assign ps_pullb = pd_q[23];  assign ps_ife_push = pd_q[24];  assign ps_ife_pull = pd_q[25];
  assign ps_irqw = pd_q[26];   assign ps_obs = pd_q[27];    assign ps_out_line = pd_q[28];  assign ps_in_line = pd_q[29];
  assign ps_wait_nto = pd_q[30];  assign ps_wait_to = pd_q[31];
  sel_dup u_ps_in   (.clk(clk), .d(pd_d[7]),  .q(ps_dup[0]));
  sel_dup u_ps_out  (.clk(clk), .d(pd_d[8]),  .q(ps_dup[1]));
  sel_dup u_ps_emit (.clk(clk), .d(pd_d[13]), .q(ps_dup[2]));
  assign ok      = ~illegal;
  logic [1:0] crc_op;
  assign crc_op  = f_instr[isa_pkg::F_CRC_OP_LSB+:isa_pkg::F_CRC_OP_W];
  wire unused_pd2 = &{1'b0, pp_block, is_crc, crc_op};

  // ---- tick, stall, side-set ---------------------------------------------------------------------------
  logic go, execute, stall_nw, stall_now, adv, adv_nw, side_apply, fetch_ok;
  assign go      = running_q ? tick : ((step_pend_q || exec_q) && fetch_ok);   // halted: step/EXEC tick on every allowed clk
  // dl_zero_q == (delay_left_q == 0), registered from the next value (timing: `execute` fed every enable mux)
  logic dl_zero_q;
  assign execute = go && dl_zero_q;
  assign adv     = execute && !stall_now;
  // `adv` without the WAIT stall, for enables gated by the class flag of any op other than WAIT: wait_stall is 0 there,
  // so adv_nw && is_X == adv && is_X. It cuts the false path pin mux -> wait_stall -> adv -> datapath of another op.
  assign adv_nw  = execute && !stall_nw;
  // the first execution of an injected word starts with `stalled` cleared (the interrupted instruction restarts later)
  assign stalled_e  = stalled_q && !(exec_q && !inj_started_q);
  assign side_apply = execute && (side_count_q != 5'd0) && !stalled_e;
  assign exec_done  = adv && exec_q;

  // ---- implemented-ops boundary (fix round 1) ----------------------------------------------------------
  // A legal op, JMP condition or WAIT source that this RTL does not implement yet acts as a NOP. In simulation
  // that is a hard failure: the sticky `unimpl_q` (read by polyglot_dbg, checked by the lockstep harness) and a
  // $error. The implemented sets are generated (isa_pkg ISA_IMPL_*, from gen_hw.py), and a test pins the fuzz
  // op/cond set to them.
  logic unimpl_now;
  assign unimpl_now = ok && (!isa_pkg::ISA_IMPL_OPS[i_op] ||
                             (i_op == isa_pkg::OP_JMP && !isa_pkg::ISA_IMPL_CONDS[j_cond]) ||
                             (i_op == isa_pkg::OP_WAIT && !isa_pkg::ISA_IMPL_WAIT_SRCS[5'(w_src)]) ||
                             (i_op == isa_pkg::OP_IN && !isa_pkg::ISA_IMPL_IN_SRCS[5'(in_src)]) ||
                             (i_op == isa_pkg::OP_OUT && !isa_pkg::ISA_IMPL_OUT_DSTS[5'(out_dst)]));
`ifdef POLYGLOT_SIM
  // `armed_q` is 0 from time zero (initial) and set by the first clear: the lockstep process re-randomizes every
  // flop and then resets, so before that first clear the engine state, and with it `execute`, is garbage and
  // must not count.
  logic unimpl_q;
  /* verilator lint_off PROCASSINIT */
  logic armed_q = 1'b0;
  /* verilator lint_on PROCASSINIT */
  always_ff @(posedge clk) begin
    if (clear) begin
      armed_q  <= 1'b1;
      unimpl_q <= 1'b0;
    end else if (armed_q && execute && unimpl_now) begin
      unimpl_q <= 1'b1;
`ifndef YOSYS   // yosys cannot elaborate a procedural $error; the sticky bit above is what the harness reads
      $error("engine: legal but unimplemented op/cond executed (op %0d cond %0d wait src %0d)", i_op, j_cond, w_src);
`endif
    end
  end
`endif

  // ---- JMP condition and WAIT ---------------------------------------------------------------------------
  logic        pin_j, m_hit, cond_t, jmp_taken;
  logic [15:0] m_win;
  assign pin_j = pins_in[jmp_pin_q];
  // MATCH looks at the newest 16 ISR bits (docs/isa.md Cond 10)
  assign m_win = in_shr_q ? isr_q[31:16] : isr_q[15:0];
  assign m_hit = (m_win & matchm_q) == matchv_q;
  always_comb begin
    case (j_cond)
      isa_pkg::COND_ALWAYS:    cond_t = 1'b1;
      isa_pkg::COND_NOT_X:     cond_t = x_q == '0;
      isa_pkg::COND_X_DEC:     cond_t = x_q != '0;
      isa_pkg::COND_NOT_Y:     cond_t = y_q == '0;
      isa_pkg::COND_Y_DEC:     cond_t = y_q != '0;
      isa_pkg::COND_X_NE_Y:    cond_t = x_q != y_q;
      isa_pkg::COND_PIN:       cond_t = pin_j;
      isa_pkg::COND_NOT_PIN:   cond_t = !pin_j;
      isa_pkg::COND_MATCH:     cond_t = m_hit;
      isa_pkg::COND_NOT_MATCH: cond_t = !m_hit;
      isa_pkg::COND_TMR_Z:     cond_t = tmr_q == '0;
      isa_pkg::COND_OSRE:      cond_t = osre;
      isa_pkg::COND_ISRF:      cond_t = isrf;
      isa_pkg::COND_CRC_OK:        cond_t = crc_ok_w;
      isa_pkg::COND_NOT_CRC_OK:    cond_t = !crc_ok_w;
      isa_pkg::COND_RX_BOTH_LOW:   cond_t = both_low_w;
      isa_pkg::COND_STUFF_ERR:     cond_t = stuff_err_w;
      isa_pkg::COND_IRQ_SET:       cond_t = irq_in != 8'h00;
      isa_pkg::COND_LTX_EMPTY:     cond_t = ltx_empty_w;
      isa_pkg::COND_LRX_AVAIL:     cond_t = rx_cnt_w != 6'd0;
      isa_pkg::COND_NOT_LTX_EMPTY: cond_t = !ltx_empty_w;
      default:                 cond_t = 1'b0;
    endcase
  end
  assign jmp_taken = is_jmp && cond_t;

  logic w_impl, w_lvl, w_met, w_to, wait_alt, w_irq, wait_stall;
  assign w_irq    = w_src == isa_pkg::WAITSRC_IRQ;
  assign w_impl   = is_wait;
  // WAIT EDGE: idx 0 any edge, 1 rising, 2 falling, against the in_base sample of the previous tick
  logic w_edge_lvl;
  assign w_edge_lvl = (w_idx[1:0] == 2'd0) ? (cur_in != prev_in_q) : (w_idx[1:0] == 2'd1) ? (cur_in && !prev_in_q) :
                      (!cur_in && prev_in_q);
  assign w_lvl    = w_irq ? irq_in[w_idx[2:0]] : (w_src == isa_pkg::WAITSRC_EDGE) ? w_edge_lvl :
                    (w_src == isa_pkg::WAITSRC_PIN) ? pins_in[4'(in_base_q + w_idx[3:0])] : pins_in[w_idx[3:0]];
  assign w_met    = w_lvl == w_pol;
  assign w_to     = w_to_en && tmr_q == '0;
  assign wait_stall = !w_met && (ps_wait_nto || (ps_wait_to && tmr_q != '0));
  assign wait_alt   = w_impl && !w_met && w_to;

  // ---- ISR/OSR/FIFO terms that depend on flops only (they settle while the IMEM macro is still answering) ----
  // IN autopush fires when isr_cnt + n >= push_thr, i.e. n >= need (need = push_thr - isr_cnt, a flop-only value)
  logic [6:0] need_push;
  logic       need_le0, pull_now, ap_fire, pp_skip;
  logic [5:0] n6;
  assign need_push = {1'b0, push_thr_q} - {1'b0, isr_cnt_q};
  assign need_le0  = need_push[6] || need_push[5:0] == 6'd0;
  assign isrf      = isr_cnt_q >= push_thr_q;
  assign osre      = osr_cnt_q >= pull_thr_q;
  assign pull_now  = autopull_q && osre;                    // OUT takes a fresh word from the TX FIFO first
  assign n6        = pd_q[37:32];
  // timing: per-consumer kept copies of the registered operand count (same d as pd_q[37:32]; equal by construction,
  // proven by f_pair): n6 itself feeds the stall/autopush group, the others split the fanout
  logic [5:0] n6_dat, n6_ltx, n6_rx, n6_cp;
  for (genvar i = 0; i < 6; i++) begin : g_n6
    sel_dup u_dat (.clk(clk), .d(pd_d[32+i]), .q(n6_dat[i]));
    sel_dup u_ltx (.clk(clk), .d(pd_d[32+i]), .q(n6_ltx[i]));
    sel_dup u_rx  (.clk(clk), .d(pd_d[32+i]), .q(n6_rx[i]));
    sel_dup u_cp  (.clk(clk), .d(pd_d[32+i]), .q(n6_cp[i]));
  end                           // IN/OUT count (0 means 32), predecoded
  assign ap_fire   = autopush_q && (need_le0 || n6 >= need_push[5:0]);
  assign pp_skip   = pp_ife && (pp_pull ? !osre : !isrf);   // IfFull / IfEmpty: below the threshold, a no-op

  logic in_stall, out_stall, push_stall, pull_stall, irq_stall;
  assign in_stall   = ps_dup[0] && ap_fire && rxf_full;
  assign out_stall  = ps_dup[1] && pull_now && txf_empty;
  assign push_stall = ps_pushb && !(ps_ife_push && !isrf) && rxf_full;
  assign pull_stall = ps_pullb && !(ps_ife_pull && !osre) && txf_empty;
  assign irq_stall  = ps_irqw && (!stalled_e || irq_in[q_idx]);   // first tick sets the flag, then waits
  // LINE / CRC stalls. The CRC bank absorbs the bits of an OUT LINE one per clk after the instruction (`cp_cnt_q`
  // bits pending); an op that reads or retargets the CRC (CRC RESET/DISABLE/EMIT, JMP CRC_OK, IN CRC, CFG CRC_CTL)
  // waits until they are absorbed. That is exact whenever the next such op is at least n clks after OUT LINE n.
  logic obs_hit, obs_stall, out_line_stall, emit_stall, in_line_stall;
  assign obs_hit = ps_obs;   // CRC RESET/DISABLE/EMIT, JMP CRC_OK, IN CRC, CFG CRC_CTL (predecoded)
  assign obs_stall      = obs_hit && cp_cnt_q != 6'd0;
  // timing: the room left in the TX buffer comes from flops (early), only `n6` is late, so one comparator
  logic [5:0] ltx_room;
  logic       emit_over;
  assign ltx_room       = 6'd32 - ltx_cnt_w;
  assign emit_over      = crc_width_w > ltx_room;
  // timing (presta cc4c1d8, post-layout): 173 of the top 200 paths ran n6 -> compare -> stall -> adv -> pc/imem/line
  // enables. The three compares are registered from next-state values (predecode `pd_d`, the line buffers' next
  // counts, the next CRC width), already folded with their op-class flag, so each is one flop and `stall_now` is an OR
  // of flops. Exact: every operand's next value is what its flop takes at the same edge. The `*_chk` wires are the
  // live compares; simulation and formal (f_pair) require flop == live compare in every clk.
  logic oln_q, iln_q, emq_q;
  wire [5:0] n6_nx = pd_d[37:32];
  always_ff @(posedge clk) begin
    oln_q <= pd_d[28] && n6_nx > (6'd32 - ltx_cnt_nx_w);
    iln_q <= pd_d[29] && rx_cnt_nx_w < n6_nx;
    emq_q <= pd_d[13] && crc_width_s > (6'd32 - ltx_cnt_nx_w);
  end
  wire oln_chk = ps_out_line && n6 > ltx_room;
  wire iln_chk = ps_in_line && rx_cnt_w < n6;
  wire emq_chk = ps_dup[2] && emit_over;
  assign out_line_stall = oln_q;
  assign emit_stall     = emq_q;
  assign in_line_stall  = iln_q;
  wire unused_chk = &{1'b0, oln_chk, iln_chk, emq_chk};
`ifdef POLYGLOT_SIM
`ifndef YOSYS
  always_ff @(posedge clk) begin
    if (armed_q && !clear && (oln_q != oln_chk || iln_q != iln_chk || emq_q != emq_chk))
      $error("engine: registered stall compare differs from the live compare (out %0d/%0d in %0d/%0d emit %0d/%0d)",
             oln_q, oln_chk, iln_q, iln_chk, emq_q, emq_chk);
  end
`endif
`endif
  assign stall_nw   = in_stall || out_stall || push_stall || pull_stall || irq_stall || obs_stall ||
                      out_line_stall || emit_stall || in_line_stall;
  assign stall_now  = wait_stall || stall_nw;

  // ---- data path: shifter (JTAB, MOV REV, MOV src PINS), MOV, ALU --------------------------------------
  logic [15:0] oe_eff;
  logic [15:0] smask, side_bits, wr_bits, wr_mask;
  logic [31:0] mov_raw, mov_pre, mov_val, sh_v, sh_fill, sh_y, sh_lo;
  logic [5:0]  sh_amt;
  logic        mov_via_sh;
  logic [AW-1:0] jt_addr;
  logic [7:0]  jt_mask;

  // IN source select: the IN src codes 0..5 equal the MovReg codes, so IN shares the MOV source mux
  logic [2:0] r_sel;
  assign r_sel = is_in ? in_src : m_src;

  // MOV src PINDIRS reads the effective OE: side-set already applied by this very instruction
  assign oe_eff = oe_q | ((side_on_q || side_apply) ? smask : 16'h0000);
  always_comb begin
    case (r_sel)
      isa_pkg::MOVREG_PINS:    mov_raw = {pins_in, pins_in};   // bit k = pin (in_base + k) mod 16, via the shifter
      isa_pkg::MOVREG_X:       mov_raw = x_q;
      isa_pkg::MOVREG_Y:       mov_raw = y_q;
      isa_pkg::MOVREG_NULL:    mov_raw = '0;
      isa_pkg::MOVREG_ISR:     mov_raw = isr_q;
      isa_pkg::MOVREG_OSR:     mov_raw = osr_q;
      isa_pkg::MOVREG_PINDIRS: mov_raw = is_in ? rx_buf_w : {16'h0000, oe_eff};   // IN src 6 = LINE
      default:                 mov_raw = is_in ? crc_val_w : {{(32-AW){1'b0}}, f_pc};   // IN src 7 = CRC; MOV: PC
    endcase
  end
  assign mov_via_sh = (m_src == isa_pkg::MOVREG_PINS) || (m_op == isa_pkg::MOVOP_REV);
  // The shared shifter. The shifter inputs are selected by the opcode bits alone (JTAB outermost: it is on the
  // fetch path). Users: JTAB (v = ISR, amt = lo), MOV (REV, src PINS gather), IN (v = ISR, amt = n; shift right:
  // fill = source, so ISR' = {src, ISR} >> n; shift left: reversed ISR << n, the source bits are OR'd in below),
  // OUT (v = OSR as autopull leaves it; shift right: OSR >> n; shift left: fill = OSR as well, which is a rotate
  // left by n: the top n bits come around to the bottom and the rest is the new OSR).
  logic        in_left, out_left, rev_io;
  logic [31:0] osr_s, in_val, in_val_rev, therm, isr_new, osr_new, out_val, rot_dbl;
  logic [15:0] rot_y;
  logic [6:0]  isr_sum, osr_sum;
  logic [5:0]  isr_cnt_new, osr_cnt_new;
  assign in_left  = is_in && !in_shr_q;
  assign out_left = is_out && !out_shr_q;
  assign rev_io   = in_left || out_left;
  assign osr_s    = pull_now ? txf_dout : osr_q;
  // low n bits set (n = io_cnt, 0 means 32): one compare per bit, not a shifted-one minus one (a 32-stage borrow chain)
  for (genvar k = 0; k < 32; k++) begin : g_therm
    if (k == 31) begin : g_top   // io_cnt (5 bits) is never above 31
      assign therm[k] = (io_cnt == 5'd0);
    end else begin : g_low
      assign therm[k] = (io_cnt == 5'd0) || (io_cnt > 5'(k));
    end
  end
  assign in_val   = (in_src == isa_pkg::INSRC_PINS) ? {rot_y, rot_y} : mov_raw;
  for (genvar k = 0; k < 32; k++) begin : g_inrev
    assign in_val_rev[k] = in_val[31-k];
  end
  // IN LINE, shift left: the n oldest bits go in with the oldest at the top of the group, so the funnel's fill is the
  // bit-reversed RX buffer (the shifter's reversed domain turns that into `ISR << n | rev_n(bits)`, no OR needed)
  logic in_is_line;
  assign in_is_line = in_src == isa_pkg::INSRC_LINE;
  // CRC EMIT: width bits, bit 0 first when the bank has refin (value as is), else MSB first: reverse_w(value), which
  // is the same funnel with the input reversed and a right shift by 32 - width
  assign sh_v    = is_jtab ? isr_q : is_emit ? crc_val_w : is_in ? isr_q : is_out ? osr_s : mov_raw;
  assign sh_fill = is_jtab ? 32'h0 : is_emit ? 32'h0 : is_in ? (in_shr_q ? in_val : (in_is_line ? in_val_rev : 32'h0)) :
                   is_out ? (out_shr_q ? 32'h0 : osr_s) : {pins_in, pins_in};
  assign sh_amt  = is_jtab ? {1'b0, t_lo} : is_emit ? (crc_refin_w ? 6'd0 : 6'd32 - crc_width_w) :
                   (is_in || is_out) ? n6_dat : (m_src == isa_pkg::MOVREG_PINS) ? {2'b00, in_base_q} : 6'd0;

  rot16 u_rot (.pins(pins_in), .base(in_base_q), .y(rot_y));
  shifter #(.W(32)) u_shift (
      .v(sh_v), .fill(sh_fill), .amt(sh_amt), .rev_in(rev_io || (is_emit && !crc_refin_w)),
      .rev_out(rev_io || (!is_in && !is_out && !is_emit && m_op == isa_pkg::MOVOP_REV)), .y(sh_y), .lo(sh_lo));

  assign isr_new  = in_shr_q ? sh_y : (sh_y | (in_is_line ? 32'h0 : (in_val & therm)));
  assign osr_new  = out_shr_q ? sh_y : (sh_y & ~therm);
  assign out_val  = (out_shr_q ? osr_s : sh_y) & therm;
  assign isr_sum  = {1'b0, isr_cnt_q} + {1'b0, n6_dat};
  assign osr_sum  = {1'b0, pull_now ? 6'd0 : osr_cnt_q} + {1'b0, n6_dat};
  assign isr_cnt_new = (isr_sum > 7'd32) ? 6'd32 : isr_sum[5:0];
  assign osr_cnt_new = (osr_sum > 7'd32) ? 6'd32 : osr_sum[5:0];
  assign rot_dbl = '0;

  assign mov_pre = mov_via_sh ? sh_y : mov_raw;
  assign mov_val = (m_op == isa_pkg::MOVOP_INV) ? ~mov_pre : mov_pre;

  // JTAB: pc = (base + ISR[lo+width-1:lo]) mod 256, width 0 means 8
  assign jt_mask = (t_w == 3'd0) ? 8'hFF : ((8'd1 << t_w) - 8'd1);
  assign jt_addr = t_base + (sh_lo[7:0] & jt_mask);   // the shifter result before the reverse mux

  logic [31:0] alu_a, alu_b, alu_sum, alu_r;
  assign alu_a   = a_dst_y ? y_q : x_q;
  assign alu_b   = a_use_reg ? (a_dst_y ? x_q : y_q) : {16'h0000, a_imm};
  alu_add #(.W(32)) u_alu_add (.a(alu_a), .b(alu_sub ? ~alu_b : alu_b), .cin(alu_sub), .sum(alu_sum));
  always_comb begin
    if (alu_and)      alu_r = alu_a & alu_b;
    else if (alu_or)  alu_r = alu_a | alu_b;
    else if (alu_xor) alu_r = alu_a ^ alu_b;
    else              alu_r = alu_sum;   // ADD, SUB
  end

  // ---- pins: OUT/SET/MOV writes and side-set ------------------------------------------------------------
  logic        wr_pins, wr_dirs;
  logic [15:0] wr_val;
  logic [3:0]  wr_base;
  logic [4:0]  wr_n;
  assign wr_pins = (execute && ((is_set && s_dst == isa_pkg::SETDST_PINS) || (is_mov && m_dst == isa_pkg::MOVREG_PINS))) ||
                   (adv_nw && is_out && out_dst == isa_pkg::OUTDST_PINS);
  assign wr_dirs = (execute && ((is_set && s_dst == isa_pkg::SETDST_PINDIRS) || (is_mov && m_dst == isa_pkg::MOVREG_PINDIRS))) ||
                   (adv_nw && is_out && out_dst == isa_pkg::OUTDST_PINDIRS);
  assign wr_val  = is_set ? s_imm : is_out ? out_val[15:0] : mov_val[15:0];   // OUT and MOV share out_base/out_count
  assign wr_base = is_set ? set_base_q : out_base_q;
  assign wr_n    = is_set ? set_count_q : out_count_q;

  pin_spread u_wr (.val(wr_val), .base(wr_base), .n(wr_n), .bits(wr_bits), .mask(wr_mask));
  pin_spread u_side (.val({12'h000, i_side}), .base(side_base_q), .n(side_count_q), .bits(side_bits), .mask(smask));

  // line > side > OUT/SET; side-set pins always have OE forced to 1. The line TX drives out_base (p) and, in diff mode,
  // out_base+1 (n) with OE forced to 1 while line_tx_en, except while a line force with release_oe holds them Hi-Z.
  function automatic logic [15:0] line_oh(input logic [3:0] base);
    line_oh = 16'd1 << base;
  endfunction
  function automatic logic [15:0] line_mask(input logic en, input logic diff, input logic [3:0] base);
    logic [15:0] oh;
    oh = line_oh(base);
    line_mask = en ? (oh | (diff ? {oh[14:0], oh[15]} : 16'h0000)) : 16'h0000;
  endfunction
  function automatic logic [15:0] line_val(input logic en, input logic diff, input logic [3:0] base, input logic p,
                                           input logic n);
    logic [15:0] oh;
    oh = line_oh(base);
    line_val = en ? ((p ? oh : 16'h0000) | ((diff && n) ? {oh[14:0], oh[15]} : 16'h0000)) : 16'h0000;
  endfunction
  logic [15:0] lm_cur, lv_cur, pins_pre, oe_pre;
  assign lm_cur   = line_mask(ltx_en_q, line_diff_w, out_base_q);
  assign lv_cur   = line_val(ltx_en_q, line_diff_w, out_base_q, ltx_p_w, ltx_n_w);
  assign pins_pre = (out_q & ~smask) | (side_on_q ? side_pins_q : 16'h0000);
  assign oe_pre   = oe_q | (side_on_q ? smask : 16'h0000);
  // `pins_out`/`pins_oe` are the debug view of the engine's own pins: only the simulation reads them, the chip routes
  // `chip_out`/`chip_oe`. Tied off otherwise, so the area report does not count a second copy of the pin merge.
`ifdef POLYGLOT_SIM
  assign pins_out = (pins_pre & ~lm_cur) | lv_cur;
  assign pins_oe  = ltx_rel_w ? (oe_pre & ~lm_cur) : (oe_pre | lm_cur);
`else
  assign pins_out = 16'h0000;
  assign pins_oe  = 16'h0000;
  wire unused_pins_dbg = &{1'b0, pins_pre, oe_pre, lm_cur, lv_cur};
`endif

  // Chip-visible outputs. The model's Chip.step merges the pins BEFORE it applies the host ops of the clk, so a
  // host PIN_SIDE write that changes the side-set mask shows on the chip outputs one clk later than on the
  // engine's own pins (`pins_out`/`pins_oe`, the debug view). `smask_sh_q` is the side-set mask one clk ago.
  // TODO(Phase 3): the same one-clk shadow is needed for the line port's out_base/out_count if the model keeps
  // that merge order for them.
  logic [15:0] smask_sh_q;
  always_ff @(posedge clk) begin
    if (clear) smask_sh_q <= '0;
    else       smask_sh_q <= smask;
  end
  // The line part is shadowed the same way, but only in the clk after a host op that changes it (a LINE rebuild or a
  // PIN_OUT write): tick-driven changes of the line state are visible at once, like in the model's merge.
  logic        hc_q, lsh_en_q, lsh_diff_q, lsh_p_q, lsh_n_q, lsh_rel_q;
  logic [3:0]  lsh_base_q;
  logic [15:0] c_lm, c_lv, c_pre, c_oe_pre;
  logic        c_rel;
  // select the six line inputs first, then decode once (not two decodes and a 16-bit mux)
  logic       cs_en, cs_diff, cs_p, cs_n;
  logic [3:0] cs_base;
  assign cs_en    = hc_q ? lsh_en_q   : ltx_en_q;
  assign cs_diff  = hc_q ? lsh_diff_q : line_diff_w;
  assign cs_p     = hc_q ? lsh_p_q    : ltx_p_w;
  assign cs_n     = hc_q ? lsh_n_q    : ltx_n_w;
  assign cs_base  = hc_q ? lsh_base_q : out_base_q;
  assign c_lm     = line_mask(cs_en, cs_diff, cs_base);
  assign c_lv     = line_val(cs_en, cs_diff, cs_base, cs_p, cs_n);
  assign c_rel    = hc_q ? lsh_rel_q : ltx_rel_w;
  assign c_pre    = (out_q & ~smask_sh_q) | (side_on_q ? side_pins_q : 16'h0000);
  assign c_oe_pre = oe_q | (side_on_q ? smask_sh_q : 16'h0000);
  assign chip_out = (c_pre & ~c_lm) | c_lv;
  assign chip_oe  = c_rel ? (c_oe_pre & ~c_lm) : (c_oe_pre | c_lm);

  // ---- host config writes (accepted only while halted and valid, like regmap._e_write) --------------------
  logic running_n, cfg_ok, cfg_valid, div_wr_chg, flags_w1c;
  logic [15:0] cw_div_int;
  logic [7:0]  cw_div_frac;
  assign cw_div_int  = cfg_wdata[isa_pkg::REG_E_DIV_DIV_INT_LSB+:16];
  assign cw_div_frac = cfg_wdata[isa_pkg::REG_E_DIV_DIV_FRAC_LSB+:8];
  always_comb begin
    cfg_valid = 1'b1;
    case (cfg_addr)
      isa_pkg::REG_E_PIN_OUT_OFF:
        cfg_valid = cfg_wdata[isa_pkg::REG_E_PIN_OUT_OUT_COUNT_LSB+:5] <= 5'd16;
      isa_pkg::REG_E_PIN_SET_OFF:
        cfg_valid = cfg_wdata[isa_pkg::REG_E_PIN_SET_SET_COUNT_LSB+:5] <= 5'd16;
      isa_pkg::REG_E_PIN_SIDE_OFF:
        cfg_valid = cfg_wdata[isa_pkg::REG_E_PIN_SIDE_SIDE_COUNT_LSB+:5] <= 5'd16;
      isa_pkg::REG_E_SHIFT_OFF:
        cfg_valid = cfg_wdata[isa_pkg::REG_E_SHIFT_PUSH_THRESH_LSB+:6] != 6'd0 &&
                    cfg_wdata[isa_pkg::REG_E_SHIFT_PUSH_THRESH_LSB+:6] <= 6'd32 &&
                    cfg_wdata[isa_pkg::REG_E_SHIFT_PULL_THRESH_LSB+:6] != 6'd0 &&
                    cfg_wdata[isa_pkg::REG_E_SHIFT_PULL_THRESH_LSB+:6] <= 6'd32;
      default: cfg_valid = 1'b1;
    endcase
  end
  // host ctrl order (Chip._apply_host): config writes, then restart, run, halt (wins over run), step (only if
  // halted after that). A refused write (running engine or invalid value) raises cfg_err, which the chip
  // latches into the sticky wr_err.
  assign cfg_ok     = cfg_we && !running_q && cfg_valid;
  // FLAGS (write-1-to-clear, bits FLAG_BITS) is accepted while the engine runs and never refused
  assign flags_w1c  = cfg_we && cfg_addr == isa_pkg::REG_E_FLAGS_OFF;
  assign cfg_err    = cfg_we && !flags_w1c && (running_q || !cfg_valid);
  assign running_n  = host_halt ? 1'b0 : host_run ? 1'b1 : running_q;
  // a DIV write that differs from the shadow (the model's EngineConfig) re-creates the divider: live period
  // from the write, acc back to 0
  assign div_wr_chg = cfg_ok && cfg_addr == isa_pkg::REG_E_DIV_OFF &&
                      (cw_div_frac != div_cfg_frac_q || cw_div_int != div_cfg_int_q);

  // ---- next-state of X and Y ---------------------------------------------------------------------------
  always_comb begin
    x_n = x_q;
    y_n = y_q;
    if (execute) begin
      if (is_set && s_dst == isa_pkg::SETDST_X)                    x_n = {16'h0000, s_imm};
      else if (is_mov && m_dst == isa_pkg::MOVREG_X)               x_n = mov_val;
      else if (is_alu && !a_dst_y)                                 x_n = alu_r;
      else if (is_jmp && j_cond == isa_pkg::COND_X_DEC)            x_n = x_q - 32'd1;
      else if (adv_nw && is_out && out_dst == isa_pkg::OUTDST_X)      x_n = out_val;
      if (is_set && s_dst == isa_pkg::SETDST_Y)                    y_n = {16'h0000, s_imm};
      else if (is_mov && m_dst == isa_pkg::MOVREG_Y)               y_n = mov_val;
      else if (is_alu && a_dst_y)                                  y_n = alu_r;
      else if (is_jmp && j_cond == isa_pkg::COND_Y_DEC)            y_n = y_q - 32'd1;
      else if (adv_nw && is_out && out_dst == isa_pkg::OUTDST_Y)      y_n = out_val;
    end
  end

  logic setr_tmr;
  assign setr_tmr = execute && is_setr && r_dst == isa_pkg::SETRDST_TMR;

  always_ff @(posedge clk) begin
    if (clear) begin
      running_q     <= 1'b0;
      step_pend_q   <= 1'b0;
      stalled_q     <= 1'b0;
      illegal_q     <= 1'b0;
      ovf_q         <= 1'b0;
      irq_set_q     <= '0;
      irq_clr_q     <= '0;
      delay_left_q  <= '0;
      dl_zero_q     <= 1'b1;
      x_q           <= '0;
      y_q           <= '0;
      isr_q         <= '0;
      osr_q         <= '0;
      isr_cnt_q     <= '0;
      osr_cnt_q     <= OSR_EMPTY_CNT[5:0];
      tmr_q         <= '0;
      matchv_q      <= '0;
      matchm_q      <= '0;
      out_q         <= '0;
      oe_q          <= '0;
      side_pins_q   <= '0;
      side_on_q     <= 1'b0;
      div_int_q     <= RST_DIV_INT;
      div_frac_q    <= RST_DIV_FRAC;
      div_cfg_int_q <= RST_DIV_INT;
      div_cfg_frac_q <= RST_DIV_FRAC;
      wrap_bottom_q <= isa_pkg::REG_E_WRAP_RST[isa_pkg::REG_E_WRAP_WRAP_BOTTOM_LSB+:AW];
      wrap_top_q    <= isa_pkg::REG_E_WRAP_RST[isa_pkg::REG_E_WRAP_WRAP_TOP_LSB+:AW];
      wrap_en_q     <= isa_pkg::REG_E_WRAP_RST[isa_pkg::REG_E_WRAP_WRAP_EN_LSB];
      in_base_q     <= RST_IN_BASE;
      jmp_pin_q     <= RST_JMP_PIN;
      out_base_q    <= RST_OUT_BASE;
      out_count_q   <= RST_OUT_COUNT;
      set_base_q    <= RST_SET_BASE;
      set_count_q   <= RST_SET_COUNT;
      side_base_q   <= RST_SIDE_BASE;
      side_count_q  <= RST_SIDE_COUNT;
      in_shr_q      <= RST_IN_SHR;
      out_shr_q     <= RST_OUT_SHR;
      autopush_q    <= RST_AUTOPUSH;
      autopull_q    <= RST_AUTOPULL;
      push_thr_q    <= RST_PUSH_THR;
      pull_thr_q    <= RST_PULL_THR;
    end else begin
      running_q <= running_n;
      dl_zero_q <= host_restart ? 1'b1
                 : !go ? dl_zero_q
                 : (delay_left_q != '0) ? (delay_left_q == DW'(1))
                 : stall_now ? 1'b1
                 : (exec_q || i_delay == '0);
      if (host_restart) begin
        delay_left_q <= '0;
        stalled_q    <= 1'b0;
        step_pend_q  <= 1'b0;
      end else begin
        if (go) begin
          if (delay_left_q != '0)  delay_left_q <= delay_left_q - DW'(1);
          else if (!stall_now)     delay_left_q <= exec_q ? '0 : i_delay;   // an injected word's delay is ignored
        end
        if (execute) stalled_q <= stall_now;
        if (go && !running_q) step_pend_q <= 1'b0;   // a pending step is consumed by the halted tick
      end
      if (host_step && !running_n) step_pend_q <= 1'b1;

      // instruction effects
      x_q <= x_n;
      y_q <= y_n;
      if (execute && illegal) illegal_q <= 1'b1;
      irq_set_q <= irq_set;   // sim debug copies of the per-clk pulses (the model keeps this clk's values)
      irq_clr_q <= irq_clr;
      if (ovf_set) ovf_q <= 1'b1;
      if (execute && is_mov && m_dst == isa_pkg::MOVREG_ISR) begin
        isr_q     <= mov_val;
        isr_cnt_q <= '0;
      end
      if (execute && is_mov && m_dst == isa_pkg::MOVREG_OSR) begin
        osr_q     <= mov_val;
        osr_cnt_q <= '0;
      end
      if (adv_nw && is_in) begin   // autopush leaves ISR empty, the pushed word went to the RX FIFO
        isr_q     <= ap_fire ? 32'd0 : isr_new;
        isr_cnt_q <= ap_fire ? 6'd0 : isr_cnt_new;
      end
      if (adv_nw && is_pp && !pp_pull && !pp_skip) begin   // PUSH: pushed, or dropped with `overflow` (non-blocking)
        isr_q     <= 32'd0;
        isr_cnt_q <= 6'd0;
      end
      if (adv_nw && is_out && out_dst == isa_pkg::OUTDST_ISR) begin
        isr_q     <= out_val;
        isr_cnt_q <= n6_dat;
      end
      if (adv_nw && is_out) begin
        osr_q     <= osr_new;
        osr_cnt_q <= osr_cnt_new;
      end
      if (adv_nw && is_pp && pp_pull && !pp_skip) begin   // PULL: the FIFO word, or X when empty and non-blocking
        osr_q     <= txf_empty ? x_q : txf_dout;
        osr_cnt_q <= 6'd0;
      end
      if (go) begin  // TMR: every tick, unless SETR TMR ran on this tick (SETR wins)
        if (setr_tmr)           tmr_q <= r_imm;
        else if (tmr_q != '0)   tmr_q <= tmr_q - 16'd1;
      end
      if (execute && is_setr && r_dst == isa_pkg::SETRDST_MATCHV) matchv_q <= r_imm;
      if (execute && is_setr && r_dst == isa_pkg::SETRDST_MATCHM) matchm_q <= r_imm;
      if (execute && is_setr && r_dst == isa_pkg::SETRDST_DIV)    div_int_q <= r_imm;   // acc is not touched
      if (execute && is_cfg && c_sel == isa_pkg::CFGSEL_DIV_FRAC) div_frac_q <= c_imm[7:0];
      if (wr_pins) out_q <= (out_q & ~wr_mask) | wr_bits;
      if (wr_dirs) oe_q  <= (oe_q & ~wr_mask) | wr_bits;
      if (side_apply) begin
        side_on_q   <= 1'b1;
        side_pins_q <= side_bits;
      end

      // host config writes (halted and valid only): later than the tick, so they win over SETR DIV
      if (cfg_ok) begin
        case (cfg_addr)
          isa_pkg::REG_E_DIV_OFF: begin
            if (div_wr_chg) begin
              div_int_q      <= cw_div_int;
              div_frac_q     <= cw_div_frac;
              div_cfg_int_q  <= cw_div_int;
              div_cfg_frac_q <= cw_div_frac;
            end
          end
          isa_pkg::REG_E_WRAP_OFF: begin
            wrap_bottom_q <= cfg_wdata[isa_pkg::REG_E_WRAP_WRAP_BOTTOM_LSB+:AW];
            wrap_top_q    <= cfg_wdata[isa_pkg::REG_E_WRAP_WRAP_TOP_LSB+:AW];
            wrap_en_q     <= cfg_wdata[isa_pkg::REG_E_WRAP_WRAP_EN_LSB];
          end
          isa_pkg::REG_E_PIN_IN_OFF: begin
            in_base_q <= cfg_wdata[isa_pkg::REG_E_PIN_IN_IN_BASE_LSB+:4];
            jmp_pin_q <= cfg_wdata[isa_pkg::REG_E_PIN_IN_JMP_PIN_LSB+:4];
          end
          isa_pkg::REG_E_PIN_OUT_OFF: begin
            out_base_q  <= cfg_wdata[isa_pkg::REG_E_PIN_OUT_OUT_BASE_LSB+:4];
            out_count_q <= cfg_wdata[isa_pkg::REG_E_PIN_OUT_OUT_COUNT_LSB+:5];
          end
          isa_pkg::REG_E_PIN_SET_OFF: begin
            set_base_q  <= cfg_wdata[isa_pkg::REG_E_PIN_SET_SET_BASE_LSB+:4];
            set_count_q <= cfg_wdata[isa_pkg::REG_E_PIN_SET_SET_COUNT_LSB+:5];
          end
          isa_pkg::REG_E_PIN_SIDE_OFF: begin
            side_base_q  <= cfg_wdata[isa_pkg::REG_E_PIN_SIDE_SIDE_BASE_LSB+:4];
            side_count_q <= cfg_wdata[isa_pkg::REG_E_PIN_SIDE_SIDE_COUNT_LSB+:5];
          end
          isa_pkg::REG_E_SHIFT_OFF: begin
            in_shr_q   <= cfg_wdata[isa_pkg::REG_E_SHIFT_IN_SHIFT_RIGHT_LSB];
            out_shr_q  <= cfg_wdata[isa_pkg::REG_E_SHIFT_OUT_SHIFT_RIGHT_LSB];
            autopush_q <= cfg_wdata[isa_pkg::REG_E_SHIFT_AUTOPUSH_LSB];
            autopull_q <= cfg_wdata[isa_pkg::REG_E_SHIFT_AUTOPULL_LSB];
            push_thr_q <= cfg_wdata[isa_pkg::REG_E_SHIFT_PUSH_THRESH_LSB+:6];
            pull_thr_q <= cfg_wdata[isa_pkg::REG_E_SHIFT_PULL_THRESH_LSB+:6];
          end
          default: ;
        endcase
      end
      // FLAGS write-1-to-clear (regmap._e_write): the host op lands after the tick, so a clear wins over a set of
      // the same clk. Bit order = regmap.FLAG_BITS (4 overflow, 5 illegal; 0-3 are the Phase 3 line flags).
      if (flags_w1c && cfg_wdata[4]) ovf_q     <= 1'b0;
      if (flags_w1c && cfg_wdata[5]) illegal_q <= 1'b0;
    end
  end

  // EXEC pending state. A second EXEC is refused only if the first is still pending after this clk's tick
  // (`exec_pending`, what the host sees); the host op lands after the tick, a restart in the same clk clears it
  // (Chip._apply_host: EXEC queue first, then ctrl). The word itself is held by u_fetch.ir_q.
  assign exec_pending = exec_q && !exec_done;
  assign exec_acc     = host_exec_valid && !exec_pending;
  always_ff @(posedge clk) begin
    if (clear || host_restart) begin
      exec_q         <= 1'b0;
      inj_started_q  <= 1'b0;
    end else begin
      if (execute && exec_q) inj_started_q <= 1'b1;
      if (exec_done) begin
        exec_q        <= 1'b0;
        inj_started_q <= 1'b0;
      end
      if (exec_acc) exec_q <= 1'b1;
    end
  end

  // the next value of exec_q (same reset/restart/done/accept priority as the always_ff above)
  assign exec_sel_d = (clear || host_restart) ? 1'b0 : exec_acc ? 1'b1 : exec_done ? 1'b0 : exec_q;

  logic pc_load;
  logic [AW-1:0] pc_load_val;
  assign pc_load = jmp_taken || is_jtab || (is_mov && m_dst == isa_pkg::MOVREG_PC) || wait_alt ||
                   (is_out && out_dst == isa_pkg::OUTDST_PC);
  always_comb begin
    if (is_jtab)                                   pc_load_val = jt_addr;
    else if (is_mov && m_dst == isa_pkg::MOVREG_PC) pc_load_val = mov_val[AW-1:0];
    else if (is_wait)                              pc_load_val = w_alt;
    else if (is_out)                               pc_load_val = out_val[AW-1:0];
    else                                           pc_load_val = j_target;
  end

  fetch u_fetch (
      .clk(clk), .clear(clear), .run(running_q), .restart(host_restart),
      .advance(adv && (!exec_q || pc_load)),   // an injected word moves pc only when it jumps (no wrap, no +1)
      .pc_load(pc_load), .pc_load_val(pc_load_val), .wrap_en(wrap_en_q), .wrap_bottom(wrap_bottom_q),
      .wrap_top(wrap_top_q), .exec_hold(exec_sel_d), .exec_load(exec_acc), .exec_word(host_exec_word), .imem_q(imem_q),
      .imem_wr(imem_wr), .go(go), .ok(fetch_ok),
      .imem_addr(imem_addr), .pc(f_pc), .instr(f_instr));

  divider u_div (
      .clk(clk), .clear(clear), .run(running_q), .acc_clr(host_restart | div_wr_chg),
      .div_int(div_int_q), .div_frac(div_frac_q), .resync_edge(resync_w), .allow(fetch_ok), .tick(tick), .acc(div_acc));

  // ---- LINE port: runtime config, TX and RX coders, edge sampling, RESYNC ------------------------------------------
  // The coders (line_tx / line_rx) and the per-engine runtime config (line_cfg) mirror engine_line.py LinePort; the host
  // config registers (host_eng_regs, single owner) only feed a rebuild. All line state changes happen in the clk
  // of the op that causes it: instructions are `adv` (completed), the host rebuild is `line_changed`.
  logic cfg_tx_we, cfg_rx_we, cfg_force_we, cfg_rs_we, cfg_crcctl_we, crc_rst_now, crc_ena_now, crc_dis_now;
  assign cfg_tx_we     = adv_nw && is_cfg && c_sel == isa_pkg::CFGSEL_CODER_TX;
  assign cfg_rx_we     = adv_nw && is_cfg && c_sel == isa_pkg::CFGSEL_CODER_RX;
  assign cfg_force_we  = adv_nw && is_cfg && c_sel == isa_pkg::CFGSEL_LINE_FORCE;
  assign cfg_rs_we     = adv_nw && is_cfg && c_sel == isa_pkg::CFGSEL_RESYNC;
  assign cfg_crcctl_we = adv_nw && is_cfg && c_sel == isa_pkg::CFGSEL_CRC_CTL;
  assign crc_rst_now   = adv_nw && is_crc_rst;
  assign crc_ena_now   = adv_nw && is_crc_ena;
  assign crc_dis_now   = adv_nw && is_crc_dis;

  logic [10:0] lc_tx_cfg, lc_rx_cfg, lc_tx_cfg_nr, lc_tx_q, lc_rx_q;
  logic [4:0]  lc_rs_cfg, lc_rs_q;
  logic        lc_tx_en, lc_rx_en, lc_f_en, lc_f_p, lc_f_n, lc_f_rel, lc_tx_en_nr;
  logic        ev_rst, ev_dis, ev_en_rise, ev_f_rise, ev_f_fall, rx_ev_we, rx_ev_rst, lc_ten_q, lc_ren_q;
  logic [3:0]  lc_force_q;
  line_cfg u_lcfg (
      .clk(clk), .clear(clear), .rebuild(line_changed),
      .reb_tx(st_ctx ? cfg_wdata[10:0] : coder_tx_cfg), .reb_rx(st_crx ? cfg_wdata[10:0] : coder_rx_cfg),
      .reb_rs(st_rs ? cfg_wdata[4:0] : resync_cfg),
      .tx_we(cfg_tx_we), .tx_imm(c_imm[11:0]), .rx_we(cfg_rx_we), .rx_imm(c_imm[11:0]),
      .force_we(cfg_force_we), .force_imm(c_imm[3:0]), .rs_we(cfg_rs_we), .rs_imm(c_imm[4:0]),
      .tx_cfg(lc_tx_cfg), .rx_cfg(lc_rx_cfg), .tx_en(lc_tx_en), .rx_en(lc_rx_en), .f_en(lc_f_en), .f_p(lc_f_p),
      .f_n(lc_f_n), .f_rel(lc_f_rel), .rs_cfg(lc_rs_cfg), .tx_cfg_nr(lc_tx_cfg_nr), .tx_en_nr(lc_tx_en_nr),
      .ev_rst(ev_rst), .ev_dis(ev_dis), .ev_en_rise(ev_en_rise), .ev_f_rise(ev_f_rise), .ev_f_fall(ev_f_fall),
      .rx_ev_we(rx_ev_we), .rx_ev_rst(rx_ev_rst), .tx_q(lc_tx_q), .rx_q(lc_rx_q), .rs_q(lc_rs_q), .ten_q(lc_ten_q),
      .ren_q(lc_ren_q), .force_q(lc_force_q));
  assign ltx_en_q    = lc_ten_q;
  assign line_diff_w = lc_tx_q[10];

  // TX push: OUT LINE n (OSR bits in wire order: the OSR low bits first when shifting right, the top bits first, i.e.
  // bit-reversed, when shifting left) or CRC EMIT (shifter output, see above). The engine guarantees ltx_cnt + n <= 32.
  logic        tx_push_en;
  logic [5:0]  tx_push_n;
  logic [31:0] osr_s_rev, tx_push_data, ltx_buf_w;
  for (genvar k = 0; k < 32; k++) begin : g_osrrev
    assign osr_s_rev[k] = osr_s[31-k];
  end
  assign tx_push_en   = adv_nw && ((is_out && out_dst == isa_pkg::OUTDST_LINE) || is_emit);
  assign tx_push_n    = is_emit ? crc_width_w : n6_ltx;
  assign tx_push_data = is_emit ? sh_y : (out_shr_q ? osr_s : osr_s_rev);
  logic ltx_rel_unused;
  logic ltx_force_pend, ltx_force_act, ltx_sent, ltx_st_level, ltx_st_slot, ltx_st_second, ltx_st_stuff;
  assign ltx_rel_w = ltx_force_act && lc_force_q[3];   // registered: the engine pins are state after the clk edge
  logic [4:0] ltx_st_ones;
  line_tx u_ltx (
      .clk(clk), .clear(clear), .tick(go), .rebuild(line_changed), .cfg(lc_tx_cfg), .en(lc_tx_en), .f_en(lc_f_en),
      .f_p(lc_f_p), .f_n(lc_f_n), .f_rel(lc_f_rel), .ev_rst(ev_rst), .ev_dis(ev_dis), .ev_en_rise(ev_en_rise),
      .ev_f_rise(ev_f_rise), .ev_f_fall(ev_f_fall), .push_en(tx_push_en), .push_n(tx_push_n),
      .push_data(tx_push_data), .unf_clr(flags_w1c && cfg_wdata[1]), .p(ltx_p_w), .n(ltx_n_w),
      .oe_release(ltx_rel_unused), .ltx_cnt(ltx_cnt_w), .ltx_cnt_nx(ltx_cnt_nx_w), .ltx_buf(ltx_buf_w), .tx_empty(ltx_empty_w),
      .force_pending(ltx_force_pend), .force_active(ltx_force_act), .tx_sent(ltx_sent), .line_unf(line_unf_w),
      .st_level(ltx_st_level), .st_ones(ltx_st_ones), .st_slot(ltx_st_slot), .st_second(ltx_st_second),
      .st_stuff(ltx_st_stuff));

  // RX: samples in_base (p) and in_base+1 (n) once per tick; IN LINE n pops the n oldest bits
  logic        rx_dec_valid, rx_dec_bit, rx_prev, rx_st_slot, rx_first, rx_hunt;
  logic [4:0]  rx_ones;
  line_rx u_lrx (
      .clk(clk), .clear(clear), .tick(go), .rebuild(line_changed), .cfg(lc_rx_cfg), .en(lc_rx_en), .ev_we(rx_ev_we),
      .ev_rst(rx_ev_rst), .pop_en(adv_nw && is_in && in_is_line), .pop_n(n6_rx), .p_in(cur_in),
      .n_in(pins_in[4'(in_base_q + 4'd1)]),
      .flag_clr({flags_w1c && cfg_wdata[3], flags_w1c && cfg_wdata[2], flags_w1c && cfg_wdata[0]}),
      .dec_valid(rx_dec_valid), .dec_bit(rx_dec_bit), .rx_cnt(rx_cnt_w), .rx_cnt_nx(rx_cnt_nx_w), .rx_buf(rx_buf_w), .both_low(both_low_w),
      .flag_line_ovf(line_ovf_w), .flag_stuff_err(stuff_err_w), .flag_line_err(line_err_w), .st_prev(rx_prev),
      .st_ones(rx_ones), .st_slot(rx_st_slot), .st_first(rx_first), .st_hunting(rx_hunt));

  // edge sampling: `rs_prev` (RESYNC, every clk, also halted) and `prev_in` (WAIT EDGE, every tick)
  assign cur_in = pins_in[in_base_q];
  assign resync_w = running_q && (cur_in != rs_prev_q) && (lc_rs_q[3:0] != 4'd0) && lc_ren_q && !lc_ten_q;
  always_ff @(posedge clk) begin
    if (clear) begin
      rs_prev_q <= 1'b0;
      prev_in_q <= 1'b0;
      hc_q       <= 1'b0;
      lsh_en_q   <= 1'b0;
      lsh_diff_q <= 1'b0;
      lsh_p_q    <= 1'b0;
      lsh_n_q    <= 1'b0;
      lsh_rel_q  <= 1'b0;
      lsh_base_q <= '0;
    end else begin
      rs_prev_q <= cur_in;
      if (go) prev_in_q <= cur_in;
      hc_q       <= line_changed || (cfg_ok && cfg_addr == isa_pkg::REG_E_PIN_OUT_OFF);
      lsh_en_q   <= ltx_en_q;
      lsh_diff_q <= line_diff_w;
      lsh_p_q    <= ltx_p_w;
      lsh_n_q    <= ltx_n_w;
      lsh_rel_q  <= ltx_rel_w;
      lsh_base_q <= out_base_q;
    end
  end

  // ---- CRC: two banks (registers here, parameters in host_eng_regs), one shared core, serial pending absorption ----
  logic [31:0] crc_a_q, crc_act, crc_poly_w, crc_init_w, crc_xor_w, crc_resid_w, crc_step_val, crc_ld_val;
  logic [15:0] crc_b_q;   // bank B is at most 16 bits wide
  logic        crc_refout_w, host_ld, abs_v, rx_feed, crc_en_eff, tx_feed_crc, abs_bit, crc_stp, crc_ld_a, crc_ld_b;
  logic [5:0]  hw_w, cp_n;
  logic [31:0] hw_init;
  logic [4:0]  abs_idx;
  assign host_ld = crc_a_changed || crc_b_changed;
  assign hw_w    = st_crc_ctl ? cfg_wdata[5:0] : st_crc_bank ? crc_b_ctl[5:0] : crc_a_ctl[5:0];
  assign hw_init = st_crc_init ? cfg_wdata : st_crc_bank ? {16'd0, crc_b_init[15:0]} : crc_a_init;
  logic [31:0] crc_poly_s;
  logic        crc_refout_s;
  crc_actmux u_crc_act (
      .bank(crc_bank_q), .crc_a(crc_a_q), .crc_b(crc_b_q), .width_a(crc_a_ctl[5:0]), .width_b(crc_b_ctl[5:0]),
      .refout_a(crc_a_ctl[7]), .refout_b(crc_b_ctl[7]), .poly_a(crc_a_poly), .poly_b(crc_b_poly[15:0]),
      .init_a(crc_a_init), .init_b(crc_b_init[15:0]), .xorout_a(crc_a_xorout), .xorout_b(crc_b_xorout[15:0]),
      .residue_a(crc_a_residue), .residue_b(crc_b_residue[15:0]), .crc(crc_act), .poly(crc_poly_s), .init(crc_init_w),
      .xorout(crc_xor_w), .residue(crc_resid_w), .width(crc_width_s), .refout(crc_refout_s));
  // timing (presta 2026-12-17): the bank-selected step parameters (poly, width, refin, refout) are registered, so the absorb datapath (mask, MSB index,
  // feedback, step) starts at flops instead of crc_bank_q through the bank mux and its fanout. They follow a change
  // of crc_bank_q or of the bank configuration one clk later; nothing reads them in that clk: CFG CRC_CTL stalls
  // while bits are pending, ticks are at least 2 clks apart, and a host config write needs a halted engine.
  always_ff @(posedge clk) begin
    // clear resets the bank to A, so bank A's values are the exact next state (independent of pre-clear garbage)
    crc_poly_w     <= clear ? crc_a_poly : crc_poly_s;
    crc_width_w    <= clear ? crc_a_ctl[5:0] : crc_width_s;
    crc_refout_w   <= clear ? crc_a_ctl[7] : crc_refout_s;
    crc_refin_w    <= (!clear && crc_bank_q) ? crc_b_ctl[6] : crc_a_ctl[6];
  end

  // pending bits are the newest `cp_cnt_q` bits of the TX line buffer; absorb the oldest one per clk
  assign abs_v       = cp_cnt_q != 6'd0;
  // a pending bit can leave the buffer before it is absorbed (the TX slot of the OUT LINE clk, or every clk at divider
  // 1): that one bit is `front_q`, the front of the buffer as of the last edge (or the pushed bit 0 into an empty one)
  logic        lost, front_q;
  assign lost        = cp_cnt_q > ltx_cnt_w;
  assign abs_idx     = 5'(ltx_cnt_w - cp_cnt_q);
  assign abs_bit     = lost ? front_q : ltx_buf_w[abs_idx];
  assign crc_en_eff  = crc_ena_now ? 1'b1 : crc_dis_now ? 1'b0 : crc_en_q;
  // timing (presta 2026-12-17): the decoded RX bit is absorbed one clk after the decode. The decode starts at the
  // output-pin loopback (hc_q, out mux, pins_in) and used to run on into the CRC step in the same clk. The bit, its
  // enable (`crc_en_eff`) and the bank active at the decode are registered. Exact against the model because ticks
  // (the only clks with a decode) are never adjacent, so no instruction reads the CRC in the absorb clk and no
  // second RX bit arrives; a TX bit pending in the same clk is excluded by the model (it raises). A host CRC
  // reload in the absorb clk wins over the step, which equals absorbing first and being overwritten. A CRC RST or
  // CRC_CTL in the decode tick takes effect first, as in the model (engine.py `_tick`: the bit goes to the bank
  // that was active before the instruction, on the register as the instruction left it).
  logic        rx_pend_q, rx_bit_q, rx_bank_q, stp_bank;
  assign rx_feed     = rx_dec_valid && crc_en_eff;
  assign crc_stp     = abs_v || rx_pend_q;
  assign stp_bank    = (!abs_v && rx_pend_q) ? rx_bank_q : crc_bank_q;
  always_ff @(posedge clk) begin
    rx_pend_q <= rx_feed && !clear;
    rx_bit_q  <= rx_dec_bit;
    rx_bank_q <= crc_bank_q && !clear;
  end
  logic [31:0] crc_stp_reg;
  assign crc_stp_reg = (stp_bank == crc_bank_q) ? crc_act : (crc_bank_q ? crc_a_q : {16'd0, crc_b_q});
  // Proof obligation of the registered step parameters (shared by simulation and formal, formal/f_pair.sv): in any clk
  // where the CRC core steps or an instruction reads the CRC (CRC op, EMIT, IN, JMP), the registered poly / width / refin /
  // refout equal the bank-selected values they were loaded from.
  wire crc_use    = crc_stp || (adv_nw && (is_crc || is_emit || is_in || is_jmp));
  wire [31:0] exp_poly = stp_bank ? {16'd0, crc_b_poly[15:0]} : crc_a_poly;
  wire        exp_ok   = crc_poly_w == exp_poly && crc_width_w == (stp_bank ? crc_b_ctl[5:0] : crc_a_ctl[5:0]) &&
                         crc_refout_w == (stp_bank ? crc_b_ctl[7] : crc_a_ctl[7]) &&
                         crc_refin_w == (stp_bank ? crc_b_ctl[6] : crc_a_ctl[6]);
  wire crc_par_ok = !crc_use || exp_ok;
  wire unused_cp  = &{1'b0, crc_par_ok};
`ifdef POLYGLOT_SIM
`ifndef YOSYS
  always_ff @(posedge clk) begin
    if (armed_q && !clear && !crc_par_ok) $error("engine: CRC step parameters read in the clk after a bank or config change");
    if (armed_q && !clear && rx_pend_q && (abs_v || rx_feed)) $error("engine: RX CRC bit absorbed with a TX bit pending or back-to-back decodes");
  end
`endif
`endif
  assign tx_feed_crc = adv_nw && is_out && out_dst == isa_pkg::OUTDST_LINE && crc_en_q;
  crc_core u_crc_core (
      .reg_in(crc_stp_reg), .width(crc_width_w), .poly(crc_poly_w), .xorout(crc_xor_w), .residue(crc_resid_w),
      .refout(crc_refout_w), .bit_in(abs_v ? abs_bit : rx_bit_q), .w_ld(host_ld ? hw_w : crc_width_w),
      .init_ld(host_ld ? hw_init : crc_init_w), .step_val(crc_step_val), .ld_val(crc_ld_val), .result(crc_val_w),
      .ok(crc_ok_w));
  assign crc_ld_a = crc_a_changed || (crc_rst_now && !crc_bank_q && !host_ld);
  assign crc_ld_b = crc_b_changed || (crc_rst_now && crc_bank_q && !host_ld);
  crc_reg u_crc_ra (.clk(clk), .clear(clear), .ld(crc_ld_a), .ld_val(crc_ld_val), .st(crc_stp && !stp_bank),
                    .st_val(crc_step_val), .crc(crc_a_q));
  crc_reg #(.W(16)) u_crc_rb (.clk(clk), .clear(clear), .ld(crc_ld_b), .ld_val(crc_ld_val[15:0]), .st(crc_stp && stp_bank),
                    .st_val(crc_step_val[15:0]), .crc(crc_b_q));
  assign cp_n = cp_cnt_q - 6'(abs_v) + (tx_feed_crc ? n6_cp : 6'd0);
  always_ff @(posedge clk) begin
    if (clear) begin
      crc_en_q   <= 1'b0;
      crc_bank_q <= 1'b0;
      cp_cnt_q   <= '0;
      front_q    <= 1'b0;
    end else begin
      crc_en_q <= crc_en_eff;
      front_q  <= (ltx_cnt_w == 6'd0) ? (tx_push_en && tx_push_data[0]) : ltx_buf_w[0];   // 0 when nothing is live
      if (cfg_crcctl_we) crc_bank_q <= c_imm[0];
      // a host reload of the active bank replaces the register: the bits not yet absorbed are gone with it
      cp_cnt_q <= (crc_bank_q ? crc_b_changed : crc_a_changed) ? 6'd0 : cp_n;
    end
  end
`ifdef POLYGLOT_SIM
  // Debug view of the CRC registers as the model has them: the register plus the bits still pending absorption
  // (never used by logic; the lockstep compares it every clk).
  function automatic logic [31:0] crc_step_fn(input logic [31:0] r, input logic b, input logic [5:0] w,
                                              input logic [31:0] poly);
    logic [31:0] m, nx;
    logic        fb;
    m  = w[5] ? 32'hFFFFFFFF : ((32'd1 << w[4:0]) - 32'd1);
    fb = r[w[5] ? 5'd31 : (w[4:0] - 5'd1)] ^ b;
    nx = ((r << 1) ^ (fb ? poly : 32'd0)) & m;
    crc_step_fn = nx;
  endfunction
  logic [31:0] dbg_adv;
  always_comb begin
    dbg_adv = crc_stp_reg;
    for (int i = 0; i < 32; i++)
      if (i < int'(cp_cnt_q))
        dbg_adv = crc_step_fn(dbg_adv, (i == 0 && lost) ? front_q : ltx_buf_w[5'(ltx_cnt_w - cp_cnt_q + 6'(i))],
                              crc_width_w, crc_poly_w);
  end
  logic [31:0] dbg_crc_a, dbg_crc_b;
  logic [31:0] dbg_rx;
  assign dbg_rx = crc_step_fn(rx_bank_q ? {16'd0, crc_b_q} : crc_a_q, rx_bit_q, crc_width_w, crc_poly_w);
  assign dbg_crc_a = (!crc_bank_q && abs_v) ? dbg_adv : (rx_pend_q && !rx_bank_q) ? dbg_rx : crc_a_q;
  assign dbg_crc_b = (crc_bank_q && abs_v) ? dbg_adv : (rx_pend_q && rx_bank_q) ? {16'd0, dbg_rx[15:0]} : {16'd0, crc_b_q};
`endif
  wire unused_line = &{1'b0, lc_tx_q[9:0], lc_rs_q[4], lc_force_q[2:0], ltx_force_pend, ltx_force_act, ltx_sent, ltx_st_level, ltx_st_ones, ltx_st_slot,
                       ltx_st_second, ltx_st_stuff, ltx_rel_unused, rx_prev, rx_ones, rx_st_slot, rx_first, rx_hunt, lc_tx_cfg_nr,
                       lc_tx_en_nr, lc_rx_q, lc_rs_cfg, crc_resid_w, crc_a_residue[0],
                       crc_b_residue[31:16], crc_b_poly[31:16], crc_b_init[31:16], crc_b_xorout[31:16], crc_b_ctl[7:6], crc_b_residue[0], crc_a_ctl[5:0], crc_b_ctl[5:0], ltx_force_act};

  // FIFO ops of the instruction (it completes when `adv`; a blocked one stalls instead). RX: IN autopush pushes the
  // shifted ISR, PUSH the ISR as it is. TX: autopull (OUT) and PULL pop. Host ops (back door in sim) act on the
  // state after the engine's op of the same clk, see fifo.sv. A restart flushes both FIFOs.
  logic rx_push, tx_pop, pp_run;
  assign pp_run  = adv_nw && is_pp && !pp_skip;
  assign rx_push = (adv_nw && is_in && ap_fire) || (pp_run && !pp_pull && !rxf_full);
  assign tx_pop  = (adv_nw && is_out && pull_now) || (pp_run && pp_pull && !txf_empty);
  assign ovf_set = pp_run && !pp_pull && rxf_full;   // blocking PUSH on a full FIFO stalls, so adv implies non-blocking

  assign host_rx_two = rxf_count >= 2;
  // Slot service sees the post-instruction head, including an empty-to-push bypass.
  assign chain_valid = !rxf_empty || rx_push;
  assign chain_head = rxf_empty ? (is_in ? isr_new : isr_q) : rxf_dout;
  fifo_tx2 #(.WIDTH(32), .DEPTH(FIFO_DEPTH)) u_txf (
      .clk(clk), .clear(clear), .flush(host_restart), .push_a(chain_tx_push), .din_a(chain_tx_din),
      .push_b(host_tx_push), .din_b(host_tx_din), .pop(tx_pop), .dout(txf_dout), .empty(txf_empty),
      .full(txf_full), .room_a(tx_room1), .room_a2(tx_room2), .room_b(host_tx_room), .count(txf_count));
  fifo #(.WIDTH(32), .DEPTH(FIFO_DEPTH)) u_rxf (
      .clk(clk), .clear(clear), .flush(host_restart), .push(rx_push), .din(is_in ? isr_new : isr_q),
      .pop(host_rx_pop), .dout(rxf_dout), .second(host_rx_second), .empty(rxf_empty), .full(rxf_full), .count(rxf_count));

  // IRQ: IRQ SET sets on its first tick (WAIT mode then polls the flag), IRQ CLR clears, WAIT IRQ with polarity 1
  // clears the flag it consumed. One-hot of the flag index; the chip ORs the engines' pulses.
  logic [2:0] irq_idx;
  logic [7:0] irq_oh;
  assign irq_idx = is_irq ? q_idx : w_idx[2:0];
  assign irq_oh  = 8'd1 << irq_idx;
  assign irq_set = (execute && is_irq && !q_clr && (!q_wait || !stalled_e)) ? irq_oh : 8'h00;
  assign irq_clr = (execute && ((is_irq && q_clr) || (is_wait && w_irq && w_pol && w_met))) ? irq_oh : 8'h00;

  // Local readback mux on cfg_addr (regmap._e_read: the CONFIG as the host wrote it, not live state: DIV reads the
  // shadow `div_cfg_*`); PC, FLAGS and STATE are live. Offsets the engine does not own read 0 (host_eng_regs
  // answers those itself).
  logic [31:0] rd_div, rd_pin_in, rd_pin_out, rd_pin_set, rd_pin_side, rd_shift, rd_wrap, rd_flags, rd_state;
  always_comb begin
    rd_div      = '0;
    rd_div[isa_pkg::REG_E_DIV_DIV_INT_LSB+:16]   = div_cfg_int_q;
    rd_div[isa_pkg::REG_E_DIV_DIV_FRAC_LSB+:8]   = div_cfg_frac_q;
    rd_pin_in   = '0;
    rd_pin_in[isa_pkg::REG_E_PIN_IN_IN_BASE_LSB+:4]   = in_base_q;
    rd_pin_in[isa_pkg::REG_E_PIN_IN_JMP_PIN_LSB+:4]   = jmp_pin_q;
    rd_pin_out  = '0;
    rd_pin_out[isa_pkg::REG_E_PIN_OUT_OUT_BASE_LSB+:4]  = out_base_q;
    rd_pin_out[isa_pkg::REG_E_PIN_OUT_OUT_COUNT_LSB+:5] = out_count_q;
    rd_pin_set  = '0;
    rd_pin_set[isa_pkg::REG_E_PIN_SET_SET_BASE_LSB+:4]  = set_base_q;
    rd_pin_set[isa_pkg::REG_E_PIN_SET_SET_COUNT_LSB+:5] = set_count_q;
    rd_pin_side = '0;
    rd_pin_side[isa_pkg::REG_E_PIN_SIDE_SIDE_BASE_LSB+:4]  = side_base_q;
    rd_pin_side[isa_pkg::REG_E_PIN_SIDE_SIDE_COUNT_LSB+:5] = side_count_q;
    rd_shift    = '0;
    rd_shift[isa_pkg::REG_E_SHIFT_IN_SHIFT_RIGHT_LSB]  = in_shr_q;
    rd_shift[isa_pkg::REG_E_SHIFT_OUT_SHIFT_RIGHT_LSB] = out_shr_q;
    rd_shift[isa_pkg::REG_E_SHIFT_AUTOPUSH_LSB]        = autopush_q;
    rd_shift[isa_pkg::REG_E_SHIFT_AUTOPULL_LSB]        = autopull_q;
    rd_shift[isa_pkg::REG_E_SHIFT_PUSH_THRESH_LSB+:6]  = push_thr_q;
    rd_shift[isa_pkg::REG_E_SHIFT_PULL_THRESH_LSB+:6]  = pull_thr_q;
    rd_wrap     = '0;
    rd_wrap[isa_pkg::REG_E_WRAP_WRAP_BOTTOM_LSB+:AW] = wrap_bottom_q;
    rd_wrap[isa_pkg::REG_E_WRAP_WRAP_TOP_LSB+:AW]    = wrap_top_q;
    rd_wrap[isa_pkg::REG_E_WRAP_WRAP_EN_LSB]         = wrap_en_q;
    rd_flags    = {26'd0, illegal_q, ovf_q, line_err_w, stuff_err_w, line_unf_w, line_ovf_w};   // FLAG_BITS order
    rd_state    = {29'd0, exec_q, stalled_q, running_q};
    case (cfg_addr)
      isa_pkg::REG_E_DIV_OFF:      cfg_rdata = rd_div;
      isa_pkg::REG_E_PIN_IN_OFF:   cfg_rdata = rd_pin_in;
      isa_pkg::REG_E_PIN_OUT_OFF:  cfg_rdata = rd_pin_out;
      isa_pkg::REG_E_PIN_SET_OFF:  cfg_rdata = rd_pin_set;
      isa_pkg::REG_E_PIN_SIDE_OFF: cfg_rdata = rd_pin_side;
      isa_pkg::REG_E_SHIFT_OFF:    cfg_rdata = rd_shift;
      isa_pkg::REG_E_WRAP_OFF:     cfg_rdata = rd_wrap;
      isa_pkg::REG_E_PC_OFF:       cfg_rdata = {{(32-AW){1'b0}}, f_pc};
      isa_pkg::REG_E_FLAGS_OFF:    cfg_rdata = rd_flags;
      isa_pkg::REG_E_STATE_OFF:    cfg_rdata = rd_state;
      default:                     cfg_rdata = '0;
    endcase
  end
  assign host_rx_dout  = rxf_dout;
  assign host_rx_empty = rxf_empty;
  assign host_tx_full  = txf_full;
  assign running       = running_q;
  assign ovf_flag      = ovf_q || line_ovf_w;   // STATUS [15:12]: line_ovf | overflow
  assign dm_req        = 1'b0;
  assign dm_we         = 1'b0;
  assign dm_addr       = '0;
  assign dm_wdata      = '0;
  wire unused_ok = &{1'b0, dm_gnt, dm_rdata, dm_rvalid, div_acc,
                     txf_count, rxf_count, illegal_q, w_alt, sh_lo[31:8], unimpl_now,
                     irq_set_q, irq_clr_q, rot_dbl};
endmodule
