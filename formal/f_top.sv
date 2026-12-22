// Formal top: the engine with every input free. The first clk is a clear (reset); after that anything goes.
module f_top (
    input logic                             clk,
    input logic                             clear,
    input logic [15:0]                      pins_in,
    input logic [7:0]                       irq_in,
    input logic [31:0]                      imem_q,
    input logic                             imem_wr,
    input logic                             cfg_we,
    input logic [7:0]                       cfg_addr,
    input logic [31:0]                      cfg_wdata,
    input logic                             host_run,
    input logic                             host_halt,
    input logic                             host_step,
    input logic                             host_restart,
    input logic                             host_exec_valid,
    input logic [31:0]                      host_exec_word,
    input logic                             host_tx_push,
    input logic [31:0]                      host_tx_din,
    input logic [7:0] crc_a_ctl,
    input logic [31:0] crc_a_poly,
    input logic [31:0] crc_a_init,
    input logic [31:0] crc_a_xorout,
    input logic [31:0] crc_a_residue,
    input logic [7:0] crc_b_ctl,
    input logic [31:0] crc_b_poly,
    input logic [31:0] crc_b_init,
    input logic [31:0] crc_b_xorout,
    input logic [31:0] crc_b_residue,
    input logic [10:0] coder_tx_cfg,
    input logic [10:0] coder_rx_cfg,
    input logic [4:0] resync_cfg,
    input logic crc_a_changed,
    input logic crc_b_changed,
    input logic line_changed,
    input logic st_ctx,
    input logic st_crx,
    input logic st_rs,
    input logic st_crc_ctl,
    input logic st_crc_init,
    input logic st_crc_bank,
    input logic                             chain_tx_push,
    input logic [31:0]                      chain_tx_din,
    input logic                             host_rx_pop,
    input logic                             dm_gnt,
    input logic [31:0]                      dm_rdata,
    input logic                             dm_rvalid
);
  logic first_q = 1'b1;
  always_ff @(posedge clk) first_q <= 1'b0;
  always_comb if (first_q) assume (clear);

  logic [15:0] pins_out, pins_oe, chip_out, chip_oe;
  logic [7:0]  irq_set, irq_clr;
  logic [isa_pkg::ISA_IMEM_AW-1:0] imem_addr;
  logic [31:0] cfg_rdata, host_rx_dout, dm_wdata;
  logic        cfg_err, host_rx_empty, host_tx_full, running, exec_pending, ovf_flag, dm_req, dm_we;
  logic [8:0]  dm_addr;
  logic        host_tx_room, tx_room1, tx_room2;
  logic [31:0] host_rx_second;
  logic        host_rx_two;
  logic        chain_valid;
  logic [31:0] chain_head;

  engine dut (.*);
  // host config inputs obey what host_eng_regs guarantees: CRC widths 1..32, coder bits 3:2 are zero, and a LINE rebuild
  // (a host config write, which needs a halted engine and a whole SPI frame) never meets pending CRC bits
  // (they drain in at most 32 clks, a frame is longer)
  always_comb begin
    assume (crc_a_ctl[5:0] >= 6'd1 && crc_a_ctl[5:0] <= 6'd32 && crc_b_ctl[5:0] >= 6'd1 && crc_b_ctl[5:0] <= 6'd16);   // bank B is at most 16 bits wide
    assume (coder_tx_cfg[3:2] == 2'd0 && coder_rx_cfg[3:2] == 2'd0);
    assume (!line_changed || dut.cp_cnt_q == 6'd0);
  end

endmodule
