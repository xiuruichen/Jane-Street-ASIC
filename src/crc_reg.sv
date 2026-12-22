// CRC bank register (module crc_reg): one of the two per-engine CRC registers (crc_a, crc_b). Mirrors the register half of
// sw/lyrebird/crc.py class Crc. All configuration (width, poly, init, xorout, residue, refin, refout) lives in the
// regmap (single owner) and the next-state / result / CRC_OK logic is the shared crc_core (only the ACTIVE bank
// is ever stepped, reset or read: sw/lyrebird/engine.py:153-154 `crc` property, engine_ops.py:82, 135, 186, 301,
// 310; the inactive bank is only touched by the host reload, engine.py:129-131, and the raw snapshot, :187).
// Priority in one clk: ld > st. `ld_val` is init & mask (from crc_core.ld_val), `st_val` crc_core.step_val.
module crc_reg #(
    parameter int W = 32
) (
    input  logic        clk,
    input  logic        clear,
    input  logic        ld,
    input  logic [W-1:0] ld_val,
    input  logic        st,
    input  logic [W-1:0] st_val,
    output logic [W-1:0] crc
);
  logic [W-1:0] reg_q;
  always_ff @(posedge clk) begin
    if (clear)   reg_q <= '0;
    else if (ld) reg_q <= ld_val;
    else if (st) reg_q <= st_val;
  end
  assign crc = reg_q;
endmodule
