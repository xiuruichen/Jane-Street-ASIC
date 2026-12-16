// Sim-only top for the lockstep harness (test/lockstep). Wraps polyglot_chip (the whole design behind the thin
// polyglot_top tie-off; sim IMEM models from rtl/sim/) and exposes one named port per implemented
// Chip.snapshot() key (generated list: dbg_ports.svh, widen it in polyglot.gen_hw DBG_*), plus the back door
// (dbg_run..dbg_cfg_wdata) and clear_o. Keys the RTL does not implement are absent: they are listed in
// test/lockstep/unimplemented_keys.txt and skipped, loudly, by the harness. Not part of any synthesis flow.
// Build with +define+POLYGLOT_SIM (the chip's back-door ports exist only then).
module polyglot_dbg #(
    parameter int FIFO_DEPTH = 2   // build-time FIFO depth (2 or 4): the lockstep harness picks the matching build
) (
    input  logic        clk,
    input  logic        rst_n,
    input  logic [7:0]  ui_in,
    input  logic [7:0]  uio_in,
    input  logic [1:0]  dbg_run,
    input  logic [1:0]  dbg_halt,
    input  logic [1:0]  dbg_tx_push,
    input  logic [63:0] dbg_tx_din,
    input  logic [1:0]  dbg_rx_pop,
    input  logic [1:0]  dbg_exec_valid,
    input  logic [63:0] dbg_exec_word,
    input  logic [8:0]  dbg_rd,
    input  logic [1:0]  dbg_step,
    input  logic [1:0]  dbg_restart,
    input  logic        dbg_cfg_we,
    input  logic [1:0]  dbg_cfg_eng,
    input  logic [7:0]  dbg_cfg_addr,
    input  logic [31:0] dbg_cfg_wdata,
    output logic        clear_o
`include "dbg_ports.svh"
);
  logic [7:0] uo_out, uio_out, uio_oe;
  logic       clear;
  logic [31:0] cycle_q;

  polyglot_chip #(.N_ENGINES(2), .FIFO_DEPTH(FIFO_DEPTH)) u_core (
      .clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui_in), .uo_out(uo_out), .uio_in(uio_in),
      .uio_out(uio_out), .uio_oe(uio_oe), .dbg_tx_push(dbg_tx_push), .dbg_tx_din(dbg_tx_din),
      .dbg_rx_pop(dbg_rx_pop), .dbg_exec_valid(dbg_exec_valid), .dbg_exec_word(dbg_exec_word), .dbg_rd(dbg_rd),
      .dbg_run(dbg_run), .dbg_halt(dbg_halt),
      .dbg_step(dbg_step), .dbg_restart(dbg_restart), .dbg_cfg_we(dbg_cfg_we),
      .dbg_cfg_eng(dbg_cfg_eng), .dbg_cfg_addr(dbg_cfg_addr), .dbg_cfg_wdata(dbg_cfg_wdata));

  assign clear = u_core.clear;
  assign clear_o = clear;

  // model Chip.cycle: clks since reset release (0 right after the last reset clk)
  always_ff @(posedge clk) begin
    if (clear) cycle_q <= '0;
    else       cycle_q <= cycle_q + 32'd1;
  end

  assign cycle      = cycle_q;
  assign wr_err     = u_core.u_chip.wr_err_q;
  assign host_ovf_0 = u_core.u_chip.host_ovf_q[0];
  assign host_ovf_1 = u_core.u_chip.host_ovf_q[1];
  assign flags      = u_core.u_chip.irq_flags;
  // DMEM rings (docs/host.md): the keys follow Chip.snapshot() `rings`, `slot`, `slot_prio`, `rx_dest`
  assign slot       = 2'(u_core.u_chip.r_slot);
  assign hostq_n    = u_core.u_chip.u_hostdm.hq_cnt_q;
  assign host_rq_n  = u_core.u_chip.u_hostdm.rq_cnt_q;
  assign host_rq_ok_n = u_core.u_chip.u_hostdm.rq_cnt_q;
  assign host_rvalid = u_core.u_chip.u_hostdm.rq_cnt_q != 3'd0;
  assign host_rdata = (u_core.u_chip.u_hostdm.rq_cnt_q != 3'd0) ? u_core.u_chip.u_hostdm.rq_mem[u_core.u_chip.u_hostdm.rq_rd_q][31:0] : 32'd0;
  assign hostq_ovf  = u_core.u_chip.u_host.hostq_q;
  assign host_unf_0 = u_core.u_chip.u_host.unf_q[0];
  assign host_unf_1 = u_core.u_chip.u_host.unf_q[1];
  assign rx_dest_0  = u_core.u_chip.rx_dest[3:0];
  assign rx_dest_1  = u_core.u_chip.rx_dest[7:4];
  assign slot_prio_0 = u_core.u_chip.r_prio[0];
  assign slot_prio_1 = u_core.u_chip.r_prio[1];
  assign rings_0_0_0 = u_core.u_chip.ring_cfg[0+:10];
  assign rings_0_0_1 = u_core.u_chip.ring_cfg[10+:10];
  assign rings_0_0_2 = u_core.u_chip.tx_head_o[0+:9];
  assign rings_0_0_3 = u_core.u_chip.tx_tail_o[0+:9];
  assign rings_0_0_4 = u_core.u_chip.tx_cnt_o[0+:10];
  assign rings_0_1_0 = u_core.u_chip.ring_cfg[20+:10];
  assign rings_0_1_1 = u_core.u_chip.ring_cfg[30+:10];
  assign rings_0_1_2 = u_core.u_chip.rx_head_o[0+:9];
  assign rings_0_1_3 = u_core.u_chip.rx_tail_o[0+:9];
  assign rings_0_1_4 = u_core.u_chip.rx_cnt_o[0+:10];
  assign rings_1_0_0 = u_core.u_chip.ring_cfg[40+:10];
  assign rings_1_0_1 = u_core.u_chip.ring_cfg[50+:10];
  assign rings_1_0_2 = u_core.u_chip.tx_head_o[9+:9];
  assign rings_1_0_3 = u_core.u_chip.tx_tail_o[9+:9];
  assign rings_1_0_4 = u_core.u_chip.tx_cnt_o[10+:10];
  assign rings_1_1_0 = u_core.u_chip.ring_cfg[60+:10];
  assign rings_1_1_1 = u_core.u_chip.ring_cfg[70+:10];
  assign rings_1_1_2 = u_core.u_chip.rx_head_o[9+:9];
  assign rings_1_1_3 = u_core.u_chip.rx_tail_o[9+:9];
  assign rings_1_1_4 = u_core.u_chip.rx_cnt_o[10+:10];
  assign running    = u_core.u_chip.e_running;
  assign sync_ui_0  = u_core.u_chip.u_sync_ui.s1;
  assign sync_ui_1  = u_core.u_chip.u_sync_ui.q;
  assign out_uo     = uo_out;
  assign out_uio    = uio_out;
  assign out_uio_oe = uio_oe;
  assign out_rd0    = u_core.u_chip.e_cfg_rdata[0*32+:32];
  assign out_rd1    = u_core.u_chip.e_cfg_rdata[1*32+:32];

  assign e0_pc         = u_core.u_chip.g_eng[0].u_engine.f_pc;
  assign e0_delay_left = u_core.u_chip.g_eng[0].u_engine.delay_left_q;
  assign e0_acc        = u_core.u_chip.g_eng[0].u_engine.div_acc;
  assign e0_pins_out   = u_core.u_chip.eng_out[0*16+:16];
  assign e0_pins_oe    = u_core.u_chip.eng_oe[0*16+:16];
  assign e0_irq_set    = u_core.u_chip.g_eng[0].u_engine.irq_set_q;
  assign e0_irq_clr    = u_core.u_chip.g_eng[0].u_engine.irq_clr_q;
  assign e0_running    = u_core.u_chip.e_running[0];
  assign e0_div_int    = u_core.u_chip.g_eng[0].u_engine.div_int_q;
  assign e0_div_frac   = u_core.u_chip.g_eng[0].u_engine.div_frac_q;
  assign e0_step_pend  = u_core.u_chip.g_eng[0].u_engine.step_pend_q;
  assign e0_x            = u_core.u_chip.g_eng[0].u_engine.x_q;
  assign e0_y            = u_core.u_chip.g_eng[0].u_engine.y_q;
  assign e0_isr          = u_core.u_chip.g_eng[0].u_engine.isr_q;
  assign e0_osr          = u_core.u_chip.g_eng[0].u_engine.osr_q;
  assign e0_isr_cnt      = u_core.u_chip.g_eng[0].u_engine.isr_cnt_q;
  assign e0_osr_cnt      = u_core.u_chip.g_eng[0].u_engine.osr_cnt_q;
  assign e0_tmr          = u_core.u_chip.g_eng[0].u_engine.tmr_q;
  assign e0_stalled      = u_core.u_chip.g_eng[0].u_engine.stalled_q;
  assign e0_matchv       = u_core.u_chip.g_eng[0].u_engine.matchv_q;
  assign e0_matchm       = u_core.u_chip.g_eng[0].u_engine.matchm_q;
  assign e0_side_on      = u_core.u_chip.g_eng[0].u_engine.side_on_q;
  assign e0_side_pins    = u_core.u_chip.g_eng[0].u_engine.side_pins_q;
  assign e0_flags_illegal= u_core.u_chip.g_eng[0].u_engine.illegal_q;
  assign e0_tx_fifo_n   = 3'(u_core.u_chip.g_eng[0].u_engine.txf_count);
  assign e0_rx_fifo_n   = 3'(u_core.u_chip.g_eng[0].u_engine.rxf_count);
  assign e0_tx_fifo_d0  = u_core.u_chip.g_eng[0].u_engine.u_txf.mem[u_core.u_chip.g_eng[0].u_engine.u_txf.rd_q];
  assign e0_tx_fifo_d1  = u_core.u_chip.g_eng[0].u_engine.u_txf.mem[u_core.u_chip.g_eng[0].u_engine.u_txf.rd_q + 1'b1];
  assign e0_rx_fifo_d0  = u_core.u_chip.g_eng[0].u_engine.u_rxf.mem[u_core.u_chip.g_eng[0].u_engine.u_rxf.rd_q];
  assign e0_rx_fifo_d1  = u_core.u_chip.g_eng[0].u_engine.u_rxf.mem[u_core.u_chip.g_eng[0].u_engine.u_rxf.rd_q + 1'b1];
  assign e0_flags_overflow = u_core.u_chip.g_eng[0].u_engine.ovf_q;
  assign e0_unimpl     = u_core.u_chip.g_eng[0].u_engine.unimpl_q;
  assign e0_exec_valid  = u_core.u_chip.g_eng[0].u_engine.exec_q;
  assign e0_exec_word   = u_core.u_chip.g_eng[0].u_engine.exec_q ? u_core.u_chip.g_eng[0].u_engine.exec_word_q : 32'd0;
  assign e0_inj_started = u_core.u_chip.g_eng[0].u_engine.inj_started_q;

  assign e1_pc         = u_core.u_chip.g_eng[1].u_engine.f_pc;
  assign e1_delay_left = u_core.u_chip.g_eng[1].u_engine.delay_left_q;
  assign e1_acc        = u_core.u_chip.g_eng[1].u_engine.div_acc;
  assign e1_pins_out   = u_core.u_chip.eng_out[1*16+:16];
  assign e1_pins_oe    = u_core.u_chip.eng_oe[1*16+:16];
  assign e1_irq_set    = u_core.u_chip.g_eng[1].u_engine.irq_set_q;
  assign e1_irq_clr    = u_core.u_chip.g_eng[1].u_engine.irq_clr_q;
  assign e1_running    = u_core.u_chip.e_running[1];
  assign e1_div_int    = u_core.u_chip.g_eng[1].u_engine.div_int_q;
  assign e1_div_frac   = u_core.u_chip.g_eng[1].u_engine.div_frac_q;
  assign e1_step_pend  = u_core.u_chip.g_eng[1].u_engine.step_pend_q;
  assign e1_x            = u_core.u_chip.g_eng[1].u_engine.x_q;
  assign e1_y            = u_core.u_chip.g_eng[1].u_engine.y_q;
  assign e1_isr          = u_core.u_chip.g_eng[1].u_engine.isr_q;
  assign e1_osr          = u_core.u_chip.g_eng[1].u_engine.osr_q;
  assign e1_isr_cnt      = u_core.u_chip.g_eng[1].u_engine.isr_cnt_q;
  assign e1_osr_cnt      = u_core.u_chip.g_eng[1].u_engine.osr_cnt_q;
  assign e1_tmr          = u_core.u_chip.g_eng[1].u_engine.tmr_q;
  assign e1_stalled      = u_core.u_chip.g_eng[1].u_engine.stalled_q;
  assign e1_matchv       = u_core.u_chip.g_eng[1].u_engine.matchv_q;
  assign e1_matchm       = u_core.u_chip.g_eng[1].u_engine.matchm_q;
  assign e1_side_on      = u_core.u_chip.g_eng[1].u_engine.side_on_q;
  assign e1_side_pins    = u_core.u_chip.g_eng[1].u_engine.side_pins_q;
  assign e1_flags_illegal= u_core.u_chip.g_eng[1].u_engine.illegal_q;
  assign e1_tx_fifo_n   = 3'(u_core.u_chip.g_eng[1].u_engine.txf_count);
  assign e1_rx_fifo_n   = 3'(u_core.u_chip.g_eng[1].u_engine.rxf_count);
  assign e1_tx_fifo_d0  = u_core.u_chip.g_eng[1].u_engine.u_txf.mem[u_core.u_chip.g_eng[1].u_engine.u_txf.rd_q];
  assign e1_tx_fifo_d1  = u_core.u_chip.g_eng[1].u_engine.u_txf.mem[u_core.u_chip.g_eng[1].u_engine.u_txf.rd_q + 1'b1];
  assign e1_rx_fifo_d0  = u_core.u_chip.g_eng[1].u_engine.u_rxf.mem[u_core.u_chip.g_eng[1].u_engine.u_rxf.rd_q];
  assign e1_rx_fifo_d1  = u_core.u_chip.g_eng[1].u_engine.u_rxf.mem[u_core.u_chip.g_eng[1].u_engine.u_rxf.rd_q + 1'b1];
  assign e1_flags_overflow = u_core.u_chip.g_eng[1].u_engine.ovf_q;
  assign e1_unimpl     = u_core.u_chip.g_eng[1].u_engine.unimpl_q;
  assign e1_exec_valid  = u_core.u_chip.g_eng[1].u_engine.exec_q;
  assign e1_exec_word   = u_core.u_chip.g_eng[1].u_engine.exec_q ? u_core.u_chip.g_eng[1].u_engine.exec_word_q : 32'd0;
  assign e1_inj_started = u_core.u_chip.g_eng[1].u_engine.inj_started_q;
  assign e0_ltx_cnt        = u_core.u_chip.g_eng[0].u_engine.ltx_cnt_w;
  assign e0_lrx_cnt        = u_core.u_chip.g_eng[0].u_engine.rx_cnt_w;
  assign e0_crc_reg_a      = u_core.u_chip.g_eng[0].u_engine.dbg_crc_a;
  assign e0_crc_reg_b      = u_core.u_chip.g_eng[0].u_engine.dbg_crc_b;
  assign e0_flags_line_ovf = u_core.u_chip.g_eng[0].u_engine.line_ovf_w;
  assign e0_flags_line_unf = u_core.u_chip.g_eng[0].u_engine.line_unf_w;
  assign e0_flags_stuff_err= u_core.u_chip.g_eng[0].u_engine.stuff_err_w;
  assign e0_flags_line_err = u_core.u_chip.g_eng[0].u_engine.line_err_w;
  assign e0_crc_en         = u_core.u_chip.g_eng[0].u_engine.crc_en_q;
  assign e0_crc_bank       = u_core.u_chip.g_eng[0].u_engine.crc_bank_q;
  assign e0_crc_pend       = u_core.u_chip.g_eng[0].u_engine.cp_cnt_q;
  assign e0_coder_tx_imm   = u_core.u_chip.g_eng[0].u_engine.lc_tx_q;
  assign e0_coder_rx_imm   = u_core.u_chip.g_eng[0].u_engine.lc_rx_q;
  assign e0_resync_imm     = u_core.u_chip.g_eng[0].u_engine.lc_rs_q;
  assign e0_line_tx_en     = u_core.u_chip.g_eng[0].u_engine.lc_ten_q;
  assign e0_force_imm      = u_core.u_chip.g_eng[0].u_engine.lc_force_q;
  assign e0_line_rx_en     = u_core.u_chip.g_eng[0].u_engine.lc_ren_q;
  assign e0_ltx_buf_n      = u_core.u_chip.g_eng[0].u_engine.ltx_cnt_w;
  assign e0_lrx_buf_n      = u_core.u_chip.g_eng[0].u_engine.rx_cnt_w;
  assign e0_ltx_buf_v      = u_core.u_chip.g_eng[0].u_engine.ltx_buf_w;
  assign e0_lrx_buf_v      = u_core.u_chip.g_eng[0].u_engine.rx_buf_w;
  assign e0_tx_sent        = u_core.u_chip.g_eng[0].u_engine.ltx_sent;
  assign e0_line_out_0     = u_core.u_chip.g_eng[0].u_engine.ltx_p_w;
  assign e0_line_out_1     = u_core.u_chip.g_eng[0].u_engine.ltx_n_w;
  assign e0_force_pending  = u_core.u_chip.g_eng[0].u_engine.ltx_force_pend;
  assign e0_force_active   = u_core.u_chip.g_eng[0].u_engine.ltx_force_act;
  assign e0_prev_in        = u_core.u_chip.g_eng[0].u_engine.prev_in_q;
  assign e0_rs_prev        = u_core.u_chip.g_eng[0].u_engine.rs_prev_q;
  assign e0_tx_state_0     = u_core.u_chip.g_eng[0].u_engine.ltx_st_level;
  assign e0_tx_state_1     = u_core.u_chip.g_eng[0].u_engine.ltx_st_ones;
  assign e0_tx_state_2     = u_core.u_chip.g_eng[0].u_engine.ltx_st_slot;
  assign e0_tx_state_3     = u_core.u_chip.g_eng[0].u_engine.ltx_st_second;
  assign e0_tx_state_4     = u_core.u_chip.g_eng[0].u_engine.ltx_st_stuff;
  assign e0_rx_state_0     = u_core.u_chip.g_eng[0].u_engine.rx_prev;
  assign e0_rx_state_1     = u_core.u_chip.g_eng[0].u_engine.rx_ones;
  assign e0_rx_state_2     = u_core.u_chip.g_eng[0].u_engine.rx_st_slot;
  assign e0_rx_state_3     = u_core.u_chip.g_eng[0].u_engine.rx_first;
  assign e0_rx_state_4     = u_core.u_chip.g_eng[0].u_engine.rx_hunt;
  assign e0_rx_state_5     = u_core.u_chip.g_eng[0].u_engine.both_low_w;
  assign e1_ltx_cnt        = u_core.u_chip.g_eng[1].u_engine.ltx_cnt_w;
  assign e1_lrx_cnt        = u_core.u_chip.g_eng[1].u_engine.rx_cnt_w;
  assign e1_crc_reg_a      = u_core.u_chip.g_eng[1].u_engine.dbg_crc_a;
  assign e1_crc_reg_b      = u_core.u_chip.g_eng[1].u_engine.dbg_crc_b;
  assign e1_flags_line_ovf = u_core.u_chip.g_eng[1].u_engine.line_ovf_w;
  assign e1_flags_line_unf = u_core.u_chip.g_eng[1].u_engine.line_unf_w;
  assign e1_flags_stuff_err= u_core.u_chip.g_eng[1].u_engine.stuff_err_w;
  assign e1_flags_line_err = u_core.u_chip.g_eng[1].u_engine.line_err_w;
  assign e1_crc_en         = u_core.u_chip.g_eng[1].u_engine.crc_en_q;
  assign e1_crc_bank       = u_core.u_chip.g_eng[1].u_engine.crc_bank_q;
  assign e1_crc_pend       = u_core.u_chip.g_eng[1].u_engine.cp_cnt_q;
  assign e1_coder_tx_imm   = u_core.u_chip.g_eng[1].u_engine.lc_tx_q;
  assign e1_coder_rx_imm   = u_core.u_chip.g_eng[1].u_engine.lc_rx_q;
  assign e1_resync_imm     = u_core.u_chip.g_eng[1].u_engine.lc_rs_q;
  assign e1_line_tx_en     = u_core.u_chip.g_eng[1].u_engine.lc_ten_q;
  assign e1_force_imm      = u_core.u_chip.g_eng[1].u_engine.lc_force_q;
  assign e1_line_rx_en     = u_core.u_chip.g_eng[1].u_engine.lc_ren_q;
  assign e1_ltx_buf_n      = u_core.u_chip.g_eng[1].u_engine.ltx_cnt_w;
  assign e1_lrx_buf_n      = u_core.u_chip.g_eng[1].u_engine.rx_cnt_w;
  assign e1_ltx_buf_v      = u_core.u_chip.g_eng[1].u_engine.ltx_buf_w;
  assign e1_lrx_buf_v      = u_core.u_chip.g_eng[1].u_engine.rx_buf_w;
  assign e1_tx_sent        = u_core.u_chip.g_eng[1].u_engine.ltx_sent;
  assign e1_line_out_0     = u_core.u_chip.g_eng[1].u_engine.ltx_p_w;
  assign e1_line_out_1     = u_core.u_chip.g_eng[1].u_engine.ltx_n_w;
  assign e1_force_pending  = u_core.u_chip.g_eng[1].u_engine.ltx_force_pend;
  assign e1_force_active   = u_core.u_chip.g_eng[1].u_engine.ltx_force_act;
  assign e1_prev_in        = u_core.u_chip.g_eng[1].u_engine.prev_in_q;
  assign e1_rs_prev        = u_core.u_chip.g_eng[1].u_engine.rs_prev_q;
  assign e1_tx_state_0     = u_core.u_chip.g_eng[1].u_engine.ltx_st_level;
  assign e1_tx_state_1     = u_core.u_chip.g_eng[1].u_engine.ltx_st_ones;
  assign e1_tx_state_2     = u_core.u_chip.g_eng[1].u_engine.ltx_st_slot;
  assign e1_tx_state_3     = u_core.u_chip.g_eng[1].u_engine.ltx_st_second;
  assign e1_tx_state_4     = u_core.u_chip.g_eng[1].u_engine.ltx_st_stuff;
  assign e1_rx_state_0     = u_core.u_chip.g_eng[1].u_engine.rx_prev;
  assign e1_rx_state_1     = u_core.u_chip.g_eng[1].u_engine.rx_ones;
  assign e1_rx_state_2     = u_core.u_chip.g_eng[1].u_engine.rx_st_slot;
  assign e1_rx_state_3     = u_core.u_chip.g_eng[1].u_engine.rx_first;
  assign e1_rx_state_4     = u_core.u_chip.g_eng[1].u_engine.rx_hunt;
  assign e1_rx_state_5     = u_core.u_chip.g_eng[1].u_engine.both_low_w;
endmodule
