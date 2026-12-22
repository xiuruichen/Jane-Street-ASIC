// Differential test of rtl/divider.sv against a behavioural reference (integer arithmetic, 64 bit), added for the
// mutation campaign (scripts/mutgen, run 49708191223): the chip lockstep never ran a period above 2^23 (so acc bit 23
// and the 24-bit truncation were unchecked) and never watched `tick` while `run` was low.
// Reference: period = div_int<2 ? 512 : div_int*256+div_frac; each clk with run: sum=acc+256; tick = allow && sum>=period;
// acc = tick ? sum-period : sum; clear/acc_clr zero acc and win; with run low acc holds and tick is 0; with allow low
// the accumulator keeps counting and the tick is due on the next allowed clk (pipelined-fetch guard).
// A clk with run and resync_edge never ticks and sets acc to (period >> 1) + 128 (docs/isa.md, RESYNC centring ruling).
module tb_divider;
  logic clk = 0, clear = 0, run = 0, acc_clr = 0, resync_edge = 0, allow = 1;
  logic [15:0] div_int = 0;
  logic [7:0]  div_frac = 0;
  logic        tick;
  logic [23:0] acc;
  divider dut (.*);

  longint unsigned racc = 0;
  int errors = 0, ticks = 0, hi_acc = 0, idle_hits = 0, deferred = 0, resyncs = 0, resync_hits = 0;

  task automatic step();
    longint unsigned period, sum;
    logic exp_tick;
    period = (div_int < 2) ? 512 : (longint'(div_int) * 256 + div_frac);
    sum = racc + 256;
    exp_tick = run && allow && !resync_edge && (sum >= period);
    #1;  // combinational outputs settle before the edge
    if (tick !== exp_tick || acc !== racc[23:0]) begin
      errors++;
      if (errors < 10) $display("divider mismatch: int=%0d frac=%0d run=%b tick=%b exp=%b acc=%h exp=%h",
                                div_int, div_frac, run, tick, exp_tick, acc, racc[23:0]);
    end
    if (!run && sum >= period) idle_hits++;
    if (run && !allow && sum >= period) deferred++;
    if (run && resync_edge) resyncs++;
    if (run && allow && resync_edge && sum >= period) resync_hits++;
    if (tick) ticks++;
    if (acc[23]) hi_acc++;
    if (clear || acc_clr) racc = 0;
    else if (run && resync_edge) racc = (period >> 1) + 128;
    else if (run) racc = exp_tick ? sum - period : sum;
    #1 clk = 1; #1 clk = 0;
  endtask

  initial begin
    // 1. config classes with run toggling: tick must stay 0 while idle even when sum >= period
    for (int c = 0; c < 6; c++) begin
      case (c)
        0: begin div_int = 0; div_frac = 0; end
        1: begin div_int = 1; div_frac = 0; end
        2: begin div_int = 3; div_frac = 8'h80; end
        3: begin div_int = 16'h8000; div_frac = 0; end
        4: begin div_int = 16'hFFFF; div_frac = 8'hFF; end
        5: begin div_int = 16'h0200; div_frac = 8'h01; end
      endcase
      clear = 1; run = 0; step(); clear = 0;
      for (int n = 0; n < 40; n++) begin run = (n % 3 != 0); step(); end
      run = 0; for (int n = 0; n < 8; n++) step();
    end
    // 2. long run at periods above 2^23 so the accumulator reaches bit 23
    for (int c = 0; c < 4; c++) begin
      div_int = (c == 0) ? 16'hFFFF : (c == 1) ? 16'h8000 : (c == 2) ? 16'hC001 : 16'h7FFF;
      div_frac = (c == 3) ? 8'hFF : 8'(8'h13 * c);
      clear = 1; run = 1; step(); clear = 0;
      for (int n = 0; n < 140000; n++) begin
        if (n % 40000 == 39999) begin run = 0; step(); step(); run = 1; end
        step();
      end
    end
    // 2b. period lowered under a high accumulator (SETR DIV while running): the subtraction result keeps bit 23
    for (int c = 0; c < 6; c++) begin
      div_int = 16'hF000; div_frac = 8'h00;
      clear = 1; run = 1; step(); clear = 0;
      for (int n = 0; n < 40000; n++) step();      // acc climbs past 2^23 without a tick
      div_int = (c < 3) ? 16'(c) : 16'(16'h0100 * c); div_frac = 8'(c * 37);
      for (int n = 0; n < 200; n++) step();
    end
    // 3. random configs, random run / acc_clr / clear / resync
    for (int seg = 0; seg < 400; seg++) begin
      case ($urandom_range(0, 3))
        0: div_int = 16'($urandom_range(0, 3));
        1: div_int = 16'($urandom_range(0, 300));
        2: div_int = 16'($urandom);
        3: div_int = 16'($urandom) | 16'h8000;
      endcase
      div_frac = 8'($urandom);
      for (int n = 0; n < 400; n++) begin
        run = ($urandom_range(0, 9) != 0);
        acc_clr = ($urandom_range(0, 40) == 0);
        clear = ($urandom_range(0, 80) == 0);
        resync_edge = ($urandom_range(0, 7) == 0);
        allow = ($urandom_range(0, 3) != 0);
        step();
      end
      acc_clr = 0; clear = 0; allow = 1; resync_edge = 0;
    end
    if (ticks < 1000 || hi_acc < 1000 || idle_hits < 50 || deferred < 50 || resyncs < 1000 || resync_hits < 50) begin
      $display("tb_divider: FAIL (stimulus too weak: ticks=%0d hi_acc=%0d idle_hits=%0d deferred=%0d resyncs=%0d resync_hits=%0d)",
               ticks, hi_acc, idle_hits, deferred, resyncs, resync_hits);
      errors++;
    end
    if (errors == 0) $display("tb_divider: PASS (ticks=%0d hi_acc=%0d idle_hits=%0d deferred=%0d resyncs=%0d resync_hits=%0d)",
               ticks, hi_acc, idle_hits, deferred, resyncs, resync_hits);
    else $display("tb_divider: FAIL (%0d errors)", errors);
    $finish;
  end
endmodule
