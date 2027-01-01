// SQRL Acorn CLE-215+ (Artix-7 200T) wrapper around the replay harness. Only the serial pair of header P2 is used.
module acorn_top #(
    parameter real CLK_DIV = 18.0,          // 200 MHz / 5 * 18 = 720 MHz; 18 gives 40 MHz
    parameter int CLKS_PER_BIT = 16         // 2.5 Mbaud at 40 MHz
) (
    input  logic clk200_p, clk200_n,
    input  logic uart_rx,
    output logic uart_tx
);
  logic clk200, clk_mmcm, clk, cclk, fb, locked, run;
  IBUFDS u_ibuf (.I(clk200_p), .IB(clk200_n), .O(clk200));
  MMCME2_ADV #(.CLKIN1_PERIOD(5.0), .DIVCLK_DIVIDE(5), .CLKFBOUT_MULT_F(18.0), .CLKOUT0_DIVIDE_F(CLK_DIV)) u_mmcm (
      .CLKIN1(clk200), .CLKIN2(1'b0), .CLKINSEL(1'b1), .CLKFBIN(fb), .CLKFBOUT(fb), .CLKOUT0(clk_mmcm),
      .LOCKED(locked), .RST(1'b0), .PWRDWN(1'b0), .DADDR(7'd0), .DCLK(1'b0), .DEN(1'b0), .DI(16'd0), .DWE(1'b0),
      .PSCLK(1'b0), .PSEN(1'b0), .PSINCDEC(1'b0));
  BUFG u_bufg (.I(clk_mmcm), .O(clk));
  BUFGCE u_gate (.I(clk_mmcm), .CE(run), .O(cclk));
  logic [3:0] por = '0;
  always_ff @(posedge clk) por <= {por[2:0], locked};
  replay_core #(.CLKS_PER_BIT(CLKS_PER_BIT)) u_core (.clk, .cclk, .run, .por_n(por[3]), .uart_rx, .uart_tx, .busy());
endmodule
