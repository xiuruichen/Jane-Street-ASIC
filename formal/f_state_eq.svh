// Every flop of one engine, compared between copies `a` and `b` (hierarchical references; slang resolves them).
// Used as the reset check (state after clear is independent of the power-up state) and as the strengthening
// invariant of the non-interference miter. A flop missing here is caught by the induction step (it would feed a
// listed flop or an output and break the equality), see docs/verification/formal.md.
// The line buffers' bits at or above their count and `front_q` while nothing is pending are don't-care (only the live
// bits are compared; the engine never reads the others).
// FIFO storage has no reset (only pointers and count do): its WORDS are compared only for the live slots, see
// `F_FIFO_WORDS_EQ` (the slots outside [rd, rd+count) are never observed).
`define F_STATE_EQ(a, b) ( \
    (a.exec_q == b.exec_q) && (a.inj_started_q == b.inj_started_q) && \
    (a.exec_sel_q == b.exec_sel_q) && (!a.exec_q || a.exec_word_q == b.exec_word_q) && \
    (a.running_q == b.running_q) && (a.step_pend_q == b.step_pend_q) && (a.stalled_q == b.stalled_q) && \
    (a.illegal_q == b.illegal_q) && (a.delay_left_q == b.delay_left_q) && \
    (a.x_q == b.x_q) && (a.y_q == b.y_q) && (a.isr_q == b.isr_q) && (a.osr_q == b.osr_q) && \
    (a.isr_cnt_q == b.isr_cnt_q) && (a.osr_cnt_q == b.osr_cnt_q) && (a.tmr_q == b.tmr_q) && \
    (a.matchv_q == b.matchv_q) && (a.matchm_q == b.matchm_q) && (a.out_q == b.out_q) && (a.oe_q == b.oe_q) && \
    (a.side_pins_q == b.side_pins_q) && (a.side_on_q == b.side_on_q) && (a.smask_sh_q == b.smask_sh_q) && \
    (a.ovf_q == b.ovf_q) && (a.irq_set_q == b.irq_set_q) && (a.irq_clr_q == b.irq_clr_q) && \
    (a.div_int_q == b.div_int_q) && (a.div_frac_q == b.div_frac_q) && \
    (a.div_cfg_int_q == b.div_cfg_int_q) && (a.div_cfg_frac_q == b.div_cfg_frac_q) && \
    (a.wrap_bottom_q == b.wrap_bottom_q) && (a.wrap_top_q == b.wrap_top_q) && (a.wrap_en_q == b.wrap_en_q) && \
    (a.in_base_q == b.in_base_q) && (a.jmp_pin_q == b.jmp_pin_q) && (a.out_base_q == b.out_base_q) && \
    (a.set_base_q == b.set_base_q) && (a.side_base_q == b.side_base_q) && \
    (a.out_count_q == b.out_count_q) && (a.set_count_q == b.set_count_q) && (a.side_count_q == b.side_count_q) && \
    (a.in_shr_q == b.in_shr_q) && (a.out_shr_q == b.out_shr_q) && (a.autopush_q == b.autopush_q) && \
    (a.autopull_q == b.autopull_q) && (a.push_thr_q == b.push_thr_q) && (a.pull_thr_q == b.pull_thr_q) && \
    (a.u_fetch.pc_q == b.u_fetch.pc_q) && (a.u_fetch.ir_q == b.u_fetch.ir_q) && \
    (a.u_fetch.blk_q == b.u_fetch.blk_q) && (a.u_fetch.go_q == b.u_fetch.go_q) && (a.u_div.acc_q == b.u_div.acc_q) && \
    (a.u_txf.rd_q == b.u_txf.rd_q) && (a.u_txf.wr_q == b.u_txf.wr_q) && (a.u_txf.count_q == b.u_txf.count_q) && \
    (a.u_rxf.rd_q == b.u_rxf.rd_q) && (a.u_rxf.wr_q == b.u_rxf.wr_q) && (a.u_rxf.count_q == b.u_rxf.count_q) && \
    (a.crc_en_q == b.crc_en_q) && (a.crc_bank_q == b.crc_bank_q) && (a.cp_cnt_q == b.cp_cnt_q) && \
    (a.front_q == b.front_q) && (a.rs_prev_q == b.rs_prev_q) && (a.prev_in_q == b.prev_in_q) && \
    (a.hc_q == b.hc_q) && (a.lsh_en_q == b.lsh_en_q) && (a.lsh_diff_q == b.lsh_diff_q) && (a.lsh_p_q == b.lsh_p_q) && \
    (a.lsh_n_q == b.lsh_n_q) && (a.lsh_rel_q == b.lsh_rel_q) && (a.lsh_base_q == b.lsh_base_q) && \
    (a.u_crc_ra.reg_q == b.u_crc_ra.reg_q) && (a.u_crc_rb.reg_q == b.u_crc_rb.reg_q) && \
    (a.u_lcfg.tcfg_q == b.u_lcfg.tcfg_q) && (a.u_lcfg.rcfg_q == b.u_lcfg.rcfg_q) && (a.u_lcfg.rs_r == b.u_lcfg.rs_r) && \
    (a.u_lcfg.ten_r == b.u_lcfg.ten_r) && (a.u_lcfg.ren_r == b.u_lcfg.ren_r) && (a.u_lcfg.fen_r == b.u_lcfg.fen_r) && \
    (a.u_lcfg.fp_r == b.u_lcfg.fp_r) && (a.u_lcfg.fn_r == b.u_lcfg.fn_r) && (a.u_lcfg.frel_r == b.u_lcfg.frel_r) && \
    (((a.u_ltx.buf_q ^ b.u_ltx.buf_q) & 32'((64'd1 << a.u_ltx.cnt_q) - 64'd1)) == 32'd0) && (a.u_ltx.cnt_q == b.u_ltx.cnt_q) && (a.u_ltx.f_act_q == b.u_ltx.f_act_q) && \
    (a.u_ltx.f_pend_q == b.u_ltx.f_pend_q) && (a.u_ltx.half_q == b.u_ltx.half_q) && (a.u_ltx.lvl_q == b.u_ltx.lvl_q) && \
    (a.u_ltx.ones_q == b.u_ltx.ones_q) && (a.u_ltx.out_n_q == b.u_ltx.out_n_q) && (a.u_ltx.out_p_q == b.u_ltx.out_p_q) && \
    (a.u_ltx.second_q == b.u_ltx.second_q) && (a.u_ltx.sent_q == b.u_ltx.sent_q) && (a.u_ltx.sp_q == b.u_ltx.sp_q) && \
    (a.u_ltx.unf_q == b.u_ltx.unf_q) && \
    (a.u_lrx.bl_q == b.u_lrx.bl_q) && (((a.u_lrx.buf_q ^ b.u_lrx.buf_q) & 32'((64'd1 << a.u_lrx.cnt_q) - 64'd1)) == 32'd0) && (a.u_lrx.cle_q == b.u_lrx.cle_q) && \
    (a.u_lrx.cnt_q == b.u_lrx.cnt_q) && (a.u_lrx.cse_q == b.u_lrx.cse_q) && (a.u_lrx.f_le_q == b.u_lrx.f_le_q) && \
    (a.u_lrx.f_ovf_q == b.u_lrx.f_ovf_q) && (a.u_lrx.f_se_q == b.u_lrx.f_se_q) && (a.u_lrx.first_q == b.u_lrx.first_q) && \
    (a.u_lrx.hunt_q == b.u_lrx.hunt_q) && (a.u_lrx.ones_q == b.u_lrx.ones_q) && (a.u_lrx.prev_q == b.u_lrx.prev_q) && \
    (a.u_lrx.slot_q == b.u_lrx.slot_q) )

// live FIFO words equal (FIFO depth 2; the engine default)
`define F_FIFO_WORDS_EQ(a, b, f, k) \
    (!(k < a.f.count_q) || (a.f.mem[1'(a.f.rd_q + k)] == b.f.mem[1'(b.f.rd_q + k)]))

