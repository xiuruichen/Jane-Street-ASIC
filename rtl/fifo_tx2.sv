// Mirrors: the engine tx_fifo with its TWO writers (docs/isa.md "Per-clk service order": ring and chain moves are
// served first, then the queued host ops, so a chain/ring landing and a host push can both hit one TX FIFO in one
// clk and BOTH must land, in that order). Pointer FIFO, DEPTH a power of two.
//   * port A (`push_a`): a DMEM ring landing or a chain move. It is accepted when the FIFO is not full after the
//     engine's pop of this clk (`room_a`). A ring landing needs tx_size != 0 and a chain move needs tx_size == 0
//     (formal/dmem_room.sby), so port A never carries two words.
//   * port B (`push_b`): the host push. It is accepted when there is room after the engine's pop AND after port
//     A's accepted word (`room_b`). Word order in the FIFO: A first, then B.
//   * the engine pop (`pop`, PULL / autopull) is applied first. It is only issued while the FIFO is not empty.
// `room_a` = tx_room1 and `room_b2` = tx_room2 of rtl/dmem_rings.sv (the room for a second word once port A is
// taken), `room_b` is the host-visible room after port A. A refused push changes nothing here; the chip layer
// raises the sticky host_ovf. `flush` (host restart) empties the FIFO and wins over every push and the pop.
// Storage has no reset: only `count` and the pointers do, and `dout` is meaningful only while `empty` is low.
module fifo_tx2 #(
    parameter int WIDTH = 32,
    parameter int DEPTH = 2
) (
    input  logic                     clk,
    input  logic                     clear,
    input  logic                     flush,
    input  logic                     push_a,
    input  logic [WIDTH-1:0]         din_a,
    input  logic                     push_b,
    input  logic [WIDTH-1:0]         din_b,
    input  logic                     pop,
    output logic [WIDTH-1:0]         dout,
    output logic                     empty,
    output logic                     full,
    output logic                     room_a,    // port A is accepted this clk (not full after the pop)
    output logic                     room_a2,   // two words fit after the pop (room for A and then B)
    output logic                     room_b,    // port B is accepted this clk (after the pop and an accepted port A)
    output logic [$clog2(DEPTH+1)-1:0] count
);
  localparam int PW = $clog2(DEPTH);
  localparam int CW = $clog2(DEPTH + 1);
  if (DEPTH < 2 || (DEPTH & (DEPTH - 1)) != 0) begin : g_chk_depth
    $error("fifo_tx2 DEPTH must be a power of two >= 2");
  end

  logic [WIDTH-1:0] mem [DEPTH];
  logic [PW-1:0]    rd_q, wr_q;
  logic [CW-1:0]    count_q, n_pop;
  logic             pop_ok, a_ok, b_ok;

  assign empty   = count_q == '0;
  assign full    = count_q == CW'(DEPTH);
  assign count   = count_q;
  assign dout    = mem[rd_q];
  assign pop_ok  = pop && !empty;
  assign n_pop   = pop_ok ? count_q - CW'(1) : count_q;          // occupancy after the engine's pop
  assign room_a  = n_pop != CW'(DEPTH);
  assign room_a2 = n_pop < CW'(DEPTH - 1);
  assign a_ok    = push_a && room_a;
  assign room_b  = a_ok ? room_a2 : room_a;
  assign b_ok    = push_b && room_b;

  always_ff @(posedge clk) begin
    if (clear || flush) begin
      rd_q    <= '0;
      wr_q    <= '0;
      count_q <= '0;
    end else begin
      wr_q    <= wr_q + PW'(a_ok) + PW'(b_ok);
      if (pop_ok) rd_q <= rd_q + PW'(1);
      count_q <= n_pop + CW'(a_ok) + CW'(b_ok);
    end
    // A writes the first free slot; B the next one when A also lands (the order the model serves them)
    if (a_ok) mem[wr_q] <= din_a;
    if (b_ok) mem[a_ok ? wr_q + PW'(1) : wr_q] <= din_b;
  end
endmodule
