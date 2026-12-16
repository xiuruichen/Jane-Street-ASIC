// F1a (a): timing contract of the engine, for ANY program. Attached to `engine` with `bind`; rtl/ is untouched.
// IMEM is a free input (imem_q is a fresh arbitrary word every clk), so every instruction sequence is covered,
// including ones no memory could produce (a word that changes under a stalled pc): a strictly stronger claim.
//
// Contract (docs/isa.md "Timing"): an instruction that completes at divider tick t0 with delay d is followed by
// the next execute at the (1+d)-th `go` tick after t0, exactly. A stalling execute completes nothing, holds pc
// and consumes no delay. `ticks`/`d_exp` are an independent counter pair; the RTL's `delay_left_q` is tied to
// them by invariant T1.
module f_timing_chk (
    input logic                              clk,
    input logic                              clear,
    input logic                              host_restart,
    input logic                              go,
    input logic                              fetch_ok,
    input logic                              execute,
    input logic                              stall_now,
    input logic                              adv,
    input logic                              exec_q,
    input logic [isa_pkg::ISA_DELAY_W-1:0]   delay_left_q,
    input logic [isa_pkg::ISA_DELAY_W-1:0]   i_delay,
    input logic [isa_pkg::ISA_IMEM_AW-1:0]   f_pc
);
  localparam int DW = isa_pkg::ISA_DELAY_W;

  // `valid_q`: a clear has been seen (the design starts in an arbitrary state; the proof starts at reset)
  logic          valid_q = 1'b0;
  logic [DW-1:0] ticks_q = '0;     // go ticks since the last completion (not counting the completing tick)
  logic [DW-1:0] d_exp_q = '0;     // delay of the last completed instruction
  // past-cycle shadows for T3
  logic          p_stall_q = 1'b0; // previous clk was an execute that stalled, with no restart or clear
  logic [isa_pkg::ISA_IMEM_AW-1:0] p_pc_q = '0;
  logic          last_stall_q = 1'b0; // the last execute stalled (ticks are 2 clks apart now, so p_stall_q is never followed by a go)
  logic          p_go_q = 1'b0;    // previous clk was a tick (pipelined fetch guard)

  always_ff @(posedge clk) begin
    p_stall_q <= 1'b0;
    p_go_q    <= clear ? 1'b0 : go;
    if (clear) begin
      valid_q <= 1'b1;
      ticks_q <= '0;
      d_exp_q <= '0;
      last_stall_q <= 1'b0;
    end else if (host_restart) begin
      ticks_q <= '0;           // restart zeroes delay_left and the stall
      d_exp_q <= '0;
    end else begin
      if (go && adv) begin
        ticks_q <= '0;
        d_exp_q <= exec_q ? '0 : i_delay; // ISA inject(word): ignore encoded delay
      end else if (go && !execute) begin
        ticks_q <= ticks_q + DW'(1);
      end
      p_stall_q <= execute && stall_now;
      if (execute) last_stall_q <= stall_now;
      p_pc_q    <= f_pc;
    end
  end

  always_comb begin
    if (valid_q && !clear) begin
      // T1 (strengthening invariant): the RTL's remaining delay is what the counters say is left
      assert (ticks_q <= d_exp_q);
      assert (32'(ticks_q) + 32'(delay_left_q) == 32'(d_exp_q));
      // T2 (retire timing): an execute happens on exactly the (1 + d)-th go tick after the last completion
      if (go) assert (execute == (ticks_q == d_exp_q));
      // T4 (pipelined fetch, docs/isa.md): ticks never land on adjacent clks, and a tick needs the fetch to be valid
      assert (!(go && p_go_q));
      if (go) assert (fetch_ok);
      // T2b: no go tick, no execute
      if (!go) assert (!execute);
      // T3 (stall): a stalled execute completes nothing...
      if (execute && stall_now) assert (!adv);
      // ...and the clk after it (no restart/clear in between) delay is still 0 and pc is held
      if (p_stall_q) begin
        assert (delay_left_q == '0);
        assert (f_pc == p_pc_q);
      end
    end
  end

  // vacuity: the proof must be able to see a stall, a non-trivial delay and a stall that ends
  always_comb begin
    cover (valid_q && !clear && go && execute && stall_now);
    cover (valid_q && !clear && go && adv && !exec_q && i_delay == '1);
    cover (valid_q && !clear && !host_restart && go && adv && exec_q && i_delay == '1);
    cover (valid_q && !clear && last_stall_q && go && adv && i_delay != '0);
    cover (valid_q && !clear && go && delay_left_q == DW'(3));
  end
endmodule

bind engine f_timing_chk u_f_timing (.*);