// FIFO bookkeeping is consistent: count in range, write pointer = read pointer + count (mod DEPTH, DEPTH = 2)
`define F_FIFO_PTR_OK(a, f) ( (a.f.count_q <= 2'd2) && (1'(a.f.wr_q - a.f.rd_q) == a.f.count_q[0]) )

// Congruence of the combinational leaf modules: equal inputs give equal outputs. This holds for any combinational
// module (it is a function of its inputs), so assuming it restricts nothing; it hands the solver the lemma that it
// would otherwise have to derive by bit-blasting two identical shifters/adders (the cause of the F1a timeout).
// The leaf modules are checked to hold no state by `select -assert-none` in the sby script.
`define F_CONGR(a, b) ( \
    (!(a.u_shift.v == b.u_shift.v && a.u_shift.fill == b.u_shift.fill && a.u_shift.amt == b.u_shift.amt && \
       a.u_shift.rev_in == b.u_shift.rev_in && a.u_shift.rev_out == b.u_shift.rev_out) || \
       (a.u_shift.y == b.u_shift.y && a.u_shift.lo == b.u_shift.lo)) && \
    (!(a.u_rot.pins == b.u_rot.pins && a.u_rot.base == b.u_rot.base) || (a.u_rot.y == b.u_rot.y)) && \
    (!(a.u_alu_add.a == b.u_alu_add.a && a.u_alu_add.b == b.u_alu_add.b && a.u_alu_add.cin == b.u_alu_add.cin) || \
       (a.u_alu_add.sum == b.u_alu_add.sum)) && \
    (!(a.u_wr.val == b.u_wr.val && a.u_wr.base == b.u_wr.base && a.u_wr.n == b.u_wr.n) || \
       (a.u_wr.bits == b.u_wr.bits && a.u_wr.mask == b.u_wr.mask)) && \
    (!(a.u_side.val == b.u_side.val && a.u_side.base == b.u_side.base && a.u_side.n == b.u_side.n) || \
       (a.u_side.bits == b.u_side.bits && a.u_side.mask == b.u_side.mask)) && \
    (!(a.u_crc_core.reg_in == b.u_crc_core.reg_in && a.u_crc_core.width == b.u_crc_core.width && \
       a.u_crc_core.poly == b.u_crc_core.poly && a.u_crc_core.xorout == b.u_crc_core.xorout && \
       a.u_crc_core.residue == b.u_crc_core.residue && a.u_crc_core.refout == b.u_crc_core.refout && \
       a.u_crc_core.bit_in == b.u_crc_core.bit_in && a.u_crc_core.w_ld == b.u_crc_core.w_ld && \
       a.u_crc_core.init_ld == b.u_crc_core.init_ld) || \
       (a.u_crc_core.step_val == b.u_crc_core.step_val && a.u_crc_core.ld_val == b.u_crc_core.ld_val && \
        a.u_crc_core.result == b.u_crc_core.result && a.u_crc_core.ok == b.u_crc_core.ok)) )
