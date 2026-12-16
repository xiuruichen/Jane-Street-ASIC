// Shared CRC logic of one engine (both banks): serial step, reload value, value() and CRC_OK for the ACTIVE bank.
// Mirrors sw/polyglot/crc.py Crc (feed_bit, reset, value, ok). Parameters are inputs (regmap owns them):
// `width/poly/xorout/residue/refout` are the active bank's; `w_ld/init_ld` are whatever is being loaded into a
// register this clk: the active bank's init for CRC RESET, or the written bank's EFFECTIVE (post-write) values
// for a host reload (Engine.reconfigure). refin is not needed here: it only orders bits fed/emitted by the engine.
// width >= 32 means 32; 0 gives an empty mask (undefined in the model).
module crc_core (
    input  logic [31:0] reg_in,     // active bank's register
    input  logic [5:0]  width,
    input  logic [31:0] poly,
    input  logic [31:0] xorout,
    input  logic [31:0] residue,
    input  logic        refout,
    input  logic        bit_in,
    input  logic [5:0]  w_ld,
    input  logic [31:0] init_ld,
    output logic [31:0] step_val,
    output logic [31:0] ld_val,
    output logic [31:0] result,
    output logic        ok
);
  logic [31:0] m, m_ld;
  for (genvar i = 0; i < 32; i++) begin : g_mask
    assign m[i]    = width[5] | (6'(i) < width);
    assign m_ld[i] = w_ld[5] | (6'(i) < w_ld);
  end
  wire [4:0]  msb_idx = width[5] ? 5'd31 : (width[4:0] - 5'd1);
  wire        fb      = reg_in[msb_idx] ^ bit_in;
  assign step_val = ((reg_in << 1) ^ (fb ? poly : 32'd0)) & m;
  assign ld_val   = init_ld & m_ld;

  logic [31:0] rev32;
  for (genvar i = 0; i < 32; i++) begin : g_rev
    assign rev32[i] = reg_in[31-i];
  end
  wire [4:0]  rsh   = 5'd0 - width[4:0];  // 32 - width (width 32 -> 0)
  wire [31:0] rev_w = rev32 >> rsh;
  wire [31:0] v_pre = refout ? rev_w : reg_in;
  assign result = (v_pre ^ xorout) & m;
  assign ok     = ((poly & m) != 32'd0) && (((reg_in ^ residue) & m) == 32'd0);
endmodule
