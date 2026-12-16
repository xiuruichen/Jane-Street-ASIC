// Mirrors: the engine tx_fifo / rx_fifo (sw/polyglot/engine.py, "FIFOs, autopush, autopull" in docs/isa.md;
// `fifo_depth` is a build-time parameter, 2 or 4). Pointer FIFO, one producer and one consumer, DEPTH a power of
// two. The model applies the engine's own op first and the host op of the clk afterwards, so the two port rules
// follow the state AFTER the other side's op of the same clk:
//   * push is accepted when the FIFO is not full, or when it is full and a pop is accepted this clk (a host TX
//     push after an engine PULL freed a slot);
//   * pop is accepted when the FIFO is not empty, or when it is empty and a push is accepted this clk (a host RX
//     pop right after an engine PUSH: the word goes straight out and the FIFO stays empty; `dout` is NOT
//     bypassed, the popped word value is not observable until the host read path exists in R6).
// A refused push or pop changes nothing here; the engine and chip layers raise the sticky flags.
// `flush` (host restart) empties the FIFO and wins over push and pop. Storage has no reset: only `count` and the
// pointers do, and `dout` is meaningful only while `empty` is low.
module fifo #(
    parameter int WIDTH = 32,
    parameter int DEPTH = 4
) (
    input  logic                     clk,
    input  logic                     clear,
    input  logic                     flush,
    input  logic                     push,
    input  logic [WIDTH-1:0]         din,
    input  logic                     pop,
    output logic [WIDTH-1:0]         dout,
    output logic [WIDTH-1:0]         second,
    output logic                     empty,
    output logic                     full,
    output logic [$clog2(DEPTH+1)-1:0] count
);
  localparam int PW = $clog2(DEPTH);
  localparam int CW = $clog2(DEPTH + 1);
  if (DEPTH < 2 || (DEPTH & (DEPTH - 1)) != 0) begin : g_chk_depth
    $error("fifo DEPTH must be a power of two >= 2");
  end

  logic [WIDTH-1:0] mem [DEPTH];
  logic [PW-1:0]    rd_q, wr_q;
  logic [CW-1:0]    count_q;
  logic             push_ok, pop_ok;

  assign empty   = count_q == '0;
  assign full    = count_q == CW'(DEPTH);
  assign count   = count_q;
  assign dout    = mem[rd_q];
  assign second  = mem[rd_q + PW'(1)];
  assign pop_ok  = pop && (!empty || push);
  assign push_ok = push && (!full || pop_ok);

  always_ff @(posedge clk) begin
    if (clear || flush) begin
      rd_q    <= '0;
      wr_q    <= '0;
      count_q <= '0;
    end else begin
      if (push_ok) wr_q <= wr_q + PW'(1);
      if (pop_ok)  rd_q <= rd_q + PW'(1);
      if (push_ok && !pop_ok)      count_q <= count_q + CW'(1);
      else if (pop_ok && !push_ok) count_q <= count_q - CW'(1);
    end
    if (push_ok) mem[wr_q] <= din;
  end
endmodule
