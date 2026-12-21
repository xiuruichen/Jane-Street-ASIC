// Premise of the ring bound (f_ring_bound.sv): the register write strobe into host_regs is never high on
// two adjacent clks, for arbitrary SPI pin activity on the real host path (host_if = host_spi + host_regs).
// The strobe is op_valid & op_cmd == C_WREG (1), as host_if wires it to host_regs.reg_we.
// Reset: `clear` is the real host_if clear; it is held for the first clk (f_init) and free afterwards.
module f_wr_spacing (
    input logic        clk, clear_i,
    input logic        sck, cs_n, mosi,
    input logic [63:0] eng_cfg_rdata,
    input logic [1:0]  eng_cfg_err, eng_running, eng_exec_pending, eng_ovf,
    input logic [191:0] ring_ro,
    input logic [31:0] rd_data,
    input logic        rd_valid, rd_ok,
    input logic [1:0]  host_unf_set, host_ovf_set,
    input logic [7:0]  irq_flags,
    input logic        hostq_ovf_set, wr_err_ext
);
  logic f_init = 1'b1, wr_prev = 1'b0;
  wire  clear = clear_i || f_init;
  wire  wr    = dut.op_valid && dut.op_cmd == 8'd1;

  host_if #(.N(2)) dut (
      .clk, .clear, .sck, .cs_n, .mosi, .eng_cfg_rdata, .eng_cfg_err, .eng_running, .eng_exec_pending,
      .eng_ovf, .ring_ro, .rd_data, .rd_valid, .rd_ok, .host_unf_set, .host_ovf_set, .irq_flags,
      .hostq_ovf_set, .wr_err_ext);

  always_ff @(posedge clk) begin
    f_init  <= 1'b0;
    wr_prev <= wr;
  end

  always_comb begin
    if (!f_init) assert (!(wr && wr_prev));
    cover (wr && !f_init);
  end
endmodule
