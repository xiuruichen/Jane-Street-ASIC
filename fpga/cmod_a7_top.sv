// Digilent Cmod A7-35T wrapper: the tape-out top module, unchanged, behind a USB bridge, clocked from the 12 MHz oscillator.
// The two SRAM macros are replaced by block-RAM models with the same ports (sram_bram.sv). Nothing else differs.
module cmod_a7_top (
    input  logic       sysclk,    // 12 MHz
    input  logic [1:0] btn,       // btn[0] resets the chip
    output logic [1:0] led,       // led[0] = clock locked, led[1] = IRQ_OUT
    input  logic       uart_txd_in,   // from the PC, through the board's USB chip
    output logic       uart_rxd_out,
    input  logic [4:0] ui,        // P8-P12
    output logic [2:0] spi_mon,   // MOSI, CS_n, SCK of the host interface, for a logic analyzer
    output logic [7:0] uo,
    inout  wire  [7:0] uio
);
  parameter int CLK_MHZ = 40;     // 12 MHz * 60 = 720 MHz VCO, divided in steps of 1/8
  logic clk_mmcm, clk, fb, locked;
  MMCME2_ADV #(.CLKIN1_PERIOD(83.333), .CLKFBOUT_MULT_F(60.0), .CLKOUT0_DIVIDE_F(720.0 / CLK_MHZ), .DIVCLK_DIVIDE(1)) u_mmcm (
      .CLKIN1(sysclk), .CLKIN2(1'b0), .CLKINSEL(1'b1), .CLKFBIN(fb), .CLKFBOUT(fb), .CLKOUT0(clk_mmcm),
      .LOCKED(locked), .RST(1'b0), .PWRDWN(1'b0), .DADDR(7'd0), .DCLK(1'b0), .DEN(1'b0), .DI(16'd0), .DWE(1'b0),
      .PSCLK(1'b0), .PSEN(1'b0), .PSINCDEC(1'b0));
  BUFG u_bufg (.I(clk_mmcm), .O(clk));

  logic [3:0] rst_sync = '0;
  always_ff @(posedge clk) rst_sync <= {rst_sync[2:0], locked & ~btn[0]};

  logic [7:0] uio_in, uio_out, uio_oe;
  cmod_core #(.CLKS_PER_BIT(CLK_MHZ)) u_core (          // 1 Mbaud
      .clk(clk), .rst_n(rst_sync[3]), .uart_rx(uart_txd_in), .uart_tx(uart_rxd_out), .ui(ui), .spi_mon(spi_mon),
      .uo(uo), .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe));
  for (genvar i = 0; i < 8; i++) begin : g_io
    IOBUF u_io (.IO(uio[i]), .I(uio_out[i]), .O(uio_in[i]), .T(~uio_oe[i]));
  end
  assign led = {uo[6], locked};
endmodule
