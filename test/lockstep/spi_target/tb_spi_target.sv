// Differential test of rtl/spi_target.sv: the chip-facing shell must be a transparent wrapper of the decoder
// rtl/host_spi.sv (itself lockstep-verified against sw/polyglot/spi_target.py by test/lockstep/test_host_*.py through
// host_if). The same random SPI traffic (mode 0, SCK = clk/4, random commands and payloads, random mid-frame CS_n
// release, random clear) and random read-data inputs drive both; every output of the shell must equal the decoder's
// in every clk. Found by mutation testing: the chip lockstep drives the host back door, so no other test reaches the
// pin and read-data ports of spi_target. Prints "tb_spi_target: PASS" or FAIL.
module tb_spi_target;
  localparam int N = 2;
  logic clk = 0;
  always #5 clk = ~clk;

  logic        clear = 1, sck = 0, cs_n = 1, mosi = 0;
  logic [31:0] reg_rdata, status, rd_data;
  logic        rd_valid, rd_ok;
  // shell (DUT)
  logic        a_miso, a_op_valid, a_rd_req, a_wr_err;
  logic [7:0]  a_cmd;
  logic [1:0]  a_eng;
  logic [15:0] a_addr;
  logic [31:0] a_wdata;
  // reference decoder
  logic        b_miso, b_op_valid, b_rd_req, b_wr_err, b_cv, b_uv;
  logic [7:0]  b_cmd;
  logic [1:0]  b_eng;
  logic [15:0] b_addr;
  logic [31:0] b_wdata;

  spi_target #(.N(N)) dut (
      .clk(clk), .clear(clear), .sck(sck), .cs_n(cs_n), .mosi(mosi), .miso(a_miso), .op_valid(a_op_valid),
      .op_cmd(a_cmd), .op_eng(a_eng), .op_addr(a_addr), .op_wdata(a_wdata), .reg_rdata(reg_rdata), .status(status),
      .rd_data(rd_data), .rd_valid(rd_valid), .rd_ok(rd_ok), .rd_req(a_rd_req), .wr_err_set(a_wr_err));
  host_spi #(.N(N)) ref_ (
      .clk(clk), .clear(clear), .sck(sck), .cs_n(cs_n), .mosi(mosi), .miso(b_miso), .op_valid(b_op_valid),
      .op_cmd(b_cmd), .op_eng(b_eng), .op_addr(b_addr), .op_wdata(b_wdata), .commit_valid(b_cv), .unf_valid(b_uv),
      .reg_rdata(reg_rdata), .status(status), .rd_data(rd_data), .rd_valid(rd_valid), .rd_ok(rd_ok),
      .rd_req(b_rd_req), .wr_err_set(b_wr_err));

  int errors = 0, cycles = 0, ops = 0, reqs = 0, misos = 0, errs = 0;

  // inputs change right after the posedge; outputs are compared just before the next one
  always @(posedge clk) begin
    #1;
    reg_rdata <= $urandom;
    status    <= $urandom;
    rd_data   <= $urandom;
    rd_valid  <= ($urandom % 8) != 0;
    rd_ok     <= ($urandom % 8) != 0;
  end
  always @(negedge clk) begin
    cycles++;
    if (a_op_valid) ops++;
    if (a_rd_req) reqs++;
    if (a_miso) misos++;
    if (a_wr_err) errs++;
    if ({a_miso, a_op_valid, a_cmd, a_eng, a_addr, a_wdata, a_rd_req, a_wr_err} !==
        {b_miso, b_op_valid, b_cmd, b_eng, b_addr, b_wdata, b_rd_req, b_wr_err}) begin
      errors++;
      if (errors < 8) $display("mismatch at clk %0d: shell miso=%b op=%b cmd=%h eng=%0d addr=%h wdata=%h rd_req=%b err=%b; ref miso=%b op=%b cmd=%h eng=%0d addr=%h wdata=%h rd_req=%b err=%b",
                               cycles, a_miso, a_op_valid, a_cmd, a_eng, a_addr, a_wdata, a_rd_req, a_wr_err,
                               b_miso, b_op_valid, b_cmd, b_eng, b_addr, b_wdata, b_rd_req, b_wr_err);
    end
  end

  task automatic tick(int n);
    repeat (n) @(posedge clk);
    #1;   // drive 1 time unit after the edge: no race with the flops
  endtask

  task automatic send_bit(logic b);
    mosi = b;
    sck = 0; tick(2);
    sck = 1; tick(2);
  endtask

  task automatic send_byte(logic [7:0] v);
    for (int i = 7; i >= 0; i--) send_bit(v[i]);
  endtask

  initial begin
    tick(3);
    clear = 0;
    tick(2);
    for (int f = 0; f < 4000; f++) begin
      logic [7:0] cmd;
      int nb;
      cs_n = 0; sck = 0; tick(2 + $urandom % 3);
      cmd = (($urandom % 10) != 0) ? 8'(1 + $urandom % 10) : 8'($urandom);
      send_byte(cmd);
      nb = 2 + $urandom % 14;
      for (int i = 0; i < nb; i++) begin
        if (($urandom % 40) == 0) begin   // abort mid-byte
          for (int k = 0; k < $urandom % 8; k++) send_bit($urandom);
          break;
        end
        if (($urandom % 60) == 0) begin clear = 1; tick(1 + $urandom % 2); clear = 0; end   // clear in the middle of a frame
        send_byte(($urandom % 4 == 0) ? 8'($urandom % 2) : 8'($urandom));
      end
      sck = 0; tick(2 + $urandom % 3);
      cs_n = 1; tick(3 + $urandom % 3);
      if (($urandom % 50) == 0) begin clear = 1; tick(1 + $urandom % 3); clear = 0; end
    end
    tick(5);
    // the traffic must actually exercise every shell port, else a pass proves nothing
    if (ops < 500 || reqs < 200 || misos < 200 || errs < 5) begin
      $display("tb_spi_target: FAIL (stimulus too weak: ops=%0d rd_req=%0d miso_hi=%0d wr_err=%0d)", ops, reqs, misos, errs);
    end else if (errors == 0) begin
      $display("tb_spi_target: PASS (%0d clks, %0d ops, %0d rd_req, %0d miso highs, %0d wr_err)", cycles, ops, reqs, misos, errs);
    end else begin
      $display("tb_spi_target: FAIL (%0d mismatches)", errors);
    end
    $finish;
  end
endmodule
