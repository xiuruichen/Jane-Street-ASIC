// Mirrors: the host side of sw/polyglot/chip.py `_apply_host` (SPI DRD / DWR / PEEK / PUSH / commit ops, FIFO mode and
// ring mode) and sw/polyglot/dmem.py (`hostq` depth 2, result queue `rq` depth 2, `rq_room`, `enqueue`).
// Ring-mode requests (and every DMEM read/write) wait in `hostq` and are served in the host slot by dmem_rings, one per
// host slot. FIFO-mode ops act on the engine FIFOs at once (the chip layer applies `fifo_push` / `fifo_pop`).
// The result queue holds (word, ok) pairs: a host read landing from dmem_rings (`res_*`, pushed first) and a FIFO-mode
// peek (or a dropped read, word 0 / ok 0) pushed at the end of the op clk. `rd_req` pops the head.
// Capacity rules (the model order is: SPI result pop, serve [landing, host slot], then the queued host ops):
//   hostq full is judged after this clk's host-slot pop (`host_ack`), result room after the pop, the landing and the
//   read the host slot issued this clk (`hp_next`, lands next clk).
// One enqueue per clk: an SPI op wins over a ring-mode dbg push; of several dbg pushes the lowest engine wins.
/* verilator lint_off WIDTHTRUNC */
/* verilator lint_off WIDTHEXPAND */
module host_dmem #(
    parameter int N = 2
) (
    input  logic            clk,
    input  logic            clear,
    // SPI host request bus (host_if)
    input  logic            hq_valid,
    input  logic [1:0]      hq_kind,     // 0 DRD, 1 DWR, 2 PEEK (RX_POP lookahead), 3 PUSH
    input  logic [1:0]      hq_eng,
    input  logic [15:0]     hq_addr,
    input  logic [31:0]     hq_wdata,
    input  logic            commit_valid,
    input  logic [1:0]      commit_eng,
    // sim back door: host TX pushes
    input  logic [N-1:0]    dbg_push,
    input  logic [N*32-1:0] dbg_din,
    input  logic [N-1:0]    dbg_pop,       // sim back door: host RX pops (Chip.pop_rx); the SPI path uses peek and commit
    input  logic [N-1:0]    chain_v,       // post-step RX view of each engine (a word pushed this clk counts)
    input  logic [N*32-1:0] chain_h,
    // per-engine state
    input  logic [N-1:0]    tx_ring_en,
    input  logic [N-1:0]    rx_ring_en,
    input  logic [N-1:0]    host_room,   // a FIFO-mode push this clk is accepted
    input  logic [N-1:0]    rx_empty,
    input  logic [N*32-1:0] rx_dout,
    input  logic [N*32-1:0] rx_second,
    input  logic [N-1:0]    rx_two,
    // to the engines (FIFO mode) and the rings (ring mode)
    output logic [N-1:0]    fifo_push,
    output logic [N*32-1:0] fifo_din,
    output logic [N-1:0]    fifo_pop,    // SPI commit of an RX FIFO head
    output logic [N-1:0]    commit_rx,   // SPI commit of an RX ring head (end of clk)
    output logic [N-1:0]    ovf_set,
    output logic [N-1:0]    fifo_unf_set,  // a back-door pop of an empty RX FIFO (host_unf)
    output logic            hostq_ovf_set,
    // dmem_rings host side
    output logic [2:0]      host_kind,
    output logic [1:0]      host_e,
    output logic [15:0]     host_a,
    output logic [31:0]     host_w,
    output logic            host_rq_room,
    input  logic            host_ack,
    input  logic            hp_next,
    input  logic            res_valid,
    input  logic            res_ok,
    input  logic [31:0]     res_word,
    // result queue head (host_spi)
    output logic [31:0]     rd_data,
    output logic            rd_valid,
    output logic            rd_ok,
    input  logic            rd_req
);
  localparam int HQ_W = 3 + 2 + 10 + 32;
  logic       pk_v_q, pk_off_q;
  logic [1:0] pk_e_q;
  // ---- decode of this clk's ops ------------------------------------------------------------------------------
  logic        spi_drd, spi_dwr, spi_peek, spi_push;
  logic [1:0]  dbg_k;
  logic        dbg_any;
  logic        enq_v;
  logic [2:0]  enq_kind;
  logic [1:0]  enq_e;
  logic [9:0]  enq_a;
  logic [31:0] enq_w;
  logic        peek_ring, push_ring;
  logic        dpop_any;
  logic [1:0]  dpop_k;
  always_comb begin
    spi_drd  = hq_valid && hq_kind == 2'd0;
    spi_dwr  = hq_valid && hq_kind == 2'd1;
    spi_peek = hq_valid && hq_kind == 2'd2;
    spi_push = hq_valid && hq_kind == 2'd3;
    peek_ring = 1'b0; push_ring = 1'b0;
    for (int k = 0; k < N; k++) begin
      if (hq_eng == 2'(k)) begin
        peek_ring = rx_ring_en[k];
        push_ring = tx_ring_en[k];
      end
    end
    // lowest ring-mode dbg push
    dbg_any = 1'b0; dbg_k = '0;
    for (int k = N - 1; k >= 0; k--) begin
      if (dbg_push[k] && tx_ring_en[k]) begin dbg_any = 1'b1; dbg_k = 2'(k); end
    end
    // lowest back-door RX pop (the harness issues one host FIFO op per clk)
    dpop_any = 1'b0; dpop_k = '0;
    for (int k = N - 1; k >= 0; k--) begin
      if (dbg_pop[k]) begin dpop_any = 1'b1; dpop_k = 2'(k); end
    end
    // the one request that enters hostq this clk
    enq_v = 1'b0; enq_kind = 3'd0; enq_e = hq_eng; enq_a = '0; enq_w = hq_wdata;
    if (spi_drd) begin
      enq_v = 1'b1; enq_kind = 3'd2; enq_e = 2'd0; enq_a = {1'b0, hq_addr[8:0]};
    end else if (spi_dwr) begin
      enq_v = 1'b1; enq_kind = 3'd1; enq_e = 2'd0; enq_a = {1'b0, hq_addr[8:0]};
    end else if (spi_peek && peek_ring) begin
      enq_v = 1'b1; enq_kind = 3'd3; enq_a = {9'd0, hq_addr[0]};
    end else if (spi_push && push_ring) begin
      enq_v = 1'b1; enq_kind = 3'd4;
    end else if (dbg_any) begin
      enq_v = 1'b1; enq_kind = 3'd4; enq_e = dbg_k; enq_w = dbg_din[dbg_k*32 +: 32];
    end else if (dpop_any && rx_ring_en[dpop_k]) begin
      enq_v = 1'b1; enq_kind = 3'd5; enq_e = dpop_k;
    end
  end

  // ---- hostq (depth 2) -----------------------------------------------------------------------------------------
  logic [HQ_W-1:0] hq_mem [2];
  logic [0:0]      hq_rd_q, hq_wr_q;
  logic [2:0]      hq_cnt_q;
  logic            hq_full_eff, enq_ok;
  assign hq_full_eff = (hq_cnt_q == 3'd2) && !host_ack;
  assign enq_ok      = enq_v && !hq_full_eff;
  logic [HQ_W-1:0] hq_head;
  assign hq_head   = hq_mem[hq_rd_q];
  assign host_kind = (hq_cnt_q == 3'd0) ? 3'd0 : hq_head[46:44];
  assign host_e    = hq_head[43:42];
  assign host_a    = {6'd0, hq_head[41:32]};
  assign host_w    = hq_head[31:0];
  always_ff @(posedge clk) begin
    if (clear) begin
      hq_rd_q <= '0; hq_wr_q <= '0; hq_cnt_q <= '0;
    end else begin
      if (enq_ok) begin
        hq_mem[hq_wr_q] <= {enq_kind, enq_e, enq_a, enq_w};
        hq_wr_q <= hq_wr_q + 1'd1;
      end
      if (host_ack) hq_rd_q <= hq_rd_q + 1'd1;
      hq_cnt_q <= hq_cnt_q + 3'(enq_ok) - 3'(host_ack);
    end
  end

  // ---- result queue (depth 2) ----------------------------------------------------------------------------------
  logic [32:0] rq_mem [2];
  logic [0:0]  rq_rd_q, rq_wr_q;
  logic [2:0]  rq_cnt_q;
  logic [2:0]  rq_base;      // count after this clk's SPI pop and landing
  logic        room_apply;   // the model's rq_room() at apply time
  logic        p2_v, p2_ok;
  logic [31:0] p2_w;
  assign rq_base      = rq_cnt_q - 3'(rd_req && rq_cnt_q != 3'd0) + 3'(res_valid);
  assign host_rq_room = (rq_cnt_q - 3'(rd_req && rq_cnt_q != 3'd0) + 3'(res_valid)) < 3'd2;
  assign room_apply   = (rq_base + 3'(hp_next)) < 3'd2;
  assign rd_valid     = rq_cnt_q != 3'd0;
  assign rd_data      = rq_mem[rq_rd_q][31:0];
  assign rd_ok        = rd_valid ? rq_mem[rq_rd_q][32] : 1'b1;

  // ---- FIFO-mode ops and drops ----------------------------------------------------------------------------------
  always_comb begin
    fifo_push = '0; fifo_din = '0; fifo_pop = '0; commit_rx = '0; ovf_set = '0; hostq_ovf_set = 1'b0; fifo_unf_set = '0;
    p2_v = 1'b0; p2_ok = 1'b1; p2_w = '0;
    for (int k = 0; k < N; k++) begin
      // pushes into the TX FIFO (ring-mode pushes go through hostq)
      if (spi_push && hq_eng == 2'(k) && !push_ring) begin
        fifo_push[k] = 1'b1; fifo_din[k*32 +: 32] = hq_wdata;
      end else if (dbg_push[k] && !tx_ring_en[k]) begin
        fifo_push[k] = 1'b1; fifo_din[k*32 +: 32] = dbg_din[k*32 +: 32];
      end
      if (fifo_push[k] && !host_room[k]) ovf_set[k] = 1'b1;
      // commits
      if (commit_valid && commit_eng == 2'(k)) begin
        if (rx_ring_en[k]) commit_rx[k] = 1'b1; else fifo_pop[k] = 1'b1;
      end
    end
    // ring-mode push into a full hostq overflows that engine
    if (enq_v && hq_full_eff && enq_kind == 3'd4) ovf_set[enq_e] = 1'b1;
    if (enq_v && hq_full_eff && (enq_kind == 3'd1 || enq_kind == 3'd5)) hostq_ovf_set = 1'b1;
    // read ops
    if (enq_v && hq_full_eff && (enq_kind == 3'd2 || enq_kind == 3'd3)) begin
      p2_v = room_apply; p2_ok = 1'b0; p2_w = '0;       // a read that finds hostq full returns 0 (no flag)
    end
    // FIFO-mode back-door pop (Chip.pop_rx, ring off): an empty FIFO is host_unf, a full result queue leaves the word
    // and sets hostq_ovf, otherwise the head lands in the result queue and leaves the FIFO in this clk
    if (dpop_any && !rx_ring_en[dpop_k]) begin
      if (!chain_v[dpop_k]) fifo_unf_set[dpop_k] = 1'b1;
      else if (!room_apply) hostq_ovf_set = 1'b1;
      else begin
        fifo_pop[dpop_k] = 1'b1;
        p2_v = 1'b1; p2_ok = 1'b1; p2_w = chain_h[dpop_k*32 +: 32];
      end
    end
    // FIFO-mode peek: sampled the clk after the op, so it sees the FIFO after this op's own commit pop (the model
    // applies commit before peek); a read that finds no room is a no-op
    if (pk_v_q && room_apply) begin
      for (int k = 0; k < N; k++) begin
        if (pk_e_q == 2'(k)) begin
          p2_v = 1'b1;
          if (pk_off_q ? rx_two[k] : !rx_empty[k]) begin
            p2_ok = 1'b1; p2_w = pk_off_q ? rx_second[k*32 +: 32] : rx_dout[k*32 +: 32];
          end else begin
            p2_ok = 1'b0; p2_w = '0;
          end
        end
      end
    end
  end
  always_ff @(posedge clk) begin
    if (clear) pk_v_q <= 1'b0;
    else begin
      pk_v_q <= spi_peek && !peek_ring;
      pk_e_q <= hq_eng;
      pk_off_q <= hq_addr[0];
    end
  end

  logic [0:0] rq_wr_a, rq_wr_b;
  always_comb begin
    rq_wr_a = rq_wr_q + 1'(res_valid);
    rq_wr_b = rq_wr_a + 1'(p2_v);
  end
  always_ff @(posedge clk) begin
    if (clear) begin
      rq_rd_q <= '0; rq_wr_q <= '0; rq_cnt_q <= '0;
    end else begin
      if (res_valid)  rq_mem[rq_wr_q] <= {res_ok, res_word};
      if (p2_v)      rq_mem[rq_wr_a] <= {p2_ok, p2_w};
      rq_wr_q <= rq_wr_b;
      if (rd_req && rq_cnt_q != 3'd0) rq_rd_q <= rq_rd_q + 1'd1;
      rq_cnt_q <= rq_cnt_q - 3'(rd_req && rq_cnt_q != 3'd0) + 3'(res_valid) + 3'(p2_v);
    end
  end
  wire unused_ok = &{1'b0, hq_addr[15:9], rq_base[2]};
endmodule
