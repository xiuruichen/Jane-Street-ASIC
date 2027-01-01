// Plays recorded pin traces into the chip on an FPGA and returns a CRC-64 over every output pin on every clock.
//
// The host sends 32-bit words, low byte first, over a UART:
//   {hold[15:0], uio_in[7:0], ui_in[7:0]}   hold >= 1: drive these inputs for `hold` clocks
//   {16'd0, 16'd1}  begin a run: reset the chip, then 8 clocks with SPI idle, as in test/gl/replay.cpp
//   {16'd0, 16'd2}  end of the run: return the result
// A break on the line resets everything. Replies:
//   8'hC5           a further CREDIT words have left the FIFO
//   8'h52, then 21 bytes: crc64 of the outputs (8, high byte first), clocks compared (5), crc32 of the words of this
//                   run (4), pauses (2), flags (1, bit 0 = underrun), xor of the 20 bytes before (1)
//
// The chip and the player share the clock `cclk`. It stops while the FIFO is nearly empty, so a slow link can never
// change what the chip sees. A run that fits in the FIFO is played without a pause, at full speed.
module replay_core #(
    parameter int CLKS_PER_BIT = 16,
    parameter int AW = 17,                  // FIFO of 2**AW words
    parameter int START = (1 << AW) / 4 * 3 // begin a run when it is complete or when this many words are waiting
) (
    input  logic clk,       // free-running
    input  logic cclk,      // the same clock, gated by run
    output logic run,
    input  logic por_n,
    input  logic uart_rx,
    output logic uart_tx,
    output logic busy       // a run is being played
);
  localparam int CREDIT_BIT = AW - 4;       // one credit for every 2**CREDIT_BIT words
  localparam int LOW = 64;
  localparam int W = $clog2(CLKS_PER_BIT + 1);

  // Written without `return`, which yosys does not read.
  function automatic [63:0] crc64(input [63:0] c, input [23:0] d);
    integer i;
    begin
      crc64 = c;
      for (i = 23; i >= 0; i = i - 1) crc64 = {crc64[62:0], 1'b0} ^ ((crc64[63] ^ d[i]) ? 64'h42F0E1EBA9EA3693 : 64'd0);
    end
  endfunction
  function automatic [31:0] crc32(input [31:0] c, input [31:0] d);
    integer i;
    begin
      crc32 = c;
      for (i = 31; i >= 0; i = i - 1) crc32 = {crc32[30:0], 1'b0} ^ ((crc32[31] ^ d[i]) ? 32'h04C11DB7 : 32'd0);
    end
  endfunction
  function automatic [AW:0] gray(input [AW:0] b);
    gray = b ^ (b >> 1);
  endfunction
  function automatic [AW:0] ungray(input [AW:0] g);
    integer i;
    begin
      ungray = g;
      for (i = 1; i <= AW; i = i + 1) ungray = ungray ^ (g >> i);
    end
  endfunction

  // ---------------------------------------------------------------------------------------------- free clock: UART in
  logic [2:0] rx_s = '1;
  logic [W-1:0] rx_cnt;
  logic [3:0] rx_n;
  logic [7:0] rx_sh;
  logic rx_busy = 1'b0, rx_valid, rx_break;
  always_ff @(posedge clk) begin
    rx_s <= {rx_s[1:0], uart_rx};
    rx_valid <= 1'b0;
    rx_break <= 1'b0;
    if (!por_n) rx_busy <= 1'b0;
    else if (!rx_busy) begin
      rx_n <= '0;
      rx_cnt <= W'(CLKS_PER_BIT / 2 - 1);
      if (rx_s[2:1] == 2'b10) rx_busy <= 1'b1;
    end else if (rx_cnt != 0) rx_cnt <= rx_cnt - 1'b1;
    else begin
      rx_cnt <= W'(CLKS_PER_BIT - 1);
      rx_n <= rx_n + 1'b1;
      if (rx_n == 0) rx_busy <= ~rx_s[2];
      else if (rx_n <= 8) rx_sh <= {rx_s[2], rx_sh[7:1]};
      else begin
        rx_busy <= 1'b0;
        rx_valid <= rx_s[2];
        rx_break <= ~rx_s[2];
      end
    end
  end

  logic [7:0] rst_cnt = '0;                 // both clocks run during reset
  wire rst = ~rst_cnt[7];
  always_ff @(posedge clk)
    if (!por_n || rx_break) rst_cnt <= '0;
    else if (rst) rst_cnt <= rst_cnt + 1'b1;

  logic [1:0] byte_n;
  logic [31:0] word;
  logic word_v;
  always_ff @(posedge clk) begin
    word_v <= rx_valid && byte_n == 2'd3;
    if (rx_valid) begin
      word <= {rx_sh, word[31:8]};
      byte_n <= byte_n + 1'b1;
    end
    if (rst) begin
      byte_n <= '0;
      word_v <= 1'b0;
    end
  end

  // ------------------------------------------------------------------------------------------------------ word FIFO
  (* ram_style = "block" *) logic [31:0] mem[0:(1<<AW)-1];
  logic [AW:0] wp, wp_g, rp, rp_g;
  always_ff @(posedge clk) begin
    if (word_v) mem[wp[AW-1:0]] <= word;
    if (rst) wp <= '0;
    else if (word_v) wp <= wp + 1'b1;
    wp_g <= rst ? '0 : gray(wp);
  end

  // ------------------------------------------------------------------------------------- free clock: when to play
  logic [AW:0] rg1, rg2, rp_f, level;
  logic [15:0] ends_w, pauses;
  logic [15:0] ends_d;
  logic done_c, d1, d2, d3, ack, armed;     // done_c toggles in cclk, ack follows it when the reply has been sent
  wire done = d3 ^ d2;
  wire complete = ends_w != ends_d;
  logic [15:0] pauses_r;
  logic rst_done;
  always_ff @(posedge clk) rst_done <= ~rst;
  always_ff @(posedge clk) begin
    {rg2, rg1} <= {rg1, rp_g};
    rp_f <= ungray(rg2);
    level <= wp - rp_f;
    {d3, d2, d1} <= {d2, d1, done_c};
    if (word_v && word == 32'd2) ends_w <= ends_w + 1'b1;
    if (done) begin
      ends_d <= ends_d + 1'b1;
      pauses_r <= pauses;
      pauses <= '0;
      armed <= 1'b0;
      run <= 1'b0;
    end else if (ack == d3) begin           // no reply is waiting: the player may go on
      armed <= 1'b1;
      if (!run) run <= complete || level >= (AW + 1)'(START);
      else if (!complete && level < (AW + 1)'(LOW)) begin
        run <= 1'b0;
        if (armed) pauses <= pauses + 1'b1;
      end
    end
    if (rst) begin
      {rg2, rg1, rp_f, level} <= '0;
      {d3, d2, d1} <= '0;
      {ends_w, ends_d, pauses, pauses_r, armed} <= '0;
      run <= 1'b1;
    end else if (!rst_done) run <= 1'b0;
  end

  // ------------------------------------------------------------------------------------------ gated clock: fetch
  logic [1:0] rc = '0;                      // reset of the gated side
  always_ff @(posedge cclk) rc <= {rc[0], ~rst};
  wire crst = ~rc[1];
  logic [AW:0] wg1, wg2, wp_c;
  logic [31:0] ram_q, ram_q2;
  logic [2:0] fly;                          // reads on their way
  logic [31:0] q[0:7];
  logic [2:0] q_w, q_r;
  logic [3:0] q_n, q_res;                   // words in q; words in q or on their way
  logic pop;
  wire fetch = rp != wp_c && q_res < 4'd8;
  logic [AW-1:0] ra;
  always_ff @(posedge cclk) begin
    {wg2, wg1} <= {wg1, wp_g};
    wp_c <= ungray(wg2);
    rp_g <= gray(rp);
    ra <= rp[AW-1:0];
    ram_q <= mem[ra];
    ram_q2 <= ram_q;
    fly <= {fly[1:0], fetch};
    if (fetch) rp <= rp + 1'b1;
    if (fly[2]) begin
      q[q_w] <= ram_q2;
      q_w <= q_w + 1'b1;
    end
    if (pop) q_r <= q_r + 1'b1;
    q_n <= q_n + 4'(fly[2]) - 4'(pop);
    q_res <= q_res + 4'(fetch) - 4'(pop);
    if (crst) begin
      {wg2, wg1, wp_c, rp, rp_g, ra} <= '0;
      fly <= '0;
      {q_w, q_r, q_n, q_res} <= '0;
    end
  end
  wire [31:0] head = q[q_r];
  wire head_v = q_n != 0;

  // ----------------------------------------------------------------------------------------- gated clock: player
  typedef enum logic [2:0] {IDLE, RESET, PRE, PLAY, TAIL} state_t;
  state_t st;
  logic [3:0] cnt;
  logic [15:0] hold;
  logic [7:0] ui, uio;
  logic chip_rst_n, v0, v1, v2, a1, a2, underrun;
  logic [23:0] out, out_q;
  logic [63:0] sig;
  logic [39:0] clks;
  logic [31:0] icrc;
  wire is_end = head == 32'd2;
  wire next = st == PLAY && hold == 16'd1;  // the last clock of the present word
  always_comb begin
    pop = 1'b0;
    if (st == IDLE) pop = head_v && a2 == done_c;
    else if (st == PRE) pop = cnt == 4'd7 && head_v;
    else if (next) pop = head_v;
  end
  always_ff @(posedge cclk) begin
    {a2, a1} <= {a1, ack};
    if (pop) icrc <= crc32(st == IDLE ? '1 : icrc, head);
    v1 <= v0;
    v2 <= v1;
    out_q <= out;
    if (v2) begin
      sig <= crc64(sig, out_q);
      clks <= clks + 1'b1;
    end
    cnt <= cnt + 1'b1;
    case (st)
      IDLE: begin
        cnt <= '0;
        if (pop) begin
          st <= RESET;
          chip_rst_n <= 1'b0;
          ui <= 8'd64;
          uio <= 8'd0;
          sig <= '1;
          clks <= '0;
          underrun <= head != 32'd1;        // a run must begin with the begin word
        end
      end
      RESET: if (cnt >= 4'd7) begin
        if (q_n >= 4'd4 || cnt == 4'd15) begin
          st <= PRE;
          chip_rst_n <= 1'b1;
          cnt <= '0;
        end
      end
      PRE, PLAY: begin
        if (st == PLAY && hold != 16'd1) hold <= hold - 1'b1;
        else if (st == PLAY || cnt == 4'd7) begin
          v0 <= 1'b0;
          cnt <= '0;
          if (!head_v) begin                // cannot happen; the run is reported as failed if it does
            underrun <= 1'b1;
            st <= PLAY;
            hold <= 16'd1;
          end else if (is_end || head[31:16] == 0) begin
            if (!is_end) underrun <= 1'b1;
            st <= TAIL;
          end else begin
            {hold, uio, ui} <= head;
            v0 <= 1'b1;
            st <= PLAY;
          end
        end
      end
      default: if (cnt == 4'd7) begin
        st <= IDLE;
        done_c <= ~done_c;
      end
    endcase
    if (crst) begin
      st <= IDLE;
      {done_c, a1, a2, v0, v1, v2, underrun} <= '0;
      chip_rst_n <= 1'b0;
      ui <= 8'd64;
      uio <= '0;
    end
  end
  assign busy = st != IDLE;

  tt_um_lyrebird u_chip (.ui_in(ui), .uo_out(out[23:16]), .uio_in(uio), .uio_out(out[15:8]), .uio_oe(out[7:0]),
                         .ena(1'b1), .clk(cclk), .rst_n(chip_rst_n));

  // --------------------------------------------------------------------------------------------- free clock: reply
  // sig, clks, icrc and underrun stand still from done until ack.
  logic [4:0] idx;
  logic sending, credit_q;
  logic [3:0] credits;
  logic [7:0] x, b;
  logic [9:0] tx_sh;
  logic [3:0] tx_left;
  logic [W-1:0] tx_cnt;
  wire [159:0] rep = {sig, clks, icrc, pauses_r, 7'd0, underrun};
  assign uart_tx = tx_sh[0];
  always_comb b = idx == 0 ? 8'h52 : idx == 21 ? x : rep[8 * (20 - idx) +: 8];
  wire tx_free = tx_left == 0 && tx_cnt == 0;
  wire credit = credit_q ^ rp_f[CREDIT_BIT];
  wire send_credit = tx_free && !sending && credits != 0;
  always_ff @(posedge clk) begin
    credit_q <= rp_f[CREDIT_BIT];
    credits <= credits + 4'(credit) - 4'(send_credit);
    if (tx_cnt != 0) tx_cnt <= tx_cnt - 1'b1;
    else if (tx_left != 0) begin
      tx_sh <= {1'b1, tx_sh[9:1]};
      tx_left <= tx_left - 1'b1;
      tx_cnt <= W'(CLKS_PER_BIT - 1);
    end else if (sending) begin
      tx_sh <= {1'b1, b, 1'b0};
      tx_left <= 4'd10;
      tx_cnt <= W'(CLKS_PER_BIT - 1);
      x <= idx == 0 ? 8'd0 : x ^ b;
      idx <= idx + 1'b1;
      if (idx == 21) begin
        sending <= 1'b0;
        ack <= d3;
      end
    end else if (send_credit) begin
      tx_sh <= {1'b1, 8'hC5, 1'b0};
      tx_left <= 4'd10;
      tx_cnt <= W'(CLKS_PER_BIT - 1);
    end
    if (done) begin
      sending <= 1'b1;
      idx <= '0;
    end
    if (rst) begin
      {sending, ack, credits, credit_q, tx_left, tx_cnt} <= '0;
      tx_sh <= '1;
    end
  end
endmodule
