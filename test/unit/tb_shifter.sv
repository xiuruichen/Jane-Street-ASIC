// Unit test of rtl/shifter.sv (Verilator --binary --timing, no cocotb): every amount 0..2W-1 in every mode
// (right shift, rev_out, rev_in, left shift = rev_in + rev_out) against a behavioural reference, for W = 32 (the
// engine's width) and W = 8 (parameterization check). Amounts >= W are covered on purpose: they shift in `fill`
// bits and then zeros. Run: test/unit/run.sh
module tb_shifter;
  localparam int N = 400;
  int errors = 0;

  function automatic logic [63:0] rev64(input logic [63:0] x, input int w);
    logic [63:0] r;
    r = '0;
    for (int i = 0; i < w; i++) r[i] = x[w-1-i];
    return r;
  endfunction

  // reference: y = ({fill, v} >> amt)[w-1:0] (halves bit-reversed first when rev_in), then reversed when rev_out
  function automatic logic [63:0] ref_y(input int w, input logic [63:0] v, input logic [63:0] f, input int amt,
                                        input logic rev_in, input logic rev_out, input logic lo_only);
    logic [127:0] wide, t;
    logic [63:0] mask, y;
    mask = (64'd1 << w) - 64'd1;
    wide = rev_in ? ((128'(rev64(f, w)) << w) | 128'(rev64(v, w))) : ((128'(f & mask) << w) | 128'(v & mask));
    t = wide >> amt;
    y = t[63:0] & mask;
    if (rev_out && !lo_only) y = rev64(y, w);
    return y;
  endfunction

  logic [31:0] v32, f32, y32, lo32;
  logic [5:0]  a32;
  logic        ri32, ro32;
  shifter #(.W(32)) dut32 (.v(v32), .fill(f32), .amt(a32), .rev_in(ri32), .rev_out(ro32), .y(y32), .lo(lo32));

  logic [7:0] v8, f8, y8, lo8;
  logic [3:0] a8;
  logic       ri8, ro8;
  shifter #(.W(8)) dut8 (.v(v8), .fill(f8), .amt(a8), .rev_in(ri8), .rev_out(ro8), .y(y8), .lo(lo8));

  logic [63:0] lw;

  initial begin
    for (int n = 0; n < N; n++) begin
      v32 = $urandom; f32 = $urandom; v8 = $urandom; f8 = $urandom;
      if (n % 7 == 0) begin v32 = '1; v8 = '1; end
      if (n % 11 == 0) begin v32 = 32'h8000_0000; v8 = 8'h80; end
      for (int m = 0; m < 4; m++) begin
        ri32 = m[1]; ro32 = m[0]; ri8 = m[1]; ro8 = m[0];
        for (int a = 0; a < 64; a++) begin
          a32 = 6'(a);
          #1;
          if (y32 !== 32'(ref_y(32, 64'(v32), 64'(f32), a, ri32, ro32, 1'b0)) ||
              lo32 !== 32'(ref_y(32, 64'(v32), 64'(f32), a, ri32, ro32, 1'b1))) begin
            errors++;
            if (errors < 10) $display("W=32 mismatch amt=%0d rev_in=%b rev_out=%b v=%h fill=%h y=%h lo=%h", a, ri32, ro32, v32, f32, y32, lo32);
          end
        end
        for (int a = 0; a < 16; a++) begin
          a8 = 4'(a);
          #1;
          if (y8 !== 8'(ref_y(8, 64'(v8), 64'(f8), a, ri8, ro8, 1'b0)) ||
              lo8 !== 8'(ref_y(8, 64'(v8), 64'(f8), a, ri8, ro8, 1'b1))) begin
            errors++;
            if (errors < 10) $display("W=8 mismatch amt=%0d rev_in=%b rev_out=%b v=%h fill=%h y=%h lo=%h", a, ri8, ro8, v8, f8, y8, lo8);
          end
        end
      end
    end
    // left shift spelled out: rev_in = rev_out = 1 gives ({v, fill} << amt)[63:32] for amt 0..32
    for (int n = 0; n < 200; n++) begin
      v32 = $urandom; f32 = $urandom; ri32 = 1; ro32 = 1;
      for (int a = 0; a <= 32; a++) begin
        a32 = 6'(a);
        lw = {v32, f32} << a;
        #1;
        if (y32 !== lw[63:32]) begin
          errors++;
          if (errors < 10) $display("left-shift mismatch amt=%0d v=%h fill=%h y=%h exp=%h", a, v32, f32, y32, lw[63:32]);
        end
      end
    end
    if (errors == 0) $display("tb_shifter: PASS");
    else $display("tb_shifter: FAIL (%0d errors)", errors);
    $finish;
  end
endmodule
