// USB-UART to SPI bridge, so that a PC drives the chip's host interface through the board's USB cable.
// The PC sends a two-byte length N (low byte first), then N bytes. The bridge keeps CS_n low for those N bytes, sends
// each one on MOSI (mode 0, MSB first, SCK = clk / 8) and returns the byte that it read on MISO at the same time.
// N = 0 does nothing. A break (line low for more than one frame) returns the bridge to the start of a frame.
module uart_spi_bridge #(
    parameter int CLKS_PER_BIT = 60
) (
    input  logic clk,
    input  logic rst_n,
    input  logic uart_rx,
    output logic uart_tx,
    output logic sck,
    output logic cs_n,
    output logic mosi,
    input  logic miso
);
  localparam int W = $clog2(CLKS_PER_BIT + 1);

  // Receiver: samples in the middle of each bit.
  logic [2:0] rx_s;
  logic [W-1:0] rx_cnt;
  logic [3:0] rx_n;
  logic [7:0] rx_sh;
  logic rx_busy, rx_valid, rx_break;
  always_ff @(posedge clk) begin
    rx_s <= {rx_s[1:0], uart_rx};
    rx_valid <= 1'b0;
    rx_break <= 1'b0;
    if (!rst_n) begin
      rx_s <= '1;
      rx_busy <= 1'b0;
    end else if (!rx_busy) begin
      rx_n <= '0;
      rx_cnt <= W'(CLKS_PER_BIT / 2);
      if (rx_s[2:1] == 2'b10) rx_busy <= 1'b1;
    end else if (rx_cnt != 0) begin
      rx_cnt <= rx_cnt - 1'b1;
    end else begin
      rx_cnt <= W'(CLKS_PER_BIT - 1);
      rx_n <= rx_n + 1'b1;
      if (rx_n == 0) rx_busy <= ~rx_s[2];                       // a glitch, not a start bit
      else if (rx_n <= 8) rx_sh <= {rx_s[2], rx_sh[7:1]};
      else begin
        rx_busy <= 1'b0;
        rx_valid <= rx_s[2];
        rx_break <= ~rx_s[2];
      end
    end
  end

  // Frame control and SPI shifter.
  typedef enum logic [2:0] {LEN0, LEN1, BYTE, SHIFT, HOLD} state_t;
  state_t state;
  logic [15:0] left;
  logic [7:0] sh;
  logic [6:0] tick;
  logic miso_q, done;
  always_ff @(posedge clk) begin
    done <= 1'b0;
    miso_q <= miso;
    if (!rst_n || rx_break) begin
      state <= LEN0;
      cs_n <= 1'b1;
      sck <= 1'b0;
      mosi <= 1'b0;
    end else begin
      case (state)
        LEN0: if (rx_valid) begin
          left[7:0] <= rx_sh;
          state <= LEN1;
        end
        LEN1: if (rx_valid) begin
          left[15:8] <= rx_sh;
          state <= {rx_sh, left[7:0]} == 0 ? LEN0 : BYTE;
        end
        BYTE: if (rx_valid) begin
          cs_n <= 1'b0;
          sh <= rx_sh;
          mosi <= rx_sh[7];
          tick <= '0;
          state <= SHIFT;
        end
        SHIFT: begin                                            // eight clocks per bit, SCK high in the last four
          tick <= tick + 1'b1;
          sck <= tick[2];
          if (tick[2:0] == 3'd4) sh <= {sh[6:0], miso_q};       // SCK rises at the end of this clock
          if (tick[2:0] == 3'd7) mosi <= sh[7];
          if (tick == 7'd63) begin
            done <= 1'b1;
            left <= left - 1'b1;
            tick <= '0;
            state <= left == 1 ? HOLD : BYTE;
          end
        end
        default: begin                                          // SCK low for eight clocks, then CS_n high
          sck <= 1'b0;
          tick <= tick + 1'b1;
          if (tick == 7'd8) cs_n <= 1'b1;
          if (tick == 7'd24) state <= LEN0;
        end
      endcase
      if (state == BYTE) sck <= 1'b0;
    end
  end

  // Transmitter with a small FIFO: the PC's clock may run a little faster than ours.
  logic [7:0] fifo [16];
  logic [3:0] wp, rp;
  logic [9:0] tx_sh;
  logic [W-1:0] tx_cnt;
  logic [3:0] tx_left;
  assign uart_tx = tx_sh[0];
  always_ff @(posedge clk) begin
    if (!rst_n || rx_break) begin
      wp <= '0;
      rp <= '0;
      tx_left <= '0;
      tx_cnt <= '0;
      tx_sh <= '1;
    end else begin
      if (done) begin
        fifo[wp] <= sh;
        wp <= wp + 1'b1;
      end
      if (tx_cnt != 0) tx_cnt <= tx_cnt - 1'b1;
      else if (tx_left != 0) begin
        tx_sh <= {1'b1, tx_sh[9:1]};
        tx_left <= tx_left - 1'b1;
        tx_cnt <= W'(CLKS_PER_BIT - 1);
      end else if (wp != rp) begin
        tx_sh <= {1'b1, fifo[rp], 1'b0};
        rp <= rp + 1'b1;
        tx_left <= 4'd9;
        tx_cnt <= W'(CLKS_PER_BIT - 1);
      end
    end
  end
endmodule
