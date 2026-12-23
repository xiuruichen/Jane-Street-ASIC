// The chip and the USB bridge, without anything that is specific to the FPGA. Simulated in fpga/sim.
module cmod_core #(
    parameter int CLKS_PER_BIT = 60
) (
    input  logic       clk,
    input  logic       rst_n,
    input  logic       uart_rx,
    output logic       uart_tx,
    input  logic [4:0] ui,        // P8-P12
    output logic [2:0] spi_mon,   // MOSI, CS_n, SCK, for a logic analyzer
    output logic [7:0] uo,
    input  logic [7:0] uio_in,
    output logic [7:0] uio_out,
    output logic [7:0] uio_oe
);
  logic sck, cs_n, mosi;
  assign spi_mon = {sck, cs_n, mosi};
  uart_spi_bridge #(.CLKS_PER_BIT(CLKS_PER_BIT)) u_bridge (.clk, .rst_n, .uart_rx, .uart_tx, .sck, .cs_n, .mosi,
                                                           .miso(uo[7]));
  tt_um_lyrebird u_chip (.ui_in({sck, cs_n, mosi, ui}), .uo_out(uo), .uio_in(uio_in), .uio_out(uio_out),
                         .uio_oe(uio_oe), .ena(1'b1), .clk(clk), .rst_n(rst_n));
endmodule
