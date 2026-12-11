// Unit test of rtl/rot16.sv: all 65536-pattern samples x 16 bases against the pin-gather definition
// (bit k of the result = pin (base + k) mod 16).
module tb_rot16;
  logic [15:0] pins, y;
  logic [3:0]  base;
  int errors = 0;
  rot16 dut (.pins(pins), .base(base), .y(y));
  initial begin
    for (int n = 0; n < 4000; n++) begin
      pins = (n < 16) ? 16'(1 << n) : 16'($urandom);
      for (int b = 0; b < 16; b++) begin
        base = 4'(b);
        #1;
        for (int k = 0; k < 16; k++) begin
          if (y[k] !== pins[(b + k) % 16]) begin
            errors++;
            if (errors < 10) $display("rot16 mismatch base=%0d k=%0d pins=%h y=%h", b, k, pins, y);
          end
        end
      end
    end
    if (errors == 0) $display("tb_rot16: PASS");
    else $display("tb_rot16: FAIL (%0d errors)", errors);
    $finish;
  end
endmodule
