// DMEM TDM rings and chaining (R7b). Mirrors sw/polyglot/dmem.py Dmem.serve (docs/isa.md "DMEM, rings and
// chaining"): TDM slot = cycle mod (N+1) (slot N = host), per-engine TX and RX rings (head/tail/count here; base/size
// are the regmap's registers, taken as ports), RX->TX chaining, one DMEM access per clk on the single 512x32 macro
// (registered read, data on `ram_q` the clk after the access).
//
// Scope: the host request queue (hostq, depth 4) and the host result queue (depth 4) stay OUTSIDE (spi/regmap): this
// module sees the head request (`host_kind`) and acks it when it is served in the host slot.
//
// Per-clk order (model order): [host read data lands -> result] [engine read lands -> tx push] [slot action]
// then, at the same edge: ring set (config) -> host commit -> TX flush (each also drops a read issued this clk).
// Inputs describing engine FIFOs are the state AFTER this clk's engine step (the model serves after the engines
// stepped). tx_room1[j] = len(tx_fifo[j]) < depth, tx_room2[j] = len(tx_fifo[j]) + 1 < depth; the landing read of
// this clk is accounted here (a landed word is not in-flight any more at action time).
//   tx_land[j]  : push ram_q into tx_fifo[j] (landing of the read issued last clk)
//   tx_chain[j] : push chain_w into tx_fifo[j] (chain_fifo move); may coincide with tx_land[j] -> FIFO needs 2 pushes
//   rx_pop[e]   : pop rx_fifo[e] (its head word is rx_head[e], post-step view)
// Ring registers: base/size ports must hold the OLD value in the clk of a set pulse (config applies after serve).
// 2-bit engine indices address N-entry arrays (N <= 4): width lint is waived for that.
/* verilator lint_off WIDTHTRUNC */
/* verilator lint_off WIDTHEXPAND */
module dmem_rings #(
    parameter int N = 2
) (
    input  logic            clk,
    input  logic            clear,
    // engine FIFO views (post engine step)
    input  logic [N-1:0]    rx_ne,
    input  logic [N*32-1:0] rx_head,
    input  logic [N-1:0]    tx_room1,
    input  logic [N-1:0]    tx_room2,
    // regmap config
    input  logic [N*9-1:0]  tx_base,
    input  logic [N*10-1:0] tx_size,
    input  logic [N*9-1:0]  rx_base,
    input  logic [N*10-1:0] rx_size,
    input  logic [N*4-1:0]  rx_dest,
    // host/config end-of-clk pulses
    input  logic [N-1:0]    set_tx,
    input  logic [N-1:0]    set_rx,
    input  logic [N-1:0]    commit_rx,
    input  logic [N-1:0]    flush_tx,
    // engine side outputs
    output logic [N-1:0]    rx_pop,
    output logic [N-1:0]    tx_land,
    output logic [N-1:0]    tx_chain,
    output logic [31:0]     chain_w,
    // host side: head request of the external hostq
    input  logic [2:0]      host_kind,   // 0 none 1 dwr 2 drd 3 peek 4 push 5 pop
    input  logic [1:0]      host_e,
    input  logic [15:0]     host_a,      // dwr/drd address, peek index
    input  logic [31:0]     host_w,
    input  logic            host_rq_room, // result queue can take one more word after this clk's landing
    output logic            host_ack,
    output logic [N-1:0]    host_ovf_set,
    output logic [N-1:0]    host_unf_set,
    output logic            res_valid,
    output logic            res_ok,
    output logic [31:0]     res_word,
    // DMEM macro
    output logic            ram_en,
    output logic            ram_we,
    output logic [8:0]      ram_addr,
    output logic [31:0]     ram_wdata,
    input  logic [31:0]     ram_q,
    // state (co-sim visible)
    output logic [$clog2(N+1)-1:0] slot_q,
    output logic [N-1:0]    prio_q,
    output logic            rdp_valid,
    output logic [1:0]      rdp_e,
    output logic            hp_valid,
    output logic [N*9-1:0]  tx_head_o, tx_tail_o, rx_head_o, rx_tail_o,
    output logic [N*10-1:0] tx_cnt_o, rx_cnt_o
);
  localparam int SW = $clog2(N + 1);
  logic [8:0]  txh_q[N], txt_q[N], rxh_q[N], rxt_q[N];
  logic [9:0]  txc_q[N], rxc_q[N];
  logic [N-1:0] prio_r;
  logic        rdp_v_q, hp_v_q, hp_ok_q;
  logic [1:0]  rdp_e_q;
  logic [SW-1:0] slot_r;

  // next state
  logic [8:0]  txh_a[N], txt_a[N], rxh_a[N], rxt_a[N];
  logic [9:0]  txc_a[N], rxc_a[N];
  logic [N-1:0] prio_a, tx_land_a, tx_chain_a, rx_pop_a, ovf_a, unf_a;
  logic        rdp_v_a, hp_v_a, hp_ok_a, ack_a, en_a, we_a;
  logic [1:0]  rdp_e_a;
  logic [8:0]  addr_a;
  logic [31:0] wdata_a;
  logic [3:0]  d;
  logic        rxa_ring, rxa_cring, rxa_cfifo, txa_rd, room_d, room_e, rx_act, use_rx;
  logic [1:0]  e, dj;
  logic [9:0]  hi;  // head + idx
  logic [9:0]  size_t, size_r;

  function automatic logic [8:0] inc(input logic [8:0] i, input logic [9:0] sz);
    inc = ({1'b0, i} + 10'd1 == sz) ? 9'd0 : (i + 9'd1);
  endfunction

  always_comb begin
    for (int k = 0; k < N; k++) begin
      txh_a[k] = txh_q[k]; txt_a[k] = txt_q[k]; rxh_a[k] = rxh_q[k]; rxt_a[k] = rxt_q[k];
      txc_a[k] = txc_q[k]; rxc_a[k] = rxc_q[k];
    end
    prio_a = prio_r; tx_land_a = '0; tx_chain_a = '0; rx_pop_a = '0; ovf_a = '0; unf_a = '0;
    rdp_v_a = 1'b0; rdp_e_a = rdp_e_q; hp_v_a = 1'b0; hp_ok_a = 1'b1; ack_a = 1'b0;
    en_a = 1'b0; we_a = 1'b0; addr_a = '0; wdata_a = '0;
    d = '0; rxa_ring = 0; rxa_cring = 0; rxa_cfifo = 0; txa_rd = 0; room_d = 0; room_e = 0; rx_act = 0;
    use_rx = 0; dj = '0; hi = '0; size_t = '0; size_r = '0;
    e = 2'(slot_r);
    // landing of last clk's engine read
    for (int k = 0; k < N; k++) tx_land_a[k] = rdp_v_q && (rdp_e_q == 2'(k));

    if (slot_r == SW'(N)) begin
      // ---- host slot ----
      if (host_kind != 3'd0 && !((host_kind == 3'd2 || host_kind == 3'd3 || host_kind == 3'd5) && !host_rq_room)) begin
        ack_a = 1'b1;
        case (host_kind)
          3'd1: begin en_a = 1; we_a = 1; addr_a = host_a[8:0]; wdata_a = host_w; end
          3'd2: begin
            hp_v_a = 1; hp_ok_a = (host_a < 16'd512);
            if (host_a < 16'd512) begin en_a = 1; addr_a = host_a[8:0]; end
          end
          3'd3: begin  // peek rx ring lookahead
            hp_v_a = 1;
            size_r = rx_size[host_e*10 +: 10];
            hi = {1'b0, rxh_q[host_e]} + host_a[9:0];
            hp_ok_a = (host_a < 16'(rxc_q[host_e])) && size_r != 0;
            if (hp_ok_a) begin
              en_a = 1;
              addr_a = rx_base[host_e*9 +: 9] + ((hi >= size_r) ? 9'(hi - size_r) : hi[8:0]);
            end
          end
          3'd4: begin  // push into the TX ring
            size_t = tx_size[host_e*10 +: 10];
            if (size_t != 0 && txc_q[host_e] < size_t) begin
              en_a = 1; we_a = 1; addr_a = tx_base[host_e*9 +: 9] + txt_q[host_e]; wdata_a = host_w;
              txt_a[host_e] = inc(txt_q[host_e], size_t);
              txc_a[host_e] = txc_q[host_e] + 10'd1;
            end else begin
              ovf_a[host_e] = 1'b1;
            end
          end
          default: begin  // 5: pop from the RX ring
            size_r = rx_size[host_e*10 +: 10];
            if (size_r != 0 && rxc_q[host_e] != 0) begin
              en_a = 1; addr_a = rx_base[host_e*9 +: 9] + rxh_q[host_e];
              rxh_a[host_e] = inc(rxh_q[host_e], size_r);
              rxc_a[host_e] = rxc_q[host_e] - 10'd1;
              hp_v_a = 1;
            end else begin
              unf_a[host_e] = 1'b1;
            end
          end
        endcase
      end
    end else begin
      // ---- engine slot e ----
      d = rx_dest[e*4 +: 4];
      size_r = rx_size[e*10 +: 10];
      size_t = tx_size[e*10 +: 10];
      room_e = (rdp_v_q && rdp_e_q == e) ? tx_room2[e] : tx_room1[e];
      if (rx_ne[e]) begin
        if (d == 4'hF) begin
          rxa_ring = size_r != 0 && rxc_q[e] < size_r;
        end else begin
          dj = d[1:0];
          if (tx_size[dj*10 +: 10] != 0) rxa_cring = txc_q[dj] < tx_size[dj*10 +: 10];
          else begin
            room_d = (rdp_v_q && rdp_e_q == dj) ? tx_room2[dj] : tx_room1[dj];
            rxa_cfifo = room_d;
          end
        end
      end
      rx_act = rxa_ring | rxa_cring | rxa_cfifo;
      txa_rd = size_t != 0 && txc_q[e] != 0 && room_e;
      if (rx_act && txa_rd) begin
        use_rx = (prio_r[e] == 1'b0);
        prio_a[e] = ~prio_r[e];
      end else begin
        use_rx = rx_act;
      end
      if (rx_act && use_rx) begin
        rx_pop_a[e] = 1'b1;
        wdata_a = rx_head[e*32 +: 32];
        if (rxa_ring) begin
          en_a = 1; we_a = 1; addr_a = rx_base[e*9 +: 9] + rxt_q[e];
          rxt_a[e] = inc(rxt_q[e], size_r);
          rxc_a[e] = rxc_q[e] + 10'd1;
        end else if (rxa_cring) begin
          en_a = 1; we_a = 1; addr_a = tx_base[dj*9 +: 9] + txt_q[dj];
          txt_a[dj] = inc(txt_q[dj], tx_size[dj*10 +: 10]);
          txc_a[dj] = txc_q[dj] + 10'd1;
        end else begin
          tx_chain_a[dj] = 1'b1;
        end
      end else if (txa_rd) begin
        en_a = 1; addr_a = tx_base[e*9 +: 9] + txh_q[e];
        txh_a[e] = inc(txh_q[e], size_t);
        txc_a[e] = txc_q[e] - 10'd1;
        rdp_v_a = 1'b1;
        rdp_e_a = e;
      end
    end

    // ---- end-of-clk host/config ops: set_ring -> commit_rx -> flush_tx ----
    for (int k = 0; k < N; k++) begin
      if (set_tx[k]) begin txh_a[k] = '0; txt_a[k] = '0; txc_a[k] = '0; end
      if (set_rx[k]) begin rxh_a[k] = '0; rxt_a[k] = '0; rxc_a[k] = '0; end
      if ((set_tx[k] | set_rx[k]) && rdp_v_a && rdp_e_a == 2'(k)) rdp_v_a = 1'b0;
      if (commit_rx[k] && rxc_a[k] != 0) begin
        rxh_a[k] = inc(rxh_a[k], rx_size[k*10 +: 10]);
        rxc_a[k] = rxc_a[k] - 10'd1;
      end
      if (flush_tx[k]) begin
        txh_a[k] = '0; txt_a[k] = '0; txc_a[k] = '0;
        if (rdp_v_a && rdp_e_a == 2'(k)) rdp_v_a = 1'b0;
      end
    end
  end

  always_ff @(posedge clk) begin
    if (clear) begin
      for (int k = 0; k < N; k++) begin
        txh_q[k] <= '0; txt_q[k] <= '0; rxh_q[k] <= '0; rxt_q[k] <= '0; txc_q[k] <= '0; rxc_q[k] <= '0;
      end
      prio_r <= '0; rdp_v_q <= 1'b0; rdp_e_q <= '0; hp_v_q <= 1'b0; hp_ok_q <= 1'b1; slot_r <= '0;
    end else begin
      for (int k = 0; k < N; k++) begin
        txh_q[k] <= txh_a[k]; txt_q[k] <= txt_a[k]; rxh_q[k] <= rxh_a[k]; rxt_q[k] <= rxt_a[k];
        txc_q[k] <= txc_a[k]; rxc_q[k] <= rxc_a[k];
      end
      prio_r <= prio_a; rdp_v_q <= rdp_v_a; rdp_e_q <= rdp_e_a; hp_v_q <= hp_v_a; hp_ok_q <= hp_ok_a;
      slot_r <= (slot_r == SW'(N)) ? '0 : slot_r + SW'(1);
    end
  end

  assign rx_pop       = rx_pop_a;
  assign tx_land      = tx_land_a;
  assign tx_chain     = tx_chain_a;
  assign chain_w      = rx_head[e*32 +: 32];
  assign host_ack     = ack_a;
  assign host_ovf_set = ovf_a;
  assign host_unf_set = unf_a;
  assign res_valid    = hp_v_q;
  assign res_ok       = hp_ok_q;
  assign res_word     = hp_ok_q ? ram_q : 32'd0;
  assign ram_en       = en_a;
  assign ram_we       = we_a;
  assign ram_addr     = addr_a;
  assign ram_wdata    = wdata_a;
  assign slot_q       = slot_r;
  assign prio_q       = prio_r;
  assign rdp_valid    = rdp_v_q;
  assign rdp_e        = rdp_e_q;
  assign hp_valid     = hp_v_q;
  for (genvar k = 0; k < N; k++) begin : g_o
    assign tx_head_o[k*9 +: 9]  = txh_q[k];
    assign tx_tail_o[k*9 +: 9]  = txt_q[k];
    assign rx_head_o[k*9 +: 9]  = rxh_q[k];
    assign rx_tail_o[k*9 +: 9]  = rxt_q[k];
    assign tx_cnt_o[k*10 +: 10] = txc_q[k];
    assign rx_cnt_o[k*10 +: 10] = rxc_q[k];
  end

`ifdef FORMAL
  // Reachability invariants that make the room2 terms of room_e / room_d redundant (see formal/dmem_room.sby).
  // Contract assumed of the regmap: tx_size[k] changes only the clk after a set_tx[k] pulse (or clear).
  logic f_first = 1'b1;
  logic [N*10-1:0] f_psz;
  logic [N-1:0]    f_pset;
  logic            f_pclr;
  logic [N*10-1:0] f_szq;   // tx_size as seen in the clk the read was issued
  always_ff @(posedge clk) begin
    f_first <= 1'b0; f_psz <= tx_size; f_pset <= set_tx; f_pclr <= clear;
    f_szq <= tx_size;
  end
  always @* begin
    if (f_first) assume (clear);
    else for (int k = 0; k < N; k++)
      assume (tx_size[k*10 +: 10] == f_psz[k*10 +: 10] || f_pset[k] || f_pclr);
    if (!f_first) begin
      assert (slot_r <= SW'(N));
      // issued read: slot owner, tx ring configured, not cancelled in the same clk
      if (rdp_v_a) assert (slot_r == SW'(rdp_e_a) && tx_size[rdp_e_a*10 +: 10] != 0 && !set_tx[rdp_e_a]);
      // landing read: never the slot owner (room_e), and its engine has a TX ring (room_d needs size 0)
      if (rdp_v_q) begin
        assert (!f_pclr && !f_pset[rdp_e_q]);
        assert (slot_r != SW'(rdp_e_q));
        assert (f_szq[rdp_e_q*10 +: 10] != 0);
        assert (tx_size[rdp_e_q*10 +: 10] != 0);
      end
    end
  end
`endif
endmodule
