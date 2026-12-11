// Every flop of one engine, compared between copies `a` and `b` (hierarchical references; slang resolves them).
// Used as the reset check (state after clear is independent of the power-up state) and as the strengthening
// invariant of the non-interference miter. A flop missing here is caught by the induction step (it would feed a
// listed flop or an output and break the equality), see docs/verification/formal.md.
`define F_STATE_EQ(a, b) ( \
    (a.running_q == b.running_q) && (a.step_pend_q == b.step_pend_q) && (a.stalled_q == b.stalled_q) && \
    (a.illegal_q == b.illegal_q) && (a.delay_left_q == b.delay_left_q) && \
    (a.x_q == b.x_q) && (a.y_q == b.y_q) && (a.isr_q == b.isr_q) && (a.osr_q == b.osr_q) && \
    (a.isr_cnt_q == b.isr_cnt_q) && (a.osr_cnt_q == b.osr_cnt_q) && (a.tmr_q == b.tmr_q) && \
    (a.matchv_q == b.matchv_q) && (a.matchm_q == b.matchm_q) && (a.out_q == b.out_q) && (a.oe_q == b.oe_q) && \
    (a.side_pins_q == b.side_pins_q) && (a.side_on_q == b.side_on_q) && (a.smask_sh_q == b.smask_sh_q) && \
    (a.div_int_q == b.div_int_q) && (a.div_frac_q == b.div_frac_q) && \
    (a.div_cfg_int_q == b.div_cfg_int_q) && (a.div_cfg_frac_q == b.div_cfg_frac_q) && \
    (a.wrap_bottom_q == b.wrap_bottom_q) && (a.wrap_top_q == b.wrap_top_q) && (a.wrap_en_q == b.wrap_en_q) && \
    (a.in_base_q == b.in_base_q) && (a.jmp_pin_q == b.jmp_pin_q) && (a.out_base_q == b.out_base_q) && \
    (a.set_base_q == b.set_base_q) && (a.side_base_q == b.side_base_q) && \
    (a.out_count_q == b.out_count_q) && (a.set_count_q == b.set_count_q) && (a.side_count_q == b.side_count_q) && \
    (a.in_shr_q == b.in_shr_q) && (a.out_shr_q == b.out_shr_q) && (a.autopush_q == b.autopush_q) && \
    (a.autopull_q == b.autopull_q) && (a.push_thr_q == b.push_thr_q) && (a.pull_thr_q == b.pull_thr_q) && \
    (a.u_fetch.pc_q == b.u_fetch.pc_q) && (a.u_div.acc_q == b.u_div.acc_q) )
