// Observational miter: dmem_rings (gold) vs one mutant, both N=2. Outputs that carry a payload are compared only when
// their qualifier is high, because every consumer ignores them otherwise: the RAM address and data need ram_en
// (macro A_MEN), res_ok and res_word need res_valid (rtl/host_dmem.sv), rdp_e only feeds tx_land. The mutant may do
// an extra read, never an extra write. The f_use assertion shows that ram_q is used only the clk after a gold read, so an
// extra read cannot be seen. Contract: base + size <= 512 (ring_bound.sby) and a ring size changes only on the clk
// after its set pulse (ring_set.sby), rx_dest is 15 or the other engine (ring_set.sby), and a host request names an engine below N (host_e.sby).
module f_obs_dmem (
    input  logic clk,
    input  logic clear,
    input  logic [1:0] rx_ne,
    input  logic [63:0] rx_head,
    input  logic [1:0] tx_room1,
    input  logic [1:0] tx_room2,
    input  logic [17:0] tx_base,
    input  logic [19:0] tx_size,
    input  logic [17:0] rx_base,
    input  logic [19:0] rx_size,
    input  logic [7:0] rx_dest,
    input  logic [1:0] set_tx,
    input  logic [1:0] set_rx,
    input  logic [1:0] commit_rx,
    input  logic [1:0] flush_tx,
    input  logic [2:0] host_kind,
    input  logic [1:0] host_e,
    input  logic [15:0] host_a,
    input  logic [31:0] host_w,
    input  logic host_rq_room,
    input  logic [31:0] ram_q
);
  logic f_init = 1'b1;
  always_ff @(posedge clk) f_init <= 1'b0;
  wire clear_w = f_init | clear;
  wire [1:0] g_rx_pop, m_rx_pop;
  wire [1:0] g_tx_land, m_tx_land;
  wire [1:0] g_tx_chain, m_tx_chain;
  wire [31:0] g_chain_w, m_chain_w;
  wire g_host_ack, m_host_ack;
  wire [1:0] g_host_ovf_set, m_host_ovf_set;
  wire [1:0] g_host_unf_set, m_host_unf_set;
  wire g_res_valid, m_res_valid;
  wire g_res_ok, m_res_ok;
  wire [31:0] g_res_word, m_res_word;
  wire g_ram_en, m_ram_en;
  wire g_ram_we, m_ram_we;
  wire [8:0] g_ram_addr, m_ram_addr;
  wire [31:0] g_ram_wdata, m_ram_wdata;
  wire [1:0] g_slot_q, m_slot_q;
  wire [1:0] g_prio_q, m_prio_q;
  wire g_rdp_valid, m_rdp_valid;
  wire [1:0] g_rdp_e, m_rdp_e;
  wire g_hp_valid, m_hp_valid;
  wire [17:0] g_tx_head_o, m_tx_head_o;
  wire [17:0] g_tx_tail_o, m_tx_tail_o;
  wire [17:0] g_rx_head_o, m_rx_head_o;
  wire [17:0] g_rx_tail_o, m_rx_tail_o;
  wire [19:0] g_tx_cnt_o, m_tx_cnt_o;
  wire [19:0] g_rx_cnt_o, m_rx_cnt_o;
  dmem_rings #(.N(2)) gold (
      .clk(clk),
      .clear(clear_w),
      .rx_ne(rx_ne),
      .rx_head(rx_head),
      .tx_room1(tx_room1),
      .tx_room2(tx_room2),
      .tx_base(tx_base),
      .tx_size(tx_size),
      .rx_base(rx_base),
      .rx_size(rx_size),
      .rx_dest(rx_dest),
      .set_tx(set_tx),
      .set_rx(set_rx),
      .commit_rx(commit_rx),
      .flush_tx(flush_tx),
      .host_kind(host_kind),
      .host_e(host_e),
      .host_a(host_a),
      .host_w(host_w),
      .host_rq_room(host_rq_room),
      .ram_q(ram_q),
      .rx_pop(g_rx_pop),
      .tx_land(g_tx_land),
      .tx_chain(g_tx_chain),
      .chain_w(g_chain_w),
      .host_ack(g_host_ack),
      .host_ovf_set(g_host_ovf_set),
      .host_unf_set(g_host_unf_set),
      .res_valid(g_res_valid),
      .res_ok(g_res_ok),
      .res_word(g_res_word),
      .ram_en(g_ram_en),
      .ram_we(g_ram_we),
      .ram_addr(g_ram_addr),
      .ram_wdata(g_ram_wdata),
      .slot_q(g_slot_q),
      .prio_q(g_prio_q),
      .rdp_valid(g_rdp_valid),
      .rdp_e(g_rdp_e),
      .hp_valid(g_hp_valid),
      .tx_head_o(g_tx_head_o),
      .tx_tail_o(g_tx_tail_o),
      .rx_head_o(g_rx_head_o),
      .rx_tail_o(g_rx_tail_o),
      .tx_cnt_o(g_tx_cnt_o),
      .rx_cnt_o(g_rx_cnt_o));
  dmem_rings_m #(.N(2)) mut (
      .clk(clk),
      .clear(clear_w),
      .rx_ne(rx_ne),
      .rx_head(rx_head),
      .tx_room1(tx_room1),
      .tx_room2(tx_room2),
      .tx_base(tx_base),
      .tx_size(tx_size),
      .rx_base(rx_base),
      .rx_size(rx_size),
      .rx_dest(rx_dest),
      .set_tx(set_tx),
      .set_rx(set_rx),
      .commit_rx(commit_rx),
      .flush_tx(flush_tx),
      .host_kind(host_kind),
      .host_e(host_e),
      .host_a(host_a),
      .host_w(host_w),
      .host_rq_room(host_rq_room),
      .ram_q(ram_q),
      .rx_pop(m_rx_pop),
      .tx_land(m_tx_land),
      .tx_chain(m_tx_chain),
      .chain_w(m_chain_w),
      .host_ack(m_host_ack),
      .host_ovf_set(m_host_ovf_set),
      .host_unf_set(m_host_unf_set),
      .res_valid(m_res_valid),
      .res_ok(m_res_ok),
      .res_word(m_res_word),
      .ram_en(m_ram_en),
      .ram_we(m_ram_we),
      .ram_addr(m_ram_addr),
      .ram_wdata(m_ram_wdata),
      .slot_q(m_slot_q),
      .prio_q(m_prio_q),
      .rdp_valid(m_rdp_valid),
      .rdp_e(m_rdp_e),
      .hp_valid(m_hp_valid),
      .tx_head_o(m_tx_head_o),
      .tx_tail_o(m_tx_tail_o),
      .rx_head_o(m_rx_head_o),
      .rx_tail_o(m_rx_tail_o),
      .tx_cnt_o(m_tx_cnt_o),
      .rx_cnt_o(m_rx_cnt_o));
  logic [1:0]  p_set_tx = '0, p_set_rx = '0;
  logic [19:0] p_tx_size = '0, p_rx_size = '0;
  logic        p_clear = 1'b1, p_read = 1'b0;
  always_ff @(posedge clk) begin
    p_set_tx <= set_tx; p_set_rx <= set_rx; p_tx_size <= tx_size; p_rx_size <= rx_size;
    p_clear <= clear_w; p_read <= g_ram_en & ~g_ram_we;
  end
  wire [161:0] gctl = {g_rx_pop, g_tx_land, g_tx_chain, g_chain_w, g_host_ack, g_host_ovf_set, g_host_unf_set,
                       g_res_valid, g_slot_q, g_prio_q, g_rdp_valid, g_hp_valid, g_tx_head_o, g_tx_tail_o,
                       g_rx_head_o, g_rx_tail_o, g_tx_cnt_o, g_rx_cnt_o};
  wire [161:0] mctl = {m_rx_pop, m_tx_land, m_tx_chain, m_chain_w, m_host_ack, m_host_ovf_set, m_host_unf_set,
                       m_res_valid, m_slot_q, m_prio_q, m_rdp_valid, m_hp_valid, m_tx_head_o, m_tx_tail_o,
                       m_rx_head_o, m_rx_tail_o, m_tx_cnt_o, m_rx_cnt_o};
  always_comb begin
    if (!f_init) begin
      f_ctl: assert (gctl == mctl);
      f_res: assert (!g_res_valid || ({g_res_ok, g_res_word} == {m_res_ok, m_res_word}));
      if (g_ram_en) begin
        f_ram: assert (m_ram_en && g_ram_we == m_ram_we && g_ram_addr == m_ram_addr);
        f_wd:  assert (!g_ram_we || g_ram_wdata == m_ram_wdata);
      end else begin
        f_nowr: assert (!(m_ram_en && m_ram_we));
      end
      f_ack: assert (!(g_host_ack && host_kind == 3'd0));   // premise of host_e.sby
      f_use: assert (p_read || !(|g_tx_land || (g_res_valid && g_res_ok)));
    end
    assume (host_kind == 3'd0 || host_e < 2'd2);
    for (int k = 0; k < 2; k++) begin
      assume (rx_dest[k*4+:4] == 4'd15 || rx_dest[k*4+:4] == 4'(1 - k));
      assume (11'(tx_base[k*9+:9]) + 11'(tx_size[k*10+:10]) <= 11'd512);
      assume (11'(rx_base[k*9+:9]) + 11'(rx_size[k*10+:10]) <= 11'd512);
      if (!p_clear && !p_set_tx[k]) assume (tx_size[k*10+:10] == p_tx_size[k*10+:10]);
      if (!p_clear && !p_set_rx[k]) assume (rx_size[k*10+:10] == p_rx_size[k*10+:10]);
    end
  end
endmodule
