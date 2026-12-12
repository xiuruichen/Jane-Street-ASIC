// F1a/F1 (c): FIFO invariants and the engine's FIFO-facing rules. Attached with `bind` (rtl/ untouched).
// `f_fifo_chk` binds into every `fifo` (u_rxf; the TX FIFO is fifo_tx2, see f_fifo_tx2_chk below) and holds an independent shift-queue model of the port rules
// in rtl/fifo.sv's header: pop is accepted when not empty (or empty with a same-clk push, the word goes straight
// out), push is accepted when not full (or full with an accepted same-clk pop); a refused op changes nothing here
// (the engine/chip layers raise the sticky flags); flush and clear empty the FIFO.
module f_fifo_chk #(
    parameter int WIDTH = 32,
    parameter int DEPTH = 2
) (
    input logic                              clk,
    input logic                              clear,
    input logic                              flush,
    input logic                              push,
    input logic [WIDTH-1:0]                  din,
    input logic                              pop,
    input logic [WIDTH-1:0]                  dout,
    input logic [WIDTH-1:0]                  second,
    input logic                              empty,
    input logic                              full,
    input logic [$clog2(DEPTH+1)-1:0]        count,
    input logic [$clog2(DEPTH)-1:0]          rd_q,
    input logic [$clog2(DEPTH)-1:0]          wr_q
);
  localparam int CW = $clog2(DEPTH + 1);
  localparam int PW = $clog2(DEPTH);
  logic             valid_q = 1'b0;
  logic [WIDTH-1:0] q [DEPTH];
  logic [CW-1:0]    n_q = '0;
  // model of this clk's accepted ops
  logic m_pop, m_push;
  assign m_pop  = pop && (n_q != '0 || push);
  assign m_push = push && (n_q != CW'(DEPTH) || m_pop);

  logic [CW-1:0]    n_nxt;
  logic [WIDTH-1:0] q_nxt [DEPTH];
  always_comb begin
    n_nxt = n_q;
    for (int i = 0; i < DEPTH; i++) q_nxt[i] = q[i];
    if (m_pop && n_q != '0) begin
      for (int i = 0; i < DEPTH - 1; i++) q_nxt[i] = q[i + 1];
      n_nxt = n_q - CW'(1);
    end
    if (m_push && !(m_pop && n_q == '0)) begin
      q_nxt[n_nxt[PW-1:0]] = din;
      n_nxt = n_nxt + CW'(1);
    end
  end
  always_ff @(posedge clk) begin
    if (clear || flush) begin
      n_q <= '0;
      if (clear) valid_q <= 1'b1;
    end else begin
      n_q <= n_nxt;
      for (int i = 0; i < DEPTH; i++) q[i] <= q_nxt[i];
    end
  end

  always_comb begin
    if (valid_q) begin
      // C1 no overflow, no underflow: the count stays in [0, DEPTH] and matches the model of accepted ops
      assert (count <= CW'(DEPTH));
      assert (count == n_q);
      // C2 flags and pointers are consistent with the count
      assert (empty == (count == '0));
      assert (full == (count == CW'(DEPTH)));
      assert (PW'(wr_q - rd_q) == PW'(count));
      // C3 integrity: the head word is the oldest accepted push (refused pushes were dropped)
      if (!empty) assert (dout == q[0]);
      if (count >= 2) assert (second == q[1]);
    end
  end
  always_comb begin
    // (the refused-push/refused-pop corners are structurally unreachable in one of the two instances: the engine
    // never pushes RX when full nor pops TX when empty, so they are checked by C1/C3 only)
    cover (valid_q && full);
    cover (valid_q && !empty && !full);
    cover (valid_q && push && pop && !empty);
    cover (valid_q && empty && push);
  end
endmodule

bind fifo f_fifo_chk #(.WIDTH(WIDTH), .DEPTH(DEPTH)) u_f_fifo (.*, .rd_q(rd_q), .wr_q(wr_q));

// The TX FIFO (fifo_tx2) has two writers: port A (a chain move or ring landing) and port B (the host push), served in
// that order after the engine's pop (docs/isa.md "Per-clk service order"). Independent shift-queue model: pop first
// (only from a non-empty FIFO), then A if there is room, then B if there is still room; a refused push is dropped.
// Both words of one clk must land, A first. `room_*` are checked against the model's room at each step.
module f_fifo_tx2_chk #(
    parameter int WIDTH = 32,
    parameter int DEPTH = 2
) (
    input logic                              clk,
    input logic                              clear,
    input logic                              flush,
    input logic                              push_a,
    input logic [WIDTH-1:0]                  din_a,
    input logic                              push_b,
    input logic [WIDTH-1:0]                  din_b,
    input logic                              pop,
    input logic [WIDTH-1:0]                  dout,
    input logic                              empty,
    input logic                              full,
    input logic                              room_a,
    input logic                              room_a2,
    input logic                              room_b,
    input logic [$clog2(DEPTH+1)-1:0]        count,
    input logic [$clog2(DEPTH)-1:0]          rd_q,
    input logic [$clog2(DEPTH)-1:0]          wr_q
);
  localparam int CW = $clog2(DEPTH + 1);
  localparam int PW = $clog2(DEPTH);
  logic             valid_q = 1'b0;
  logic [WIDTH-1:0] q [DEPTH];
  logic [CW-1:0]    n_q = '0;
  logic [CW-1:0]    n_p, n_a, n_b;
  logic [WIDTH-1:0] q_nxt [DEPTH];
  logic             m_a, m_b;
  always_comb begin
    for (int i = 0; i < DEPTH; i++) q_nxt[i] = q[i];
    n_p = n_q;
    if (pop && n_q != '0) begin
      for (int i = 0; i < DEPTH - 1; i++) q_nxt[i] = q[i + 1];
      n_p = n_q - CW'(1);
    end
    m_a = push_a && n_p != CW'(DEPTH);
    n_a = n_p;
    if (m_a) begin
      q_nxt[n_p[PW-1:0]] = din_a;
      n_a = n_p + CW'(1);
    end
    m_b = push_b && n_a != CW'(DEPTH);
    n_b = n_a;
    if (m_b) begin
      q_nxt[n_a[PW-1:0]] = din_b;
      n_b = n_a + CW'(1);
    end
  end
  always_ff @(posedge clk) begin
    if (clear || flush) begin
      n_q <= '0;
      if (clear) valid_q <= 1'b1;
    end else begin
      n_q <= n_b;
      for (int i = 0; i < DEPTH; i++) q[i] <= q_nxt[i];
    end
  end
  always_comb begin
    if (valid_q) begin
      assert (count <= CW'(DEPTH));
      assert (count == n_q);
      assert (empty == (count == '0));
      assert (full == (count == CW'(DEPTH)));
      assert (PW'(wr_q - rd_q) == PW'(count));
      if (!empty) assert (dout == q[0]);
      // room: port A needs a free slot after the pop; port B needs one after the pop and an accepted port A
      assert (room_a == (n_p != CW'(DEPTH)));
      assert (room_a2 == (n_p + CW'(1) < CW'(DEPTH)));
      assert (room_b == (n_a != CW'(DEPTH)));
    end
  end
  always_comb begin
    cover (valid_q && push_a && push_b && m_a && m_b);          // both writers land in one clk
    cover (valid_q && push_a && push_b && m_a && !m_b);         // A lands, B refused (full after A)
    cover (valid_q && push_a && push_b && pop && n_q == CW'(DEPTH) && m_a && !m_b);
    cover (valid_q && full && !room_a);
  end
endmodule

bind fifo_tx2 f_fifo_tx2_chk #(.WIDTH(WIDTH), .DEPTH(DEPTH)) u_f_fifo_tx2 (.*, .rd_q(rd_q), .wr_q(wr_q));

// Engine-facing rules: the engine never pushes a FIFO that is full (nor pops one that is empty) unless the host's
// same-clk op frees it; a non-blocking PUSH on a full RX FIFO only raises the sticky `overflow` flag, which never
// drops back before the next clear; a non-blocking PULL on an empty TX FIFO copies X into the OSR and takes no word.
module f_eng_fifo_chk (
    input logic        clk,
    input logic        clear,
    input logic        adv,
    input logic        rx_push,
    input logic        tx_pop,
    input logic        rxf_full,
    input logic        txf_empty,
    input logic        host_rx_pop,
    input logic        host_tx_push,
    input logic        ovf_set,
    input logic        cfg_we,
    input logic [31:0] cfg_wdata,
    input logic [$bits(isa_pkg::REG_E_FLAGS_OFF)-1:0] cfg_addr,
    input logic        ovf_q,
    input logic        is_pp,
    input logic        pp_pull,
    input logic        pp_skip,
    input logic [31:0] x_q,
    input logic [31:0] osr_q,
    input logic [5:0]  osr_cnt_q,
    input logic [31:0] txf_dout
);
  logic        valid_q = 1'b0;
  logic        p_ovf_set_q = 1'b0, p_pull_q = 1'b0, p_pull_empty_q = 1'b0;
  logic [31:0] p_x_q, p_word_q;
  always_ff @(posedge clk) begin
    if (clear) valid_q <= 1'b1;
    p_ovf_set_q    <= !clear && ovf_set;
    p_pull_q       <= !clear && adv && is_pp && pp_pull && !pp_skip;
    p_pull_empty_q <= !clear && adv && is_pp && pp_pull && !pp_skip && txf_empty;
    p_x_q          <= x_q;
    p_word_q       <= txf_dout;
  end
  logic p_ovf_q = 1'b0;
  logic p_ack_q = 1'b0;
  always_ff @(posedge clk) begin
    p_ovf_q <= !clear && ovf_q;
    p_ack_q <= !clear && cfg_we && cfg_addr == isa_pkg::REG_E_FLAGS_OFF && cfg_wdata[4];
  end

  always_comb begin
    if (valid_q && !clear) begin
      // C4 the engine pushes RX only when it has room (or the host pops the same clk); pops TX only when it has a word
      if (rx_push && rxf_full) assert (host_rx_pop);
      if (tx_pop) assert (!txf_empty);   // the TX FIFO has no empty-pop bypass: a stalled PULL never pops
      // C5 `overflow` is set by a non-blocking PUSH on a full RX FIFO (the word is dropped: no engine push) and is sticky
      if (ovf_set) assert (!rx_push);
      // Host W1C follows the engine tick, including simultaneous overflow.
      assert (ovf_q == ((p_ovf_q || p_ovf_set_q) && !p_ack_q));
      // C6 non-blocking PULL on an empty TX FIFO: OSR gets X, count 0, no pop; otherwise the FIFO word
      if (p_pull_q) assert (osr_cnt_q == '0);
      if (p_pull_empty_q) assert (osr_q == p_x_q);
      if (p_pull_q && !p_pull_empty_q) assert (osr_q == p_word_q);
      if (adv && is_pp && pp_pull && !pp_skip && txf_empty) assert (!tx_pop);
    end
  end
  always_comb begin
    cover (valid_q && !clear && ovf_set);
    cover (valid_q && !clear && p_ack_q && p_ovf_set_q);
    cover (valid_q && !clear && adv && is_pp && pp_pull && !pp_skip && txf_empty);
    cover (valid_q && !clear && adv && is_pp && pp_pull && !pp_skip && !txf_empty);
  end
endmodule

bind engine f_eng_fifo_chk u_f_eng_fifo (.*);
