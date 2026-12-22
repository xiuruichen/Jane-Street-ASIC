// Set-pulse contract of host_eng_regs: a ring base or size changes only on the clk after its set pulse (or after clear).
// Chain contract: RX_DEST is 15 (own ring) or another existing engine, never the engine itself.
// Both are premises of dmem_eq/f_obs_dmem.sv. Checked for engine 0 and engine 1 of N=2.
module f_ring_set_e #(parameter int E = 0) (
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
  logic        set_tx, set_rx, p_set_tx = 1'b0, p_set_rx = 1'b0, p_clear = 1'b1;
  logic [39:0] p_cfg = '0;
  logic [3:0]  rx_dest;
  host_eng_regs #(.N(2), .E(E)) dut (
    .clk, .clear, .we, .off, .wdata, .c_off, .c_wdata, .running, .eng_rdata, .ring_ro, .ring_cfg,
    .rdata(), .fwd_we(), .err(), .crc_a_ctl(), .crc_a_poly(), .crc_a_init(), .crc_a_xorout(), .crc_a_residue(),
    .crc_b_ctl(), .crc_b_poly(), .crc_b_init(), .crc_b_xorout(), .crc_b_residue(), .coder_tx_cfg(), .coder_rx_cfg(),
    .resync_cfg(), .rx_dest(rx_dest), .set_tx(set_tx), .set_rx(set_rx), .crc_a_changed(), .crc_b_changed(), .coder_tx_changed(),
    .coder_rx_changed(), .st_ctx(), .st_crx(), .st_rs(), .st_crc_ctl(), .st_crc_init(), .st_crc_bank());
  always_ff @(posedge clk) begin
    p_set_tx <= set_tx; p_set_rx <= set_rx; p_clear <= clear; p_cfg <= ring_cfg;
  end
  always_comb begin
    if (!f_init) f_dest: assert (rx_dest == 4'd15 || (rx_dest < 4'd2 && rx_dest != 4'(E)));
    f_cdest: cover (!f_init && rx_dest == 4'(1 - E));
    if (!f_init && !p_clear) begin
      f_tx: assert (p_set_tx || ring_cfg[19:0] == p_cfg[19:0]);
      f_rx: assert (p_set_rx || ring_cfg[39:20] == p_cfg[39:20]);
      f_ctx: cover (p_set_tx && ring_cfg[19:0] != p_cfg[19:0]);
      f_crx: cover (p_set_rx && ring_cfg[39:20] != p_cfg[39:20]);
    end
  end
endmodule

module f_ring_set (
    input logic        clk, we, running, clear_i,
    input logic [7:0]  off,
    input logic [31:0] wdata, eng_rdata,
    input logic [95:0] ring_ro
);
  f_ring_set_e #(.E(0)) e0 (.*);
  f_ring_set_e #(.E(1)) e1 (.*);
endmodule
