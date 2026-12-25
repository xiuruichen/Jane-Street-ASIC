// Chip-level isolation with the real engines (one miter, no assume-guarantee join).
//
// Two copies of the complete chip (rtl/lyrebird_chip.sv, unmodified, both engines real, the simulation models of the SRAM
// macros) get the same input pins, except that the host may send J something else: the data bits of a program load, a register
// write, an EXEC or a TX push addressed to J differ freely (MOSI, sampled on the rising edges of SCK). J's program memory
// returns anything on every clk, separately in each copy. Engine K (= `F_K`) runs the same program with the same
// configuration in both copies. Claim: K's state, its queues and rings, and the pins that J does not drive are equal on every
// clk after reset. Every output of K is derived from K's state and inputs, not assumed. Proven unbounded by 1-induction with
// strengthening invariants.
//
// Premises (each one is a rule for the user, see docs/verification/formal.md):
//   P0  K does not execute an instruction that reads the shared IRQ flags (IRQ, WAIT IRQ, JMP IRQ_SET), from its program or
//       from a host EXEC
//   P1  no RX chaining between the engines (RX_DEST = 15), and J's DMEM rings do not overlap K's
//   P2  J does not drive the pins that K drives, nor P13-P15
//   P3  the host does not send RX_POP frames for J, and when it pushes data to J, J's output ring is on in both copies or in
//       neither
//   M   when reset takes hold, K's program memory and its output register hold the same power-up garbage in both copies
//   The host frames have the same timing, commands and addresses in both copies, and the other input pins are equal.
// Also assumed, and proven on its own in ring_bound.sby: base + size of a ring is at most 512.
`ifdef F_K1
`define F_K 1
`else
`define F_K 0
`endif
`include "f_state_eq.svh"
`ifdef F_K1
`define IA a.imem1
`define IB b.imem1
`else
`define IA a.imem0
`define IB b.imem0
`endif
module f_join (
    input logic        clk,
    input logic        rst_n,
    input logic [7:0]  ui_in,
    input logic [7:0]  any_y,      // free: the program address and the data address that the claims are made for
    input logic [8:0]  any_x,
    input logic        mosi_b,     // MOSI of copy b (copy a: ui_in[5])
    input logic [7:0]  uio_in
);
  localparam int K = `F_K, J = 1 - K;
  logic [7:0]  uo_a, uo_b, uio_a, uio_b, oe_a, oe_b;
  wire [7:0]   ui_in_b = {ui_in[7:6], mosi_b, ui_in[4:0]};
  lyrebird_chip a (.clk, .rst_n, .ena(1'b1), .ui_in, .uo_out(uo_a), .uio_in, .uio_out(uio_a), .uio_oe(oe_a));
  lyrebird_chip b (.clk, .rst_n, .ena(1'b1), .ui_in(ui_in_b), .uo_out(uo_b), .uio_in, .uio_out(uio_b), .uio_oe(oe_b));

  // ---- names --------------------------------------------------------------------------------------------------------------
`define EA a.u_chip.g_eng[K].u_engine
`define EB b.u_chip.g_eng[K].u_engine
`define JA a.u_chip.g_eng[J].u_engine
`define JB b.u_chip.g_eng[J].u_engine
  // Reset: rst_n is low for the first three clks, which gives three clks of `clear` behind the two-flop synchronizer.
  // Everything before that is power-up garbage, different in the two copies. After that rst_n is free.
  // `up` = one clk of clear has passed, `up2` = two, `live` = three. Cover tasks start in any state that meets the invariants.
`ifdef F_COVER
  logic [2:0] rst_q = 3'd5;
`else
  logic [2:0] rst_q = 3'd0;
`endif
  always_ff @(posedge clk) if (rst_q != 3'd5) rst_q <= rst_q + 3'd1;
  always_comb if (rst_q < 3'd3) assume (!rst_n);
  wire up = rst_q >= 3'd3, up2 = rst_q >= 3'd4, live = rst_q == 3'd5;
  always_comb begin
    assert (rst_q <= 3'd5);
    if (rst_q >= 3'd1) assert (a.u_rst_sync.s1 == b.u_rst_sync.s1);
    if (rst_q >= 3'd2) assert (a.clear == b.clear);
    if (rst_q >= 3'd1 && rst_q <= 3'd3) assert (a.u_rst_sync.s1);
    if (rst_q >= 3'd2 && rst_q <= 3'd4) assert (a.clear);
  end

  // ---- reads_irq: the program of K does not read the shared IRQ flags ----------------------------------------------------
  function automatic logic reads_irq(input logic [31:0] w);
    logic [4:0] op;
    op = w[isa_pkg::ISA_OP_LSB+:isa_pkg::ISA_OP_W];
    return (op == isa_pkg::OP_IRQ) ||
           (op == isa_pkg::OP_WAIT && w[isa_pkg::F_WAIT_SRC_LSB+:isa_pkg::F_WAIT_SRC_W] == isa_pkg::WAITSRC_IRQ) ||
           (op == isa_pkg::OP_JMP && w[isa_pkg::F_JMP_COND_LSB+:isa_pkg::F_JMP_COND_W] == isa_pkg::COND_IRQ_SET);
  endfunction
`ifndef F_NO_P0
  always_comb if (up) assume (!(`EA.execute && reads_irq(`EA.f_instr)));    // program words and EXEC words alike, at the clk they run
`endif

  // ---- host config of K: the register block lets only valid CRC widths through (invariant, not an assumption) -------------------
  function automatic logic width_ok(input logic [5:0] wa, wb);
    width_ok = wa >= 6'd1 && wa <= 6'd32 && wb >= 6'd1 && wb <= 6'd16;
  endfunction
  // a write that is about to commit was checked in the clk before (the register block ignores the two low address bits)
  function automatic logic commit_ok(input logic sw, input logic [7:0] off, input logic [5:0] w);
    commit_ok = !sw || ((off[7:2] != 6'(isa_pkg::REG_E_CRC_A_CTL_OFF >> 2) || width_ok(w, 6'd1)) && (off[7:2] != 6'(isa_pkg::REG_E_CRC_B_CTL_OFF >> 2) || width_ok(6'd1, w)));
  endfunction
  always_comb if (up) begin
    f_width_a: assert (width_ok(`EA.crc_a_ctl[5:0], `EA.crc_b_ctl[5:0]));
    f_width_b: assert (width_ok(`EB.crc_a_ctl[5:0], `EB.crc_b_ctl[5:0]));
    f_commit_a: assert (commit_ok(a.u_chip.u_host.u_regs.g_e[K].u_regs.sw_q, 8'(a.u_chip.u_host.u_regs.off_q), a.u_chip.u_host.u_regs.wdata_q[5:0]));
    f_commit_b: assert (commit_ok(b.u_chip.u_host.u_regs.g_e[K].u_regs.sw_q, 8'(b.u_chip.u_host.u_regs.off_q), b.u_chip.u_host.u_regs.wdata_q[5:0]));
  end

  // The premises hold from the first clk after reset on; the power-up garbage before that is not restricted (except M).
  // ---- chip-level premises -------------------------------------------------------------------------------------------------
  wire [7:0] ui_in_s_a = a.u_chip.ui_in_s, ui_in_s_b = b.u_chip.ui_in_s;
  wire [3:0] f_cmd = a.u_chip.u_host.u_spi.cmd_q;
  // the frame is in the data phase of a word for J: WRITE_IMEM, TX_PUSH and EXEC name the engine, WRITE_REG names J's block
  wire       j_payload = (f_cmd == 4'd1 && a.u_chip.u_host.u_spi.nbyte_q == 3'd3 && a.u_chip.u_host.u_spi.addr_q[15:8] == 8'(J + 1)) ||
                         (f_cmd == 4'd3 && a.u_chip.u_host.u_spi.nbyte_q == 3'd3 && a.u_chip.u_host.u_spi.h0_q == 8'(J)) ||
                         ((f_cmd == 4'd6 || f_cmd == 4'd9) && a.u_chip.u_host.u_spi.nbyte_q == 3'd2 && a.u_chip.u_host.u_spi.h0_q == 8'(J));
  always_comb if (up && a.u_chip.u_host.u_spi.rise && !j_payload) assume (ui_in_s_a[5] == ui_in_s_b[5]);

  wire [39:0] ck = a.u_chip.ring_cfg[K*40+:40], cj = a.u_chip.ring_cfg[J*40+:40];
  function automatic logic apart(input logic [9:0] b1, s1, b2, s2);
    apart = s1 == 0 || s2 == 0 || {1'b0, b1} + {1'b0, s1} <= {1'b0, b2} || {1'b0, b2} + {1'b0, s2} <= {1'b0, b1};
  endfunction
  function automatic logic rings_apart(input logic [39:0] k, j);     // {rx_size, rx_base, tx_size, tx_base}
    rings_apart = apart(k[9:0], k[19:10], j[9:0], j[19:10]) && apart(k[9:0], k[19:10], j[29:20], j[39:30]) &&
                  apart(k[29:20], k[39:30], j[9:0], j[19:10]) && apart(k[29:20], k[39:30], j[29:20], j[39:30]);
  endfunction
  always_comb if (up) begin
`ifndef F_NO_P1
    assume (a.u_chip.rx_dest[J*4+:4] == 4'd15 && b.u_chip.rx_dest[J*4+:4] == 4'd15);
    assume (rings_apart(ck, cj) && rings_apart(ck, b.u_chip.ring_cfg[J*40+:40]));
`endif
    assume (a.u_chip.rx_dest[K*4+:4] == 4'd15);
    // proven in ring_bound.sby
    for (int e = 0; e < 2; e++) begin
      assume ({1'b0, a.u_chip.ring_cfg[e*40+:10]} + a.u_chip.ring_cfg[e*40+10+:10] <= 11'd512);
      assume ({1'b0, a.u_chip.ring_cfg[e*40+20+:10]} + a.u_chip.ring_cfg[e*40+30+:10] <= 11'd512);
      assume ({1'b0, b.u_chip.ring_cfg[e*40+:10]} + b.u_chip.ring_cfg[e*40+10+:10] <= 11'd512);
      assume ({1'b0, b.u_chip.ring_cfg[e*40+20+:10]} + b.u_chip.ring_cfg[e*40+30+:10] <= 11'd512);
    end
`ifndef F_NO_P2
    assume ((`JA.chip_oe & (`EA.chip_oe | 16'hE000)) == '0 && (`JB.chip_oe & (`EB.chip_oe | 16'hE000)) == '0);
`endif
`ifndef F_NO_P3
    assume (!(a.u_chip.hq_valid && a.u_chip.hq_kind == 2'd2 && a.u_chip.hq_eng == 2'(J)));
    assume (!(b.u_chip.hq_valid && b.u_chip.hq_kind == 2'd2 && b.u_chip.hq_eng == 2'(J)));
    if (a.u_chip.hq_valid && a.u_chip.hq_kind == 2'd3 && a.u_chip.hq_eng == 2'(J)) assume ((cj[19:10] == 0) == (b.u_chip.ring_cfg[J*40+10+:10] == 0));
`endif
  end
  // ---- memories: the simulation models of the SRAM macros, as arrays --------------------------------------------------------------
  // The claim about a memory holds for every address: "K's program memory is equal in both copies" and "every data word that
  // waits in one of K's rings is equal in both copies". Each claim is asserted for one arbitrary constant address (`x`, `y`),
  // which proves it for all. The induction hypothesis therefore also holds at the address that was read in the previous clk;
  // the two `f_hyp` assumptions are that instance and nothing else: `*_bad_q` looks at the previous clk only, never at the
  // clk that is being proven.
  // read_slang ignores (* anyconst *), so the constants are registers: loaded from free inputs in the first clk, then held.
  logic [7:0] y;
  logic [8:0] x;
  always_ff @(posedge clk) if (rst_q == 3'd0) begin
    y <= any_y;
    x <= any_x;
  end
  logic i_bad_q = 1'b0, d_bad_q = 1'b0;
  // Premise M: K's program memory and its output register hold the same garbage when reset takes hold.
  // Needed on that one clk only: before it, the garbage address and write enable may still change either copy.
`ifdef VERILATOR                    // the replay sets up M between the two clock edges of that clk (join_sim/main.cpp)
`define F_AT always @(negedge clk)
`else
`define F_AT always_comb
`endif
`ifndef F_NO_M
  `F_AT if (rst_q == 3'd2) assume (`IA.mem[y] == `IB.mem[y] && `IA.dr_r == `IB.dr_r);
`endif
  `F_AT if (rst_q >= 3'd2) begin
    f_imem: assert (`IA.mem[y] == `IB.mem[y]);
    f_imem_q: assert (`IA.dr_r == `IB.dr_r);
  end
  always_ff @(posedge clk) i_bad_q <= rst_q >= 3'd2 && `IA.mem[`IA.A_ADDR] != `IB.mem[`IA.A_ADDR];
  always_comb f_hyp_i: assume (!i_bad_q);

  logic kr_q = 1'b0;                // last clk copy a read a word that waits in one of K's rings
  function automatic logic holds(input logic [8:0] p, input logic [9:0] b, s, input logic [8:0] h, input logic [9:0] c);
    logic [9:0] o;
    o = {1'b0, p} - b;
    holds = {1'b0, p} >= b && o < s && ((o >= {1'b0, h}) ? o - {1'b0, h} : o + s - {1'b0, h}) < c;
  endfunction
  wire [39:0] kcfg = a.u_chip.ring_cfg[K*40+:40];
  wire [9:0] ktb = kcfg[9:0], kts = kcfg[19:10], krb = kcfg[29:20], krs = kcfg[39:30];
  function automatic logic k_word(input logic [8:0] p);
    k_word = holds(p, ktb, kts, a.u_chip.u_rings.txh_q[K], a.u_chip.u_rings.txc_q[K]) || holds(p, krb, krs, a.u_chip.u_rings.rxh_q[K], a.u_chip.u_rings.rxc_q[K]);
  endfunction
  wire rd_in_k_a = a.dmem_en && !a.dmem_we && k_word(a.dmem_addr);
  wire rd_in_k_b = b.dmem_en && !b.dmem_we && k_word(b.dmem_addr);
  always_ff @(posedge clk) kr_q <= up && !a.clear && rd_in_k_a;
  always_comb if (up) f_dmem: assert (!k_word(x) || a.dmem.mem[x] == b.dmem.mem[x]);
  always_ff @(posedge clk) d_bad_q <= up && k_word(a.dmem_addr) && a.dmem.mem[a.dmem_addr] != b.dmem.mem[a.dmem_addr];
  always_comb f_hyp_d: assume (!d_bad_q);
  // `f_hyp_d` is the only assumption about data read from the DMEM. It says nothing about words of J: those differ freely.
  // The engine's old read port is tied to 0 in chip.sv; ring data reaches K only as chain_tx_din, on a clk with tx_land[K].
  always_comb f_dm_port_tied: assert (`EA.dm_rdata == '0 && `EB.dm_rdata == '0 && !`EA.dm_rvalid && !`EB.dm_rvalid);
  always_comb if (kr_q) f_dmem_q: assert (a.dmem_q == b.dmem_q);

  // ---- ring pointers (lemma of f_chip_ni: now part of the induction, not assumed) --------------------------------------------
  function automatic logic ptr_ok(input logic [8:0] h, t, input logic [9:0] c, s);
    ptr_ok = (s == 0) ? (h == 0 && t == 0 && c == 0) : ({1'b0, h} < s && {1'b0, t} < s && c <= s &&
             ({2'b0, h} + {1'b0, c} == {2'b0, t} || {2'b0, h} + {1'b0, c} == {2'b0, t} + {1'b0, s}));
  endfunction
  for (genvar e = 0; e < 2; e++) begin : g_ptr
    wire [39:0] c = a.u_chip.ring_cfg[e*40+:40], cb = b.u_chip.ring_cfg[e*40+:40];
    always_comb if (up) begin
      assert (ptr_ok(a.u_chip.u_rings.txh_q[e], a.u_chip.u_rings.txt_q[e], a.u_chip.u_rings.txc_q[e], c[19:10]));
      assert (ptr_ok(b.u_chip.u_rings.txh_q[e], b.u_chip.u_rings.txt_q[e], b.u_chip.u_rings.txc_q[e], cb[19:10]));
      assert (ptr_ok(a.u_chip.u_rings.rxh_q[e], a.u_chip.u_rings.rxt_q[e], a.u_chip.u_rings.rxc_q[e], c[39:30]));
      assert (ptr_ok(b.u_chip.u_rings.rxh_q[e], b.u_chip.u_rings.rxt_q[e], b.u_chip.u_rings.rxc_q[e], cb[39:30]));
    end
  end

  // ---- K: state, FIFO words and outputs equal ------------------------------------
  // the engine's state: F_STATE_EQ and the registered flags of f_pair.sv
  always_comb begin
    if (up2) begin  // two clears seen: the pre-clear garbage in the CRC and stall flops is gone (as f_pair seen_clear_q)
      assert (`F_STATE_EQ(a.u_chip.g_eng[K].u_engine, b.u_chip.g_eng[K].u_engine));
      assert (a.u_chip.u_host.u_regs.off_q == b.u_chip.u_host.u_regs.off_q);  // registered op address: a function of shared SPI state
      assert (!a.u_chip.u_host.u_regs.g_e[K].u_regs.sw_q || a.u_chip.u_host.u_regs.wdata_q == b.u_chip.u_host.u_regs.wdata_q);  // data is read only by K's commit (sw_q)
      assert (`F_FIFO_PTR_OK(a.u_chip.g_eng[K].u_engine, u_txf) && `F_FIFO_PTR_OK(b.u_chip.g_eng[K].u_engine, u_txf) && `F_FIFO_PTR_OK(a.u_chip.g_eng[K].u_engine, u_rxf) && `F_FIFO_PTR_OK(b.u_chip.g_eng[K].u_engine, u_rxf));
      assert (`F_FIFO_WORDS_EQ(a.u_chip.g_eng[K].u_engine, b.u_chip.g_eng[K].u_engine, u_txf, 0) && `F_FIFO_WORDS_EQ(a.u_chip.g_eng[K].u_engine, b.u_chip.g_eng[K].u_engine, u_txf, 1));
      assert (`F_FIFO_WORDS_EQ(a.u_chip.g_eng[K].u_engine, b.u_chip.g_eng[K].u_engine, u_rxf, 0) && `F_FIFO_WORDS_EQ(a.u_chip.g_eng[K].u_engine, b.u_chip.g_eng[K].u_engine, u_rxf, 1));
      assert (`EA.pd_q == `EA.pd_chk && `EB.pd_q == `EB.pd_chk);
      assert (`EA.rx_pend_q == `EB.rx_pend_q && `EA.rx_bit_q == `EB.rx_bit_q && `EA.rx_bank_q == `EB.rx_bank_q);
      assert (`EA.crc_poly_w == `EB.crc_poly_w && `EA.crc_width_w == `EB.crc_width_w && `EA.crc_refout_w == `EB.crc_refout_w);
      assert (`EA.n6_dat == `EA.n6 && `EA.n6_ltx == `EA.n6 && `EA.n6_rx == `EA.n6 && `EA.n6_cp == `EA.n6);
      assert (`EB.n6_dat == `EB.n6 && `EB.n6_ltx == `EB.n6 && `EB.n6_rx == `EB.n6 && `EB.n6_cp == `EB.n6);
      assert (`EA.oln_q == `EB.oln_q && `EA.iln_q == `EB.iln_q && `EA.emq_q == `EB.emq_q);
      assert (`EA.oln_q == `EA.oln_chk && `EA.iln_q == `EA.iln_chk && `EA.emq_q == `EA.emq_chk);
      assert (`EB.oln_q == `EB.oln_chk && `EB.iln_q == `EB.iln_chk && `EB.emq_q == `EB.emq_chk);
      assert ((`EA.is_wait || `EA.adv_nw == `EA.adv) && (`EB.is_wait || `EB.adv_nw == `EB.adv));
      assert (`EA.dl_zero_q == (`EA.delay_left_q == '0) && `EB.dl_zero_q == (`EB.delay_left_q == '0));
      assert (`EA.ps_dup == {`EA.pd_chk[13], `EA.pd_chk[8], `EA.pd_chk[7]} && `EB.ps_dup == {`EB.pd_chk[13], `EB.pd_chk[8], `EB.pd_chk[7]});
      // outputs of K, derived from K's state and inputs
      assert (`EA.pins_out == `EB.pins_out && `EA.pins_oe == `EB.pins_oe && `EA.chip_out == `EB.chip_out && `EA.chip_oe == `EB.chip_oe);
      assert (`EA.imem_addr == `EB.imem_addr && `EA.irq_set == `EB.irq_set && `EA.irq_clr == `EB.irq_clr);
      assert (`EA.cfg_rdata == `EB.cfg_rdata && `EA.cfg_err == `EB.cfg_err);
      assert (`EA.host_rx_empty == `EB.host_rx_empty && `EA.host_tx_full == `EB.host_tx_full && `EA.host_tx_room == `EB.host_tx_room);
      assert (`EA.tx_room1 == `EB.tx_room1 && `EA.tx_room2 == `EB.tx_room2 && `EA.host_rx_two == `EB.host_rx_two);
      assert (`EA.chain_valid == `EB.chain_valid && `EA.running == `EB.running && `EA.exec_pending == `EB.exec_pending);
      assert (`EA.ovf_flag == `EB.ovf_flag && `EA.dm_req == `EB.dm_req && `EA.dm_we == `EB.dm_we && `EA.dm_addr == `EB.dm_addr);
      assert (`EA.dm_wdata == `EB.dm_wdata);
      assert (`EA.host_rx_empty || `EA.host_rx_dout == `EB.host_rx_dout);
      assert (!`EA.host_rx_two || `EA.host_rx_second == `EB.host_rx_second);
      assert (!`EA.chain_valid || `EA.chain_head == `EB.chain_head);
    end
  end

  // K's ring reads are the same reads in both copies: same flag, same address
`define EQ(l, p) f_eq_``l: assert (a.p == b.p);
  always_comb if (up) begin
    assert (rd_in_k_a == rd_in_k_b);
    assert (!rd_in_k_a || a.dmem_addr == b.dmem_addr);
  end

  // ---- the shared logic: same requests, same timing, and the rings ---------------------------------------------
  always_comb if (up) begin
    `EQ(ui_in_s_7_6, u_chip.ui_in_s[7:6]) `EQ(ui_in_s_4_0, u_chip.ui_in_s[4:0]) `EQ(pin_in_s, u_chip.pin_in_s) `EQ(u_sync_ui_s1_7_6, u_chip.u_sync_ui.s1[7:6]) `EQ(u_sync_ui_s1_4_0, u_chip.u_sync_ui.s1[4:0]) `EQ(u_sync_pins_s1, u_chip.u_sync_pins.s1)
    `EQ(u_spi_bitc_q, u_chip.u_host.u_spi.bitc_q) `EQ(u_spi_nbyte_q, u_chip.u_host.u_spi.nbyte_q) `EQ(u_spi_outst_q, u_chip.u_host.u_spi.outst_q) `EQ(u_spi_discard_q, u_chip.u_host.u_spi.discard_q)
    assert (a.u_chip.u_host.u_spi.nbyte_q <= 3'd4);
    for (int i = 0; i < 7; i++) if (i < 32'(a.u_chip.u_host.u_spi.bitc_q) && !j_payload) assert (a.u_chip.u_host.u_spi.sh_q[i] == b.u_chip.u_host.u_spi.sh_q[i]);
    for (int i = 0; i < 3; i++) if (i < 32'(a.u_chip.u_host.u_spi.wb_q) && !j_payload)
      assert (a.u_chip.u_host.u_spi.acc_q[i*8+:8] == b.u_chip.u_host.u_spi.acc_q[i*8+:8]);
    `EQ(u_spi_h0_q, u_chip.u_host.u_spi.h0_q) `EQ(u_spi_cmd_q, u_chip.u_host.u_spi.cmd_q) `EQ(u_spi_bad_q, u_chip.u_host.u_spi.bad_q)
    `EQ(u_spi_wdone_q, u_chip.u_host.u_spi.wdone_q) `EQ(u_spi_hdone_q, u_chip.u_host.u_spi.hdone_q) `EQ(u_spi_dstart_q, u_chip.u_host.u_spi.dstart_q) `EQ(u_spi_sck_prev_q, u_chip.u_host.u_spi.sck_prev_q)
    `EQ(u_spi_addr_q, u_chip.u_host.u_spi.addr_q) `EQ(u_spi_wb_q, u_chip.u_host.u_spi.wb_q) `EQ(u_spi_cur_q, u_chip.u_host.u_spi.cur_q) `EQ(u_spi_dbit_q, u_chip.u_host.u_spi.dbit_q)
    `EQ(u_regs_g_we_q, u_chip.u_host.u_regs.g_we_q)
    `EQ(u_hostdm_hq_rd_q, u_chip.u_hostdm.hq_rd_q) `EQ(u_hostdm_hq_wr_q, u_chip.u_hostdm.hq_wr_q) `EQ(u_hostdm_hq_cnt_q, u_chip.u_hostdm.hq_cnt_q) `EQ(u_hostdm_pk_v_q, u_chip.u_hostdm.pk_v_q)
    `EQ(u_hostdm_rq_rd_q, u_chip.u_hostdm.rq_rd_q) `EQ(u_hostdm_rq_wr_q, u_chip.u_hostdm.rq_wr_q) `EQ(u_hostdm_rq_cnt_q, u_chip.u_hostdm.rq_cnt_q)
    assert (!a.u_chip.u_hostdm.pk_v_q || (a.u_chip.u_hostdm.pk_e_q == b.u_chip.u_hostdm.pk_e_q && a.u_chip.u_hostdm.pk_e_q == 2'(K) &&
                                   a.u_chip.u_hostdm.pk_off_q == b.u_chip.u_hostdm.pk_off_q));
    assert (a.u_chip.u_hostdm.hq_cnt_q <= 3'd2 && {1'b0, a.u_chip.u_hostdm.rq_cnt_q} + 4'(a.u_chip.u_rings.hp_v_q) <= 4'd2);
    assert (a.u_chip.u_hostdm.hq_wr_q == 1'(a.u_chip.u_hostdm.hq_rd_q + a.u_chip.u_hostdm.hq_cnt_q[0]));
    assert (a.u_chip.u_hostdm.rq_wr_q == 1'(a.u_chip.u_hostdm.rq_rd_q + a.u_chip.u_hostdm.rq_cnt_q[0]));
    for (int i = 0; i < 2; i++) begin
      if (a.u_chip.u_hostdm.hq_cnt_q == 3'd2 || (a.u_chip.u_hostdm.hq_cnt_q == 3'd1 && a.u_chip.u_hostdm.hq_rd_q == 1'(i))) begin
        assert (a.u_chip.u_hostdm.hq_mem[i][46:32] == b.u_chip.u_hostdm.hq_mem[i][46:32]);
        if (a.u_chip.u_hostdm.hq_mem[i][46:44] == 3'd1 || a.u_chip.u_hostdm.hq_mem[i][46:42] == {3'd4, 2'(K)})
          assert (a.u_chip.u_hostdm.hq_mem[i][31:0] == b.u_chip.u_hostdm.hq_mem[i][31:0]);
        assert (a.u_chip.u_hostdm.hq_mem[i][46:44] >= 3'd1 && a.u_chip.u_hostdm.hq_mem[i][46:44] <= 3'd4 && !a.u_chip.u_hostdm.hq_mem[i][43]);
        assert (a.u_chip.u_hostdm.hq_mem[i][46:44] != 3'd3 || a.u_chip.u_hostdm.hq_mem[i][43:42] == 2'(K));
      end
      if (a.u_chip.u_hostdm.rq_cnt_q == 3'd2 || (a.u_chip.u_hostdm.rq_cnt_q == 3'd1 && a.u_chip.u_hostdm.rq_rd_q == 1'(i)))
        assert (a.u_chip.u_hostdm.rq_mem[i][32] == b.u_chip.u_hostdm.rq_mem[i][32]);
    end
    `EQ(u_rings_slot_r, u_chip.u_rings.slot_r) `EQ(u_rings_hp_v_q, u_chip.u_rings.hp_v_q) `EQ(u_rings_hp_ok_q, u_chip.u_rings.hp_ok_q)
    `EQ(u_rings_txh_q_K, u_chip.u_rings.txh_q[K]) `EQ(u_rings_txt_q_K, u_chip.u_rings.txt_q[K]) `EQ(u_rings_txc_q_K, u_chip.u_rings.txc_q[K])
    `EQ(u_rings_rxh_q_K, u_chip.u_rings.rxh_q[K]) `EQ(u_rings_rxt_q_K, u_chip.u_rings.rxt_q[K]) `EQ(u_rings_rxc_q_K, u_chip.u_rings.rxc_q[K]) `EQ(u_rings_prio_r_K, u_chip.u_rings.prio_r[K])
    assert (a.u_chip.u_rings.slot_r <= 2'd2);
    assert ((a.u_chip.u_rings.rdp_v_q && a.u_chip.u_rings.rdp_e_q == 2'(K)) == (b.u_chip.u_rings.rdp_v_q && b.u_chip.u_rings.rdp_e_q == 2'(K)));
    assert (!a.u_chip.u_rings.rdp_v_q || 2'(a.u_chip.u_rings.slot_r) == a.u_chip.u_rings.rdp_e_q + 2'd1);
    assert (!b.u_chip.u_rings.rdp_v_q || 2'(b.u_chip.u_rings.slot_r) == b.u_chip.u_rings.rdp_e_q + 2'd1);
    if (a.u_chip.u_rings.rdp_v_q && a.u_chip.u_rings.rdp_e_q == 2'(K)) f_landing: assert (kr_q);
    `undef EQ
  end

  // ---- the inputs of K: equal on every clk after reset (the chip passes them on; this is what the engine half needs) ----------
`define KEQ(p) f_in_``p: assert (`EA.p == `EB.p);
`define RQ(l, p) f_reg_``l: assert (a.u_chip.u_host.u_regs.g_e[K].u_regs.p == b.u_chip.u_host.u_regs.g_e[K].u_regs.p);
  always_comb if (up) begin
    `RQ(sw_q, sw_q) `RQ(fwd_q, fwd_q) `RQ(err_q, err_q) `RQ(crc_a_chg_q, crc_a_chg_q) `RQ(crc_b_chg_q, crc_b_chg_q) `RQ(line_chg_q, line_chg_q) `RQ(fifo4_q, fifo4_q) `RQ(resync_q, resync_q)
    `RQ(coder_tx_q, coder_tx_q) `RQ(coder_rx_q, coder_rx_q) `RQ(crc_ctl_q_0, crc_ctl_q[0]) `RQ(crc_ctl_q_1, crc_ctl_q[1]) `RQ(cqa_q_0, cqa_q[0]) `RQ(cqa_q_1, cqa_q[1]) `RQ(cqa_q_2, cqa_q[2]) `RQ(cqa_q_3, cqa_q[3])
    `RQ(cqb_q_0, cqb_q[0]) `RQ(cqb_q_1, cqb_q[1]) `RQ(cqb_q_2, cqb_q[2]) `RQ(cqb_q_3, cqb_q[3]) `RQ(tx_base_q, tx_base_q) `RQ(tx_size_q, tx_size_q) `RQ(rx_base_q, rx_base_q) `RQ(rx_size_q, rx_size_q) `RQ(rx_dest_q, rx_dest_q)
  end
  always_comb if (up) begin
    `KEQ(crc_a_ctl) `KEQ(crc_a_poly) `KEQ(crc_a_init) `KEQ(crc_a_xorout) `KEQ(crc_a_residue) `KEQ(crc_b_ctl) `KEQ(crc_b_poly)
    `KEQ(crc_b_init) `KEQ(crc_b_xorout) `KEQ(crc_b_residue) `KEQ(coder_tx_cfg) `KEQ(coder_rx_cfg) `KEQ(resync_cfg)
  end
  always_comb if (up) begin  // inputs of K equal from the first clear on: they are registers of equal state after it
    `KEQ(clear) `KEQ(pins_in) `KEQ(imem_wr) `KEQ(cfg_we) `KEQ(cfg_addr)
    
    `KEQ(crc_a_changed)
    `KEQ(crc_b_changed) `KEQ(line_changed) `KEQ(st_ctx) `KEQ(st_crx) `KEQ(st_rs) `KEQ(st_crc_ctl) `KEQ(st_crc_init)
    f_in_st_crc_bank: assert (!a.u_chip.u_host.u_regs.g_e[K].u_regs.sw_q || `EA.st_crc_bank == `EB.st_crc_bank);
    `KEQ(host_run) `KEQ(host_halt) `KEQ(host_step) `KEQ(host_restart) `KEQ(host_exec_valid)
    `KEQ(host_exec_word) `KEQ(host_tx_push) `KEQ(host_tx_din) `KEQ(chain_tx_push) `KEQ(host_rx_pop)
    `KEQ(dm_gnt) `KEQ(dm_rdata) `KEQ(dm_rvalid)
    f_in_cfg_wdata: assert (!(`EA.cfg_we || `EA.st_ctx || `EA.st_crx || `EA.st_rs || `EA.st_crc_ctl || `EA.st_crc_init) ||
                            `EA.cfg_wdata == `EB.cfg_wdata);
    f_in_chain_tx_din: assert (!`EA.chain_tx_push || `EA.chain_tx_din == `EB.chain_tx_din);
    f_in_imem: assert (a.imem_we[K] == b.imem_we[K] && (!a.imem_we[K] || (a.imem_waddr == b.imem_waddr && a.imem_wdata == b.imem_wdata)));
    f_pins: assert (((uio_a ^ uio_b) & ~(`JA.chip_oe[7:0] | `JB.chip_oe[7:0])) == '0 && uo_a[5:3] == uo_b[5:3]);
    f_pin_oe: assert (((oe_a ^ oe_b) & ~(`JA.chip_oe[7:0] | `JB.chip_oe[7:0])) == '0);
    `undef KEQ
  end
  // not vacuous: K gets a ring word while J uses the DMEM in one copy only; a host push reaches K's ring while J's pins differ
  logic [1:0] diff_q = 2'b00;       // the memory was used in one copy only, 1 or 2 clks ago (one round of the rota is 3 clks)
  always_ff @(posedge clk) diff_q <= {diff_q[0], a.dmem_en != b.dmem_en};
  always_comb f_cover_land: cover (live && a.u_chip.tx_land[K] && (a.dmem_en != b.dmem_en || diff_q != 2'b00));
  // J's words on the read bus differ between the copies while K runs
  always_comb f_cover_j_read: cover (live && `EA.running && a.u_chip.tx_land[J] && b.u_chip.tx_land[J] && a.dmem_q != b.dmem_q);
  always_comb f_cover_load: cover (live && a.imem_we[J] && b.imem_we[J] && a.imem_wdata != b.imem_wdata);
  always_comb f_cover_host: cover (live && a.u_chip.host_ack && a.u_chip.u_hostdm.host_kind == 3'd4 && a.u_chip.u_hostdm.host_e == 2'(K) && uio_a != uio_b);
  always_comb f_cover_both: cover (live && `EA.running && `JA.running);
  always_comb f_cover_k_tx: cover (live && `EA.running && `EA.chip_out[7:0] != 8'd0 && a.imem_we[J]);
endmodule
