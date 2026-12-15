// Active-bank select for the shared crc_core: picks bank a/b register and parameters (bank = CRC_CTL[0]).
// This sits between the regmap's stored parameters and crc_core; it is counted in the CRC area.
module crc_actmux (
    input  logic        bank,
    input  logic [31:0] crc_a,
    input  logic [15:0] crc_b,   // bank B is at most 16 bits wide
    input  logic [5:0]  width_a, width_b,
    input  logic        refout_a, refout_b,
    input  logic [31:0] poly_a, init_a, xorout_a, residue_a,
    input  logic [15:0] poly_b, init_b, xorout_b, residue_b,
    output logic [31:0] crc, poly, init, xorout, residue,
    output logic [5:0]  width,
    output logic        refout
);
  assign crc    = bank ? {16'd0, crc_b} : crc_a;
  assign width   = bank ? width_b : width_a;
  assign refout  = bank ? refout_b : refout_a;
  assign poly    = bank ? {16'd0, poly_b} : poly_a;
  assign init    = bank ? {16'd0, init_b} : init_a;
  assign xorout  = bank ? {16'd0, xorout_b} : xorout_a;
  assign residue = bank ? {16'd0, residue_b} : residue_a;
endmodule
