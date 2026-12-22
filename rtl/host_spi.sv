// Mirrors: sw/polyglot/spi_target.py class SpiTarget (step(sck, csn, mosi), snapshot()) and the frame rules of
// docs/host.md "SPI target (P7c)": mode 0, MSB first, big-endian fields, SCK <= clk/4, MISO launched at the
// synced rising edge one bit ahead, CS_n high resets the frame, an op commits when its last bit is seen.
//
// Core of spi_target (the shell `spi_target` wraps it with the chip.sv port list; `host_if` uses it directly).
// All three inputs are already synchronized (the chip's 2-flop `sync2`: an edge driven in clk t is acted on in
// clk t+2); the SCK edge is detected here in the clk domain from the synced SCK and one more flop (`sck_prev_q`).
// SCK rate limit: one rising edge per >= 4 clks (SCK <= clk/4: 2 clks high and 2 low, 15 MHz at 60 MHz).
// The state machine does one decision per clk and needs only the edge flop plus a one-clk-late look at the
// synced pins, so it is correct for any slower SCK; at clk/4 the result queue has up to 128 clks per word
// (32 bits x 4 clks), far above the host-slot latency of N+2 clks. CS_n must be low >= 2 clks before the first
// rising SCK and may rise 1 clk after the last rising SCK at the earliest (the target sees both through the
// same 2-flop sync, so CS_n rising in the same clk as the last SCK rise masks that edge).
//
// Timing contract (same as the model): `step` runs once per clk, reading the synced pins and its own state
// as left by the previous clk; every output strobe below is combinational in the clk of the final bit's
// rising edge and is applied by the consumer at the end of that clk (so the state after clk k includes it).
// Outputs `miso`, state: flops.
//
// Op strobes (one `op_valid` per clk at most; `commit_valid` and `unf_valid` are separate strobes because
// RX_POP issues commit(k-1) and peek(k+1) in the same clk):
//   op_cmd = SPI command code (1..10) of the frame, op_eng = engine byte (low 2 bits; the target has already
//   dropped writes with an engine byte >= N and raised `wr_err_set`), op_addr/op_wdata as follows
//     WRITE_REG   op_addr = register address (word aligned), op_wdata = data       (one op per word)
//     WRITE_IMEM  op_addr = IMEM word (8 bit), op_wdata = word
//     WRITE_DMEM  op_addr = DMEM word address (16 bit, reduce mod DMEM_WORDS), op_wdata = word
//     TX_PUSH, EXEC, CTRL   op_wdata = word
//     READ_DMEM   a read REQUEST (`drd`): op_addr = DMEM word address
//     RX_POP      a PEEK request: op_addr[0] = offset (0 or 1) from the RX head, op_eng = engine
//   `commit_valid` (engine = op_eng) consumes the head of the RX source (previous word fully clocked out).
//   `unf_valid` (engine = op_eng): RX_POP delivered an empty word, sets host_unf[engine].
//   READ_REG / STATUS: the registers are read combinationally at the latch edge: `op_addr` always carries the
//   current address register (the READ_REG address) and `reg_rdata` must be the regmap read at that address.
//   `rd_req`: pop the head of the host read-result queue (`rd_data`, `rd_valid`, `rd_ok` are its head).
//   Supported coincidence limit (documented deviation): a discard pop and a latch pop in the same clk would
//   need two pops; it cannot happen with SCK <= clk/4 and CS_n high for >= 2 clks between frames.
module host_spi #(
    parameter int N = 2
) (
    input  logic        clk,
    input  logic        clear,
    input  logic        sck,
    input  logic        cs_n,
    input  logic        mosi,
    output logic        miso,
    output logic        op_valid,
    output logic [7:0]  op_cmd,
    output logic [1:0]  op_eng,
    output logic [15:0] op_addr,
    output logic [31:0] op_wdata,
    output logic        commit_valid,
    output logic        unf_valid,
    input  logic [31:0] reg_rdata,
    input  logic [31:0] status,
    input  logic [31:0] rd_data,
    input  logic        rd_valid,
    input  logic        rd_ok,
    output logic        rd_req,
    output logic        wr_err_set
);
  localparam logic [3:0] C_NONE = 4'd0, C_WREG = 4'd1, C_RREG = 4'd2, C_WIMEM = 4'd3, C_WDMEM = 4'd4,
                         C_RDMEM = 4'd5, C_TXPUSH = 4'd6, C_RXPOP = 4'd7, C_STATUS = 4'd8,
                         C_EXEC = 4'd9, C_CTRL = 4'd10;
  localparam logic [1:0] CUR_OK = 2'd0, CUR_EMPTY = 2'd1, CUR_UNDER = 2'd2;

  // frame state (docs/host.md "Counter widths (RTL)")
  logic [2:0]  bitc_q, nbyte_q, outst_q, discard_q;
  logic [7:0]  sh_q, h0_q;
  logic [3:0]  cmd_q;
  logic        bad_q, wdone_q, hdone_q, dstart_q, miso_q, sck_prev_q;
  logic [15:0] addr_q;
  logic [31:0] acc_q, out_sr_q;
  logic [1:0]  wb_q, cur_q;
  logic [4:0]  dbit_q;

  logic [2:0]  bitc_n, nbyte_n, outst_n, discard_n;
  logic [7:0]  sh_n, h0_n;
  logic [3:0]  cmd_n;
  logic        bad_n, wdone_n, hdone_n, dstart_n, miso_n;
  logic [15:0] addr_n;
  logic [31:0] acc_n, out_sr_n;
  logic [1:0]  wb_n, cur_n;
  logic [4:0]  dbit_n;

  function automatic logic [2:0] hlen_of(input logic [3:0] c);
    case (c)
      C_WREG, C_WIMEM, C_WDMEM, C_RXPOP: hlen_of = 3'd3;
      C_RREG, C_RDMEM:                   hlen_of = 3'd4;
      C_TXPUSH, C_STATUS, C_EXEC:        hlen_of = 3'd2;
      C_CTRL:                            hlen_of = 3'd1;
      default:                           hlen_of = 3'd0;
    endcase
  endfunction

  function automatic logic [3:0] decode(input logic [7:0] b);
    decode = (b >= 8'd1 && b <= 8'd10) ? b[3:0] : C_NONE;
  endfunction

  logic rise, dpop, first_b, hdr_b, data_b, init_l, launch, latch, deliver;
  logic is_rd, e_ok_q, e_ok_w, take_cmd, take_pop, word_done, req_hdr, req_latch, wr_err_c, commit_c;
  logic [7:0]  sh_in;
  logic [4:0]  d;
  logic [2:0]  hlen_q, outst_add, outst_t;
  logic [3:0]  outst_x, disc_x;
  logic [31:0] word;
  logic [1:0]  eng_sel;

  assign miso = miso_q;

  // Timing: what an SCK edge does depends only on frame state, and that state changes only on an SCK edge or while
  // CS_n is high. Two edges are at least 2 clks apart (SCK must be low for one clk between them), so the decisions are
  // taken from the settled state one clk ahead and registered. `rise` then only gates flops, instead of starting the
  // whole byte / header / bit decode. CS_n high clears them with the state (the reset state decides nothing).
  // `pre_ok` states that they equal the decode of the current state in every clk that can have an edge.
  typedef struct packed {
    logic       first, hdr, data, init, word, launch, latch, deliver;
    logic [4:0] d;
  } pre_t;
  pre_t pre_c, pre_q;
  logic mid_c;
  always_comb begin
    hlen_q        = hlen_of(cmd_q);
    is_rd         = cmd_q == C_RREG || cmd_q == C_RDMEM || cmd_q == C_RXPOP || cmd_q == C_STATUS;
    pre_c.first   = (bitc_q == 3'd7) & (nbyte_q == 3'd0);
    mid_c         = (bitc_q == 3'd7) & (nbyte_q != 3'd0) & ~bad_q;
    pre_c.hdr     = mid_c & (nbyte_q < hlen_q);
    pre_c.data    = mid_c & (nbyte_q >= hlen_q) & ~is_rd;
    pre_c.init    = pre_c.hdr & (nbyte_q + 3'd1 == hlen_q) & is_rd;
    pre_c.word    = pre_c.data & (wb_q == 2'd3) & ~wdone_q;
    pre_c.launch  = hdone_q | pre_c.init;
    pre_c.d       = hdone_q ? dbit_q + 5'd1 : 5'd0;
    pre_c.latch   = pre_c.launch & (pre_c.d == 5'd0);
    pre_c.deliver = pre_c.launch & (pre_c.d == 5'd1);
  end
  always_ff @(posedge clk) begin
    if (clear || cs_n) pre_q <= '0;
    else               pre_q <= pre_c;
  end
  wire pre_ok = sck_prev_q || pre_q == pre_c;
  wire unused_pre = &{1'b0, pre_ok};
`ifdef POLYGLOT_SIM
  // armed by the first clear: the lockstep process randomizes every flop before it (same as engine.sv armed_q)
  /* verilator lint_off PROCASSINIT */
  logic pre_armed_q = 1'b0;
  /* verilator lint_on PROCASSINIT */
  always_ff @(posedge clk) begin
    if (clear) pre_armed_q <= 1'b1;
    else if (pre_armed_q) assert (pre_ok);
  end
`endif

  always_comb begin
    rise      = sck & ~sck_prev_q & ~cs_n;
    dpop      = (discard_q != 3'd0) & rd_valid;
    sh_in     = {sh_q[6:0], mosi};
    first_b   = rise & pre_q.first;
    hdr_b     = rise & pre_q.hdr;
    data_b    = rise & pre_q.data;
    init_l    = rise & pre_q.init;
    launch    = rise & pre_q.launch;
    d         = pre_q.d;
    latch     = rise & pre_q.latch;
    deliver   = rise & pre_q.deliver;
    e_ok_q    = h0_q < 8'(N);
    e_ok_w    = e_ok_q;
    word      = {acc_q[23:0], sh_in};
    word_done = rise & pre_q.word;
    take_cmd  = (cmd_q == C_RDMEM) || (cmd_q == C_RXPOP && e_ok_q);
    take_pop  = latch & take_cmd & (discard_q == 3'd0) & rd_valid;

    // defaults: hold
    bitc_n = bitc_q; nbyte_n = nbyte_q; sh_n = sh_q; h0_n = h0_q; cmd_n = cmd_q; bad_n = bad_q;
    addr_n = addr_q; acc_n = acc_q; wb_n = wb_q; wdone_n = wdone_q; hdone_n = hdone_q; dbit_n = dbit_q;
    dstart_n = dstart_q; out_sr_n = out_sr_q; cur_n = cur_q; miso_n = miso_q;
    op_valid = 1'b0; op_cmd = 8'd0; op_addr = addr_q; op_wdata = word; commit_c = 1'b0;
    unf_valid = 1'b0; wr_err_c = 1'b0; req_hdr = 1'b0; req_latch = 1'b0;
    eng_sel = h0_q[1:0];

    if (rise) begin
      sh_n   = sh_in;
      bitc_n = bitc_q + 3'd1;
      if (hdone_q) dbit_n = dbit_q + 5'd1;
    end

    // ---- header and data bytes -----------------------------------------------------------------------
    if (first_b) begin
      nbyte_n = 3'd1;
      cmd_n   = decode(sh_in);
      bad_n   = decode(sh_in) == C_NONE;
      wr_err_c = decode(sh_in) == C_NONE;
    end
    if (hdr_b) begin
      nbyte_n = nbyte_q + 3'd1;
      if (nbyte_q == 3'd1) h0_n = sh_in;
      if (nbyte_q == 3'd2 && (cmd_q == C_WREG || cmd_q == C_RREG || cmd_q == C_WDMEM || cmd_q == C_RDMEM))
        addr_n = {h0_q, sh_in};
      if (nbyte_q == 3'd2 && cmd_q == C_WIMEM) addr_n = {8'd0, sh_in};
      if (init_l) hdone_n = 1'b1;
      // word 0 is requested as soon as its address is known (READ_DMEM after addr16, RX_POP after engine8)
      if (cmd_q == C_RDMEM && nbyte_q == 3'd2) begin
        op_valid = 1'b1; op_cmd = 8'(C_RDMEM); op_addr = addr_n; req_hdr = 1'b1;
      end
      if (cmd_q == C_RXPOP && nbyte_q == 3'd1 && sh_in < 8'(N)) begin
        op_valid = 1'b1; op_cmd = 8'(C_RXPOP); op_addr = 16'd0; req_hdr = 1'b1;
        eng_sel = sh_in[1:0];
      end
    end
    if (data_b) begin
      acc_n = word;
      wb_n  = wb_q + 2'd1;
    end
    if (word_done) begin
      case (cmd_q)
        C_WREG: begin
          op_valid = 1'b1; op_cmd = 8'(C_WREG); op_addr = {addr_q[15:2], 2'b00}; addr_n = addr_q + 16'd4;
        end
        C_CTRL: begin
          op_valid = 1'b1; op_cmd = 8'(C_CTRL); wdone_n = 1'b1;
        end
        C_WDMEM: begin
          op_valid = 1'b1; op_cmd = 8'(C_WDMEM); addr_n = addr_q + 16'd1;
        end
        C_WIMEM: begin
          if (e_ok_w) begin
            op_valid = 1'b1; op_cmd = 8'(C_WIMEM); addr_n = {8'd0, addr_q[7:0] + 8'd1};
          end else wr_err_c = 1'b1;
        end
        C_TXPUSH: begin
          if (e_ok_w) begin
            op_valid = 1'b1; op_cmd = 8'(C_TXPUSH);
          end else wr_err_c = 1'b1;
        end
        C_EXEC: begin
          wdone_n = 1'b1;
          if (e_ok_w) begin
            op_valid = 1'b1; op_cmd = 8'(C_EXEC);
          end else wr_err_c = 1'b1;
        end
        default: ;
      endcase
    end

    // ---- read data phase: latch at d = 0, deliver at d = 1, launch the bit at every edge ----------------
    if (launch) begin
      dstart_n = 1'b1;
      if (latch) begin
        if (dstart_q && cmd_q == C_RXPOP && cur_q == CUR_OK) commit_c = 1'b1;
        case (cmd_q)
          C_RREG: begin
            out_sr_n = reg_rdata; cur_n = CUR_OK; addr_n = addr_q + 16'd4;
          end
          C_STATUS: begin
            out_sr_n = status; cur_n = CUR_OK;
          end
          C_RDMEM, C_RXPOP: begin
            if (!take_cmd) begin
              out_sr_n = 32'd0; cur_n = CUR_EMPTY;
            end else if (discard_q != 3'd0 || !rd_valid) begin
              out_sr_n = 32'd0; cur_n = CUR_UNDER;
            end else begin
              out_sr_n = rd_data; cur_n = rd_ok ? CUR_OK : CUR_EMPTY;
            end
            if (cmd_q == C_RDMEM) begin
              addr_n = addr_q + 16'd1;
              op_valid = 1'b1; op_cmd = 8'(C_RDMEM); op_addr = addr_n; req_latch = 1'b1;
            end else if (take_cmd) begin
              op_valid = 1'b1; op_cmd = 8'(C_RXPOP); op_addr = {15'd0, cur_n == CUR_OK}; req_latch = 1'b1;
            end
          end
          default: ;
        endcase
      end
      if (deliver) begin
        if (cur_q == CUR_UNDER) wr_err_c = 1'b1;
        else if (cur_q == CUR_EMPTY) begin
          if (cmd_q == C_RXPOP && e_ok_q) unf_valid = 1'b1;
          else wr_err_c = 1'b1;
        end
      end
      miso_n = out_sr_n[~d];
    end

    // ---- outstanding / discard counters ------------------------------------------------------------------
    outst_add = {2'b00, req_hdr | req_latch};
    outst_x   = {1'b0, outst_q} + {1'b0, outst_add} - {3'b000, take_pop};
    outst_t   = outst_x[3] ? 3'd0 : (outst_x > 4'd7 ? 3'd7 : outst_x[2:0]);
    outst_n   = outst_t;
    disc_x    = {1'b0, discard_q} - {3'b000, dpop} + (cs_n ? {1'b0, outst_q} : 4'd0);
    discard_n = disc_x > 4'd7 ? 3'd7 : disc_x[2:0];

    // ---- CS_n high: the frame is over; unclaimed results are discarded as they arrive -------------------
    if (cs_n) begin
      outst_n = 3'd0;
      bitc_n = 3'd0; nbyte_n = 3'd0; sh_n = 8'd0; h0_n = 8'd0; cmd_n = C_NONE; bad_n = 1'b0;
      addr_n = 16'd0; acc_n = 32'd0; wb_n = 2'd0; wdone_n = 1'b0; hdone_n = 1'b0; dbit_n = 5'd0;
      dstart_n = 1'b0; out_sr_n = 32'd0; cur_n = CUR_OK; miso_n = 1'b0;
      op_valid = 1'b0; commit_c = 1'b0; unf_valid = 1'b0; wr_err_c = 1'b0;
    end
    op_eng = eng_sel;
  end

  assign commit_valid = commit_c;
  assign wr_err_set   = wr_err_c;
  assign rd_req       = dpop | take_pop;

  always_ff @(posedge clk) begin
    if (clear) begin
      bitc_q <= 3'd0; nbyte_q <= 3'd0; outst_q <= 3'd0; discard_q <= 3'd0; sh_q <= 8'd0; h0_q <= 8'd0;
      cmd_q <= C_NONE; bad_q <= 1'b0; wdone_q <= 1'b0; hdone_q <= 1'b0; dstart_q <= 1'b0; miso_q <= 1'b0;
      sck_prev_q <= 1'b0; addr_q <= 16'd0; acc_q <= 32'd0; out_sr_q <= 32'd0; wb_q <= 2'd0;
      cur_q <= CUR_OK; dbit_q <= 5'd0;
    end else begin
      sck_prev_q <= sck;
      bitc_q <= bitc_n; nbyte_q <= nbyte_n; outst_q <= outst_n; discard_q <= discard_n; sh_q <= sh_n;
      h0_q <= h0_n; cmd_q <= cmd_n; bad_q <= bad_n; wdone_q <= wdone_n; hdone_q <= hdone_n;
      dstart_q <= dstart_n; miso_q <= miso_n; addr_q <= addr_n; acc_q <= acc_n; out_sr_q <= out_sr_n;
      wb_q <= wb_n; cur_q <= cur_n; dbit_q <= dbit_n;
    end
  end
endmodule
