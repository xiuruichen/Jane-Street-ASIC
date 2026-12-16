// Active-bank select for the shared crc_core: picks bank a/b register and parameters (bank = CRC_CTL[0]).
// This sits between the regmap's stored parameters and crc_core; it is counted in the CRC area.
module crc_actmux (
    input  logic        bank,
    input  logic [31:0] crc_a, crc_b,
    input  logic [5:0]  width_a, width_b,
    input  logic        refout_a, refout_b,
    input  logic [31:0] poly_a, poly_b, init_a, init_b, xorout_a, xorout_b, residue_a, residue_b,
    output logic [31:0] crc, poly, init, xorout, residue,
    output logic [5:0]  width,
    output logic        refout
);
  assign crc     = bank ? crc_b : crc_a;
  assign width   = bank ? width_b : width_a;
  assign refout  = bank ? refout_b : refout_a;
  assign poly    = bank ? poly_b : poly_a;
  assign init    = bank ? init_b : init_a;
  assign xorout  = bank ? xorout_b : xorout_a;
  assign residue = bank ? residue_b : residue_a;
endmodule
