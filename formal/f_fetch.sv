// The fetch pipeline never executes a stale instruction, and it is never slower than docs/isa.md says.
//   A (fresh)  whenever a tick is allowed and no injected word is pending, the instruction register holds the word that
//              program memory holds at pc: after any jump, wrap, restart, reset, EXEC or host write.
//   B (exec)   while an injected word is pending, the instruction register holds exactly that word.
//   C (exact)  `ok` is low after a reset or a program write for 2 clks and after a restart or a tick for 1 clk, and
//              high in every other clk ("Pipelined fetch", rules 3 and 4). The reference is a delay line of the
//              events, not a counter like the one in the RTL.
// Program memory is modelled at one address `a`, chosen freely before the first clk and then fixed, so a proof for `a` is a
// proof for every address. All other addresses read as arbitrary data. The macro does not read in a clk in which it
// writes: its output holds. Writes are allowed in any clk, which is more than the host interface permits.
module f_fetch (
    input logic        clk, clear_i, restart, advance_i, pc_load, wrap_en, go_i, wr, exec_load_i, exec_drop,
    input logic [7:0]  a_i, pc_load_val, wrap_bottom, wrap_top, wr_addr,
    input logic [31:0] m_i, wr_data, other, exec_word
);
  logic        f_init = 1'b1;
  logic [7:0]  a, addr, pc;
  logic [31:0] m, q, instr, w;
  logic        pend, ok;
  wire clear     = clear_i || f_init;
  // rules of the engine: a tick needs `ok`; pc advances only in a tick; a pending word leaves only in a tick, a
  // restart or a reset
  wire go        = go_i && ok;
  wire advance   = advance_i && go;
  wire exec_load = exec_load_i && !clear && !restart;
  wire exec_hold = !clear && !restart && (exec_load || (pend && !(go && exec_drop)));

  fetch dut (.clk, .clear, .run(1'b1), .restart, .advance, .pc_load, .pc_load_val, .wrap_en, .wrap_bottom, .wrap_top,
             .exec_hold, .exec_load, .exec_word, .imem_q(q), .imem_wr(wr), .go, .ok, .imem_addr(addr), .pc, .instr);

  logic [1:0] slow;   // reset or program write, 1 and 2 clks ago
  logic       fast;   // restart or tick, 1 clk ago
  logic       f_wr = 1'b0;   // cover only: address a was written
  always_ff @(posedge clk) begin
    f_init <= 1'b0;
    a      <= f_init ? a_i : a;
    m      <= f_init ? m_i : (wr && wr_addr == a) ? wr_data : m;
    if (!wr) q <= (addr == a) ? (f_init ? m_i : m) : other;
    pend   <= exec_hold;
    if (exec_load) w <= exec_word;
    slow   <= {slow[0], clear || wr};
    fast   <= restart || go;
    if (wr && wr_addr == a && !f_init) f_wr <= 1'b1;
  end

  always_comb if (!f_init) begin
    if (ok && !pend && pc == a) a_fresh: assert (instr == m);
    if (pend)                   a_exec:  assert (instr == w);
    a_exact: assert (ok == !(slow[0] || slow[1] || fast));
    // two invariants that make the proof inductive
    if (!slow[0] && pc == a) i_q: assert (q == m);
    i_blk:   assert (dut.blk_q != 2'd3);
    c_wr:   cover (ok && f_wr && !pend && pc == a);
    c_exec: cover (ok && pend && f_wr);
  end
endmodule
