// Ring bound invariant of host_eng_regs: base + size <= 512 for the TX and RX rings, in every reachable state.
// Premise: no two register writes on adjacent clks (validation reads the registers one clk before the commit).
// The SPI host needs 32 SCK rises per register word, so it cannot issue them. F_NO_SPACING drops the premise.
module f_ring_bound (
    input logic        clk, we, running, clear_i,
    input logic [7:0]  off,
    input logic [31:0] wdata, eng_rdata,
    input logic [95:0] ring_ro
);
  logic        f_init = 1'b1, we_prev = 1'b0;
  logic [7:0]  c_off;
  logic [31:0] c_wdata;
  logic [39:0] ring_cfg;
  wire         clear = clear_i || f_init;
  always_ff @(posedge clk) begin
    f_init <= 1'b0; we_prev <= we; c_off <= off; c_wdata <= wdata;
  end
  host_eng_regs #(.N(2), .E(0)) dut (
    .clk, .clear, .we, .off, .wdata, .c_off, .c_wdata, .running, .eng_rdata, .ring_ro, .ring_cfg,
    .rdata(), .fwd_we(), .err(), .crc_a_ctl(), .crc_a_poly(), .crc_a_init(), .crc_a_xorout(), .crc_a_residue(),
    .crc_b_ctl(), .crc_b_poly(), .crc_b_init(), .crc_b_xorout(), .crc_b_residue(), .coder_tx_cfg(), .coder_rx_cfg(),
    .resync_cfg(), .rx_dest(), .set_tx(), .set_rx(), .crc_a_changed(), .crc_b_changed(), .coder_tx_changed(),
    .coder_rx_changed(), .st_ctx(), .st_crx(), .st_rs(), .st_crc_ctl(), .st_crc_init(), .st_crc_bank());
  wire [10:0] tx_end = {1'b0, ring_cfg[9:0]} + {1'b0, ring_cfg[19:10]};
  wire [10:0] rx_end = {1'b0, ring_cfg[29:20]} + {1'b0, ring_cfg[39:30]};
  always_comb begin
`ifndef F_NO_SPACING
    assume (!(we && we_prev));
`endif
    if (!f_init) begin
      assert (tx_end <= 11'd512);
      assert (rx_end <= 11'd512);
      cover (tx_end == 11'd512 && ring_cfg[9:0] != 10'd0 && ring_cfg[19:10] != 10'd0);
    end
  end
endmodule
