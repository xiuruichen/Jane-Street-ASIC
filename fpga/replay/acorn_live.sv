// The chip's final netlist on an SQRL Acorn CLE-215+, driving the flash memory of the board itself (S25FL256S).
// The serial pair of header P2 carries the host interface (../uart_spi_bridge.sv). Protocol pins: P0 = flash clock,
// P1 = flash data in, P2 = flash chip select, P8 (ui_in[0]) = flash data out. flash_read.py is the other end.
module acorn_live #(
    parameter real CLK_DIV = 18.0,
    parameter int CLKS_PER_BIT = 16
) (
    input  logic clk200_p, clk200_n,
    input  logic uart_rx,
    output logic uart_tx,
    output logic flash_cs_n, flash_mosi, flash_wp_n, flash_hold_n,
    input  logic flash_miso
);
  logic clk200, clk_mmcm, clk, fb, locked;
  IBUFDS u_ibuf (.I(clk200_p), .IB(clk200_n), .O(clk200));
  MMCME2_ADV #(.CLKIN1_PERIOD(5.0), .DIVCLK_DIVIDE(5), .CLKFBOUT_MULT_F(18.0), .CLKOUT0_DIVIDE_F(CLK_DIV)) u_mmcm (
      .CLKIN1(clk200), .CLKIN2(1'b0), .CLKINSEL(1'b1), .CLKFBIN(fb), .CLKFBOUT(fb), .CLKOUT0(clk_mmcm),
      .LOCKED(locked), .RST(1'b0), .PWRDWN(1'b0), .DADDR(7'd0), .DCLK(1'b0), .DEN(1'b0), .DI(16'd0), .DWE(1'b0),
      .PSCLK(1'b0), .PSEN(1'b0), .PSINCDEC(1'b0));
  BUFG u_bufg (.I(clk_mmcm), .O(clk));
  logic [7:0] por = '0;
  always_ff @(posedge clk) por <= {por[6:0], locked};

  logic sck, cs_n, mosi;
  logic [7:0] uo, uio_out, uio_oe, pins;
  assign pins = uio_out & uio_oe | ~uio_oe;                     // an undriven pin reads 1, like a pull-up
  uart_spi_bridge #(.CLKS_PER_BIT(CLKS_PER_BIT)) u_bridge (.clk, .rst_n(por[7]), .uart_rx, .uart_tx, .sck, .cs_n, .mosi,
                                                           .miso(uo[7]));
  tt_um_lyrebird u_chip (.ui_in({sck, cs_n, mosi, 4'b0, flash_miso}), .uo_out(uo), .uio_in(pins), .uio_out(uio_out),
                         .uio_oe(uio_oe), .ena(1'b1), .clk(clk), .rst_n(por[7]));

  assign flash_cs_n = pins[2];
  assign flash_mosi = pins[1];
  assign flash_wp_n = 1'b1;
  assign flash_hold_n = 1'b1;
  // The clock of the configuration flash has no normal pin: it is reached through the startup block.
  STARTUPE2 #(.PROG_USR("FALSE")) u_startup (.CLK(1'b0), .GSR(1'b0), .GTS(1'b0), .KEYCLEARB(1'b1), .PACK(1'b0),
      .USRCCLKO(pins[0]), .USRCCLKTS(1'b0), .USRDONEO(1'b1), .USRDONETS(1'b1));
endmodule
