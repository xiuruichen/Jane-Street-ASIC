`timescale 1ns/1ps
module mapped;
  reg clk = 0, rst_n = 0;
  reg [7:0] ui_in = 64;
  wire [7:0] uo_out, uio_out, uio_oe;
  polyglot_top dut (.clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui_in),
                    .uio_in(8'd0), .uo_out(uo_out), .uio_out(uio_out), .uio_oe(uio_oe));
  task tick;
    begin #8 clk = 1; #8 clk = 0; #1; end
  endtask
  integer fd, expected, count = 0;
  reg [31:0] vector;
  reg [1023:0] path;
  initial begin
    if (!$value$plusargs("vectors=%s", path)) $fatal(1, "Missing vectors");
    fd = $fopen(path, "r");
    if (!fd) $fatal(1, "Cannot read vectors");
    if ($fscanf(fd, "%d", expected) != 1 || expected < 50000) $fatal(1, "Invalid vector count");
    repeat (8) tick();
    rst_n = 1;
    repeat (8) tick();
    while ($fscanf(fd, "%h", vector) == 1) begin
      ui_in = vector[31:24];
      tick();
      if ({uo_out,uio_out,uio_oe} !== vector[23:0])
        $fatal(1, "cycle %0d expected %h got %h", count, vector[23:0], {uo_out,uio_out,uio_oe});
      count = count + 1;
    end
    if (!$feof(fd) || count != expected) $fatal(1, "Incomplete replay: %0d/%0d", count, expected);
    $display("PASS: %0d mapped IHP pin cycles", count);
    $finish;
  end
endmodule
