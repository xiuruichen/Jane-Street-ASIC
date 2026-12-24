// Replays recorded pins into the routed netlist with real delays (see README.md).
//
// Rising clock edge of cycle k: PE(k) = T/2 + k*T.
//   The inputs of cycle k change at PE(k-1) + IN_DLY, as set_input_delay in the timing constraints says.
//   The outputs of cycle k are compared at PE(k+1) - OUT_DLY, as set_output_delay says.
// 8 cycles of reset and 8 idle cycles come first, as in test/gl/replay.cpp, so that the replay starts on slot 0 of the
// shared-memory schedule. An X at an output counts as a mismatch.
`timescale 1ps/1ps
module tb;
  parameter PRE = 16;
  integer T, IN_DLY, OUT_DLY, n, cycles, k, s, errors, fd;
  reg clk, rst_n;
  reg [7:0] ui_in, uio_in;
  wire [7:0] uo_out, uio_out, uio_oe;
  reg [39:0] vec [0:1048575];     // ui_in, uio_in, uo_out, uio_out, uio_oe
  reg [1023:0] path;

  tt_um_lyrebird dut (.clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui_in), .uio_in(uio_in),
                      .uo_out(uo_out), .uio_out(uio_out), .uio_oe(uio_oe));

  initial $sdf_annotate("corner.sdf", dut);

  initial begin
    if (!$value$plusargs("T=%d", T)) T = 16670;
    if (!$value$plusargs("IN_DLY=%d", IN_DLY)) IN_DLY = 3334;
    if (!$value$plusargs("OUT_DLY=%d", OUT_DLY)) OUT_DLY = 3334;
    if (!$value$plusargs("vectors=%s", path)) begin $display("RESULT no vectors"); $finish; end
    fd = $fopen(path, "r");
    if ($fscanf(fd, "%d", n) != 1 || n < 1 || n > 1048576) begin $display("RESULT bad vectors"); $finish; end
    for (k = 0; k < n; k = k + 1)
      if ($fscanf(fd, "%h", vec[k]) != 1) begin $display("RESULT short vectors"); $finish; end
    $fclose(fd);
    cycles = PRE + n;
    clk = 0; rst_n = 1; ui_in = 8'h40; uio_in = 0;
    #1000 rst_n = 0;
    -> go;
  end
  event go;

  // Clock. PE(0) is T/2 after `go`.
  time t0;
  initial begin
    @go t0 = $time;
    forever begin #(T/2) clk = 1; #(T - T/2) clk = 0; end
  end

  integer c;
  initial begin
    @go;
    for (c = 1; c < cycles; c = c + 1) begin
      #(t0 + (c - 1) * T + T/2 + IN_DLY - $time);
      if (c == 8) rst_n = 1;
      if (c >= PRE) begin ui_in = vec[c - PRE][39:32]; uio_in = vec[c - PRE][31:24]; end
    end
  end

  initial begin
    errors = 0;
    @go;
    for (s = PRE; s < cycles; s = s + 1) begin
      #(t0 + s * T + T/2 + T - OUT_DLY - $time);
      if ({uo_out, uio_out, uio_oe} !== vec[s - PRE][23:0]) begin
        errors = errors + 1;
        if (errors <= 5) $display("MISMATCH clk %0d time %0t: got %h want %h", s - PRE, $time,
                                  {uo_out, uio_out, uio_oe}, vec[s - PRE][23:0]);
        if (errors == 200) begin n = s - PRE + 1; s = cycles; end      // clearly broken: a negative control
      end
    end
    $display("MEMORY imem0 %0d reads %0d writes, imem1 %0d reads %0d writes, dmem %0d reads %0d writes",
             rd[0], wr[0], rd[1], wr[1], rd[2], wr[2]);
    $display("RESULT clocks=%0d mismatches=%0d period=%0d", n, errors, T);
    $finish;
  end

  // How much each memory macro was used, so that a claim about its delays and checks has something behind it.
  integer rd [0:2], wr [0:2];
  integer mi;
  initial for (mi = 0; mi < 3; mi = mi + 1) begin rd[mi] = 0; wr[mi] = 0; end
  task used(input integer m, input men, input ren, input wen);
    if (s >= PRE && men === 1'b1) begin
      if (ren === 1'b1) rd[m] = rd[m] + 1;
      if (wen === 1'b1) wr[m] = wr[m] + 1;
    end
  endtask
  always @(posedge dut.\core.imem0 .A_CLK) used(0, dut.\core.imem0 .A_MEN, dut.\core.imem0 .A_REN, dut.\core.imem0 .A_WEN);
  always @(posedge dut.\core.imem1 .A_CLK) used(1, dut.\core.imem1 .A_MEN, dut.\core.imem1 .A_REN, dut.\core.imem1 .A_WEN);
  always @(posedge dut.\core.dmem .A_CLK) used(2, dut.\core.dmem .A_MEN, dut.\core.dmem .A_REN, dut.\core.dmem .A_WEN);
endmodule
