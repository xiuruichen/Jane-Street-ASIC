// Engine index contract of host_dmem: a request offered to the rings (host_kind != 0) always names an existing engine,
// also when the SPI host sends an engine index >= N. Premise of dmem_eq/f_obs_dmem.sv. The rings never acknowledge an
// empty request; f_ack in dmem_eq/f_obs_dmem.sv proves that on dmem_rings.
module f_host_e (
    input logic clear_i,
    input logic clk,
    input logic hq_valid,
    input logic [1:0] hq_kind,
    input logic [1:0] hq_eng,
    input logic [15:0] hq_addr,
    input logic [31:0] hq_wdata,
    input logic commit_valid,
    input logic [1:0] commit_eng,
    input logic [2-1:0] dbg_push,
    input logic [2*32-1:0] dbg_din,
    input logic [2-1:0] dbg_pop,
    input logic [2-1:0] chain_v,
    input logic [2*32-1:0] chain_h,
    input logic [2-1:0] tx_ring_en,
    input logic [2-1:0] rx_ring_en,
    input logic [2-1:0] host_room,
    input logic [2-1:0] rx_empty,
    input logic [2*32-1:0] rx_dout,
    input logic [2*32-1:0] rx_second,
    input logic [2-1:0] rx_two,
    input logic host_ack,
    input logic hp_next,
    input logic res_valid,
    input logic res_ok,
    input logic [31:0] res_word,
    input logic rd_req
);
  logic f_init = 1'b1;
  wire  clear = clear_i || f_init;
  always_ff @(posedge clk) f_init <= 1'b0;
  logic [2-1:0] fifo_push;
  logic [2*32-1:0] fifo_din;
  logic [2-1:0] fifo_pop;
  logic [2-1:0] commit_rx;
  logic [2-1:0] ovf_set;
  logic [2-1:0] fifo_unf_set;
  logic hostq_ovf_set;
  logic [2:0] host_kind;
  logic [1:0] host_e;
  logic [15:0] host_a;
  logic [31:0] host_w;
  logic host_rq_room;
  logic [31:0] rd_data;
  logic rd_valid;
  logic rd_ok;
  host_dmem #(.N(2)) dut (.*);
  always_comb begin
    assume (!(host_ack && host_kind == 3'd0));
    if (!f_init) f_e: assert (host_kind == 3'd0 || host_e < 2'd2);
    f_bad: cover (!f_init && hq_valid && hq_eng == 2'd2);
    f_req: cover (!f_init && host_kind == 3'd3 && host_e == 2'd1);
  end
endmodule
