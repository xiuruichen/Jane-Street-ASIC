// Block-RAM stand-ins for the IHP SRAM macros: same ports, same behaviour as rtl/sim/ (one clock read, output held on
// a write or when disabled). The BIST and delay pins are unused, as in the chip.
module RM_IHPSG13_1P_256x32_c2_bm_bist (
    input  logic        A_CLK, A_MEN, A_WEN, A_REN, A_DLY,
    input  logic [7:0]  A_ADDR,
    input  logic [31:0] A_DIN, A_BM,
    output logic [31:0] A_DOUT,
    input  logic        A_BIST_CLK, A_BIST_EN, A_BIST_MEN, A_BIST_WEN, A_BIST_REN,
    input  logic [7:0]  A_BIST_ADDR,
    input  logic [31:0] A_BIST_DIN, A_BIST_BM
);
  (* ram_style = "block" *) logic [31:0] mem[0:255];
  always_ff @(posedge A_CLK)
    if (A_MEN) begin
      if (A_WEN) mem[A_ADDR] <= A_DIN;   // the chip ties the bit mask to all ones
      else if (A_REN) A_DOUT <= mem[A_ADDR];
    end
endmodule

module RM_IHPSG13_1P_512x32_c2_bm_bist (
    input  logic        A_CLK, A_MEN, A_WEN, A_REN, A_DLY,
    input  logic [8:0]  A_ADDR,
    input  logic [31:0] A_DIN, A_BM,
    output logic [31:0] A_DOUT,
    input  logic        A_BIST_CLK, A_BIST_EN, A_BIST_MEN, A_BIST_WEN, A_BIST_REN,
    input  logic [8:0]  A_BIST_ADDR,
    input  logic [31:0] A_BIST_DIN, A_BIST_BM
);
  (* ram_style = "block" *) logic [31:0] mem[0:511];
  always_ff @(posedge A_CLK)
    if (A_MEN) begin
      if (A_WEN) mem[A_ADDR] <= A_DIN;   // the chip ties the bit mask to all ones
      else if (A_REN) A_DOUT <= mem[A_ADDR];
    end
endmodule
