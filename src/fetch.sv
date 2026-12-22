// Mirrors: the fetch/next-pc part of sw/lyrebird/engine.py Engine.step and sw/lyrebird/engine_ops.py
// (docs/isa.md "Tick behaviour": pc, hardware wrap v1.2, JMP/JTAB/OUT PC/MOV PC targets, host EXEC injection,
// restart to pc 0). IMEM is a synchronous SRAM macro outside this module (one read per clk): `imem_addr` is
// the address presented this clk, `imem_q` the word returned for the previous one.
// Pipelined fetch (docs/isa.md "Pipelined fetch", ruling 2026-12-16): the instruction register `ir_q` is loaded
// from imem_q every clk (except while it holds a pending EXEC word), so an instruction executes from a flop and the macro clock-to-output delay is a cycle of
// its own. Every clk presents imem_addr: pc again (hold), the sequential next pc (advance, with the v1.2 wrap),
// the jump target (advance with pc_load), or 0 (restart). pc <= imem_addr; the word of address A presented in
// clk t is in imem_q in t+1 and in ir_q in t+2. `ok` says a tick is allowed in this clk: no tick in the previous
// clk (guard; with the divider minimum of 2 clks this already holds after every advance, so ir_q = imem[pc]
// whenever it matters) and no refetch pending. A restart in clk r (address 0) allows the next tick in r+2, an IMEM
// write in clk w (no read in w, the macro output holds) in w+3, reset release in the 3rd clk (blk starts at 2).
// R2 scope: sequential, wrap, JMP target, restart. EXEC injection (exec_*) arrives with the engine core (R3).
module fetch (
    input  logic                    clk,
    input  logic                    clear,
    input  logic                    run,
    input  logic                    restart,
    input  logic                    advance,
    input  logic                    pc_load,
    input  logic [isa_pkg::ISA_IMEM_AW-1:0]  pc_load_val,
    input  logic                    wrap_en,
    input  logic [isa_pkg::ISA_IMEM_AW-1:0]  wrap_bottom,
    input  logic [isa_pkg::ISA_IMEM_AW-1:0]  wrap_top,
    input  logic                    exec_hold,   // an EXEC word is pending after this edge: ir_q keeps it (or loads it)
    input  logic                    exec_load,   // the pending word arrives in this clk
    input  logic [31:0]             exec_word,
    input  logic [31:0]             imem_q,
    input  logic                    imem_wr,   // host IMEM write to this engine in this clk
    input  logic                    go,        // an engine tick happens in this clk
    output logic                    ok,        // a tick may happen in this clk
    output logic [isa_pkg::ISA_IMEM_AW-1:0]  imem_addr,
    output logic [isa_pkg::ISA_IMEM_AW-1:0]  pc,
    output logic [31:0]             instr
);
  localparam int AW = isa_pkg::ISA_IMEM_AW;

  logic [AW-1:0] pc_q;
  logic [AW-1:0] seq;

  assign seq = (wrap_en && pc_q == wrap_top) ? wrap_bottom : pc_q + AW'(1);

  always_comb begin
    if (restart)      imem_addr = '0;
    else if (advance) imem_addr = pc_load ? pc_load_val : seq;
    else              imem_addr = pc_q;
  end

  always_ff @(posedge clk) begin
    if (clear) pc_q <= '0;
    else       pc_q <= imem_addr;
  end

  // fetch pipeline: instruction register, blocked-clk counter and the no-adjacent-ticks guard
  logic [31:0] ir_q;
  logic [1:0]  blk_q;
  logic        go_q;
  always_ff @(posedge clk) begin
    // the select sits before the flop: ir_q alone drives the decode tree (timing)
    ir_q <= exec_hold ? (exec_load ? exec_word : ir_q) : imem_q;
    go_q <= go;
    if (clear)         blk_q <= 2'd2;
    else if (imem_wr)  blk_q <= 2'd2;
    else if (restart)  blk_q <= 2'd1;
    else if (blk_q != 2'd0) blk_q <= blk_q - 2'd1;
    if (clear) go_q <= 1'b0;
  end
  assign ok = (blk_q == 2'd0) && !go_q;

  assign pc    = pc_q;
  // an EXEC word replaces imem[pc] while it is pending; the engine holds `advance` low unless it jumps
  assign instr = ir_q;
  wire unused_ok = &{1'b0, run};
endmodule
