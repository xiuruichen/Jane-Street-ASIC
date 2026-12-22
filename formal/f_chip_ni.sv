// Chip-level isolation: what one engine does cannot reach the other through the logic they share.
//
// Two copies of the complete chip (rtl/chip.sv, unmodified: SPI host, register map, host queue, DMEM rings, pin merge, IRQ
// flags) get the same input pins, except that the host may send J something else: the data bits of a program load, a register
// write, an EXEC or a TX push that is addressed to J differ freely (MOSI, sampled on the rising edges of SCK; between those
// edges MOSI is free everywhere). The engines are abstract (engine_abs.sv, free outputs). Engine K behaves the same in both
// copies; the other engine, J, behaves differently and arbitrarily. Proven for K = 0 and K = 1, unbounded (1-induction):
//   every input of engine K is equal in both copies on every clk, except the shared IRQ flags, and the pins that J does not
//   drive are equal.
// ni.sby proves the other half on the real engine: equal inputs (IRQ flags may differ if the program does not use them) give
// equal state and outputs. Together: load another program and configuration into J, and K's pins do not change on any clk.
//
// Premises, each one a rule for the user (docs/verification/formal.md):
//   P1  no RX chaining between the engines (RX_DEST = 15), and J's DMEM rings do not overlap K's
//   P2  J does not drive the pins that K drives, nor P13-P15 (which K could read back)
//   P3  the host does not send RX_POP frames for J, and when it pushes data to J, J's output ring is on in both copies or in
//       neither (a push takes a place in the host queue only if the ring is on)
// The DMEM is one symbolic word: `x` is any address in it, and a word that waits in one of K's rings is proven equal in both
// copies. A read of another waiting word returns equal data by the same proof at that address (induction over time: the read
// returns what was stored on an earlier clk).
`ifndef F_K
`define F_K 0
`endif
module f_chip_ni (
    input logic        clk,
    input logic        clear,
    input logic [7:0]  ui_in,
    input logic        mosi_b,     // MOSI of copy b (copy a: ui_in[5])
    input logic [7:0]  uio_in,
    input logic [63:0] imem_a,
    input logic [63:0] imem_b,
    input logic [31:0] ramq_a,
    input logic [31:0] ramq_b,
    input logic [8:0]  x          // any one DMEM address, constant
);
  localparam int K = `F_K, J = 1 - K;
  logic [7:0]  uo_a, uo_b, uio_a, uio_b, oe_a, oe_b, iwa_a, iwa_b;
  logic [1:0]  iwe_a, iwe_b;
  logic [31:0] iwd_a, iwd_b, dwd_a, dwd_b;
  logic [2*isa_pkg::ISA_IMEM_AW-1:0] ia_a, ia_b;
  logic        den_a, den_b, dwe_a, dwe_b;
  logic [8:0]  da_a, da_b;

  chip a (.clk, .clear, .ui_in, .uo_out(uo_a), .uio_in, .uio_out(uio_a), .uio_oe(oe_a), .imem_we(iwe_a), .imem_waddr(iwa_a),
          .imem_wdata(iwd_a), .imem_addr(ia_a), .imem_q(imem_a), .dmem_en(den_a), .dmem_we(dwe_a), .dmem_addr(da_a),
          .dmem_wdata(dwd_a), .dmem_q(ramq_a));
  wire [7:0] ui_in_b = {ui_in[7:6], mosi_b, ui_in[4:0]};
  chip b (.clk, .clear, .ui_in(ui_in_b), .uo_out(uo_b), .uio_in, .uio_out(uio_b), .uio_oe(oe_b), .imem_we(iwe_b), .imem_waddr(iwa_b),
          .imem_wdata(iwd_b), .imem_addr(ia_b), .imem_q(imem_b), .dmem_en(den_b), .dmem_we(dwe_b), .dmem_addr(da_b),
          .dmem_wdata(dwd_b), .dmem_q(ramq_b));

  // Cover task: start in any state that meets the invariants (asserts become assumptions). Loading two rings over SPI from reset
  // takes thousands of clks, too deep to unroll; the lockstep and gate-level tests show that such states are reached.
`ifdef F_COVER
  logic init_q = 1'b0;
`else
  logic init_q = 1'b1;
`endif
  always_ff @(posedge clk) init_q <= 1'b0;
  always_comb if (init_q) assume (clear);

  // ---- engine K: equal outputs (this is what ni.sby concludes from equal inputs) -----------------------------------------
`define EA a.g_eng[K].u_engine
`define EB b.g_eng[K].u_engine
`define JA a.g_eng[J].u_engine
`define JB b.g_eng[J].u_engine
`define SAME(p) assume (`EA.p == `EB.p);
  always_comb begin
    `SAME(pins_out) `SAME(pins_oe) `SAME(chip_out) `SAME(chip_oe) `SAME(irq_set) `SAME(irq_clr) `SAME(imem_addr)
    `SAME(cfg_rdata) `SAME(cfg_err) `SAME(host_rx_empty) `SAME(host_rx_two)
    `SAME(chain_valid) `SAME(host_tx_full) `SAME(host_tx_room) `SAME(tx_room1) `SAME(tx_room2)
    `SAME(running) `SAME(exec_pending) `SAME(ovf_flag) `SAME(dm_req) `SAME(dm_we) `SAME(dm_addr) `SAME(dm_wdata)
    // FIFO data is equal only while the FIFO says that it is valid
    assume (`EA.host_rx_empty || `EA.host_rx_dout == `EB.host_rx_dout);
    assume (!`EA.host_rx_two || `EA.host_rx_second == `EB.host_rx_second);
    assume (!`EA.chain_valid || `EA.chain_head == `EB.chain_head);
    assume (imem_a[K*32+:32] == imem_b[K*32+:32]);   // same writes to K's IMEM (asserted below), same read address
  end

  // ---- premises --------------------------------------------------------------------------------------------------------
  wire [39:0] ck = a.ring_cfg[K*40+:40], cj = a.ring_cfg[J*40+:40];
  wire [9:0] ktb = ck[9:0], kts = ck[19:10], krb = ck[29:20], krs = ck[39:30];
  function automatic logic apart(input logic [9:0] b1, s1, b2, s2);
    apart = s1 == 0 || s2 == 0 || {1'b0, b1} + {1'b0, s1} <= {1'b0, b2} || {1'b0, b2} + {1'b0, s2} <= {1'b0, b1};
  endfunction
  function automatic logic rings_apart(input logic [39:0] k, j);     // {rx_size, rx_base, tx_size, tx_base}
    rings_apart = apart(k[9:0], k[19:10], j[9:0], j[19:10]) && apart(k[9:0], k[19:10], j[29:20], j[39:30]) &&
                  apart(k[29:20], k[39:30], j[9:0], j[19:10]) && apart(k[29:20], k[39:30], j[29:20], j[39:30]);
  endfunction
  // The frame is in the data phase of a word for J: WRITE_IMEM, TX_PUSH and EXEC name the engine, WRITE_REG names J's block.
  wire [3:0] f_cmd = a.u_host.u_spi.cmd_q;
  wire       j_payload = (f_cmd == 4'd1 && a.u_host.u_spi.nbyte_q == 3'd3 && a.u_host.u_spi.addr_q[15:8] == 8'(J + 1)) ||
                         (f_cmd == 4'd3 && a.u_host.u_spi.nbyte_q == 3'd3 && a.u_host.u_spi.h0_q == 8'(J)) ||
                         ((f_cmd == 4'd6 || f_cmd == 4'd9) && a.u_host.u_spi.nbyte_q == 3'd2 && a.u_host.u_spi.h0_q == 8'(J));
  always_comb if (a.u_host.u_spi.rise && !j_payload) assume (a.ui_in_s[5] == b.ui_in_s[5]);
  always_comb begin
`ifndef F_NO_P1
    assume (a.rx_dest[J*4+:4] == 4'd15 && b.rx_dest[J*4+:4] == 4'd15);
    assume (rings_apart(ck, cj) && rings_apart(ck, b.ring_cfg[J*40+:40]));
`endif
    assume (a.rx_dest[K*4+:4] == 4'd15);
    // proven in ring_bound.sby
    for (int e = 0; e < 2; e++) begin
      assume ({1'b0, a.ring_cfg[e*40+:10]} + a.ring_cfg[e*40+10+:10] <= 11'd512);
      assume ({1'b0, a.ring_cfg[e*40+20+:10]} + a.ring_cfg[e*40+30+:10] <= 11'd512);
      assume ({1'b0, b.ring_cfg[e*40+:10]} + b.ring_cfg[e*40+10+:10] <= 11'd512);
      assume ({1'b0, b.ring_cfg[e*40+20+:10]} + b.ring_cfg[e*40+30+:10] <= 11'd512);
    end
`ifndef F_NO_P2
    assume ((`JA.chip_oe & (`EA.chip_oe | 16'hE000)) == '0 && (`JB.chip_oe & (`EB.chip_oe | 16'hE000)) == '0);
`endif
`ifndef F_NO_P3
    assume (!(a.hq_valid && a.hq_kind == 2'd2 && a.hq_eng == 2'(J)));
    assume (!(b.hq_valid && b.hq_kind == 2'd2 && b.hq_eng == 2'(J)));
    if (a.hq_valid && a.hq_kind == 2'd3 && a.hq_eng == 2'(J)) assume ((cj[19:10] == 0) == (b.ring_cfg[J*40+10+:10] == 0));
`endif
  end

  // ---- DMEM: one symbolic word ---------------------------------------------------------------------------------------------
  logic [8:0]  x_q;
  always_ff @(posedge clk) x_q <= x;
  always_comb if (!init_q) assume (x == x_q);
  logic [31:0] wa_q, wb_q;
  logic        kr_q;                  // last clk read a word that waits in one of K's rings
  // address p holds a word that is waiting in the ring (base b, size s, head h, count c)
  function automatic logic holds(input logic [8:0] p, input logic [9:0] b, s, input logic [8:0] h, input logic [9:0] c);
    logic [9:0] o;
    o = {1'b0, p} - b;
    holds = {1'b0, p} >= b && o < s && ((o >= {1'b0, h}) ? o - {1'b0, h} : o + s - {1'b0, h}) < c;
  endfunction
  function automatic logic k_word(input logic [8:0] p);
    k_word = holds(p, ktb, kts, a.u_rings.txh_q[K], a.u_rings.txc_q[K]) || holds(p, krb, krs, a.u_rings.rxh_q[K], a.u_rings.rxc_q[K]);
  endfunction
  wire         x_in_k = k_word(x), rd_in_k = den_a && !dwe_a && k_word(da_a);
  always_ff @(posedge clk) begin
    if (den_a && dwe_a && da_a == x) wa_q <= dwd_a;
    if (den_b && dwe_b && da_b == x) wb_q <= dwd_b;
    kr_q <= rd_in_k;
  end
  always_comb if (kr_q) assume (ramq_a == ramq_b);

  // The ring pointer arithmetic is proven on its own (task ptr, both copies, F_PTR) and used as a lemma by the other tasks.
`ifdef F_PTR
`define LEMMA assert
`define EQ(p)
`else
`define LEMMA assume
`define EQ(p) assert (a.p == b.p);
`endif

  // ---- reset: at least 3 clks, as the datasheet asks ----------------------------------------------------------------------
`ifdef F_COVER
  logic [1:0] rst_q = 2'd3;
`else
  logic [1:0] rst_q = 2'd0;
`endif
  always_ff @(posedge clk) if (rst_q != 2'd3) rst_q <= rst_q + 2'd1;
  always_comb if (rst_q != 2'd3) assume (clear);
  wire up = rst_q != 2'd0;      // every flop with a reset is defined
  wire live = rst_q == 2'd3;

`define KEQ(p) f_in_``p: assert (`EA.p == `EB.p);
  // ring pointers stay inside the ring and tail = head + count modulo size (both engines, both copies)
  function automatic logic ptr_ok(input logic [8:0] h, t, input logic [9:0] c, s);
    ptr_ok = (s == 0) ? (h == 0 && t == 0 && c == 0) : ({1'b0, h} < s && {1'b0, t} < s && c <= s &&
             ({2'b0, h} + {1'b0, c} == {2'b0, t} || {2'b0, h} + {1'b0, c} == {2'b0, t} + {1'b0, s}));
  endfunction
  for (genvar e = 0; e < 2; e++) begin : g_ptr
    wire [39:0] c = a.ring_cfg[e*40+:40], cb = b.ring_cfg[e*40+:40];
    always_comb if (up) begin
      `LEMMA (ptr_ok(a.u_rings.txh_q[e], a.u_rings.txt_q[e], a.u_rings.txc_q[e], c[19:10]));
      `LEMMA (ptr_ok(b.u_rings.txh_q[e], b.u_rings.txt_q[e], b.u_rings.txc_q[e], cb[19:10]));
      `LEMMA (ptr_ok(a.u_rings.rxh_q[e], a.u_rings.rxt_q[e], a.u_rings.rxc_q[e], c[39:30]));
      `LEMMA (ptr_ok(b.u_rings.rxh_q[e], b.u_rings.rxt_q[e], b.u_rings.rxc_q[e], cb[39:30]));
    end
    if (e == K) begin : g_k
     always_comb if (up) begin
      // the register block: configuration and write pipeline of K
      `EQ(u_host.u_regs.g_e[e].u_regs.fifo4_q) `EQ(u_host.u_regs.g_e[e].u_regs.resync_q)
      `EQ(u_host.u_regs.g_e[e].u_regs.coder_tx_q) `EQ(u_host.u_regs.g_e[e].u_regs.coder_rx_q)
      `EQ(u_host.u_regs.g_e[e].u_regs.crc_ctl_q[0]) `EQ(u_host.u_regs.g_e[e].u_regs.crc_ctl_q[1])
      `EQ(u_host.u_regs.g_e[e].u_regs.tx_base_q) `EQ(u_host.u_regs.g_e[e].u_regs.tx_size_q)
      `EQ(u_host.u_regs.g_e[e].u_regs.rx_base_q) `EQ(u_host.u_regs.g_e[e].u_regs.rx_size_q)
      `EQ(u_host.u_regs.g_e[e].u_regs.rx_dest_q) `EQ(u_host.u_regs.g_e[e].u_regs.sw_q)
      `EQ(u_host.u_regs.g_e[e].u_regs.crc_a_chg_q)
      `EQ(u_host.u_regs.g_e[e].u_regs.crc_b_chg_q) `EQ(u_host.u_regs.g_e[e].u_regs.line_chg_q)
     end
    end
    always_comb if (up) begin
      `EQ(u_host.u_regs.g_e[e].u_regs.fwd_q)
    end
    if (e == K) for (genvar i = 0; i < 4; i++) begin : g_c
      always_comb if (up) begin
        `EQ(u_host.u_regs.g_e[e].u_regs.cqa_q[i]) `EQ(u_host.u_regs.g_e[e].u_regs.cqb_q[i])
      end
    end
  end
`ifndef F_PTR
  always_comb if (up) begin
    // input synchronizers and SPI frame state (all but the outgoing data: out_sr_q, miso_q)
    `EQ(ui_in_s[7:6]) `EQ(ui_in_s[4:0]) `EQ(pin_in_s) `EQ(u_sync_ui.s1[7:6]) `EQ(u_sync_ui.s1[4:0]) `EQ(u_sync_pins.s1)
    `EQ(u_host.u_spi.bitc_q) `EQ(u_host.u_spi.nbyte_q) `EQ(u_host.u_spi.outst_q) `EQ(u_host.u_spi.discard_q)
    // received bits of the current word are equal, unless they are data for J
    assert (a.u_host.u_spi.nbyte_q <= 3'd4);
    for (int i = 0; i < 7; i++) if (i < 32'(a.u_host.u_spi.bitc_q) && !j_payload) assert (a.u_host.u_spi.sh_q[i] == b.u_host.u_spi.sh_q[i]);
    for (int i = 0; i < 3; i++) if (i < 32'(a.u_host.u_spi.wb_q) && !j_payload)
      assert (a.u_host.u_spi.acc_q[i*8+:8] == b.u_host.u_spi.acc_q[i*8+:8]);
    `EQ(u_host.u_spi.h0_q) `EQ(u_host.u_spi.cmd_q) `EQ(u_host.u_spi.bad_q)
    `EQ(u_host.u_spi.wdone_q) `EQ(u_host.u_spi.hdone_q) `EQ(u_host.u_spi.dstart_q) `EQ(u_host.u_spi.sck_prev_q)
    `EQ(u_host.u_spi.addr_q) `EQ(u_host.u_spi.wb_q) `EQ(u_host.u_spi.cur_q) `EQ(u_host.u_spi.dbit_q)
    `EQ(u_host.u_regs.g_we_q)
    if (rst_q[1]) begin
      `EQ(u_host.u_regs.off_q)
      if (a.u_host.u_regs.g_we_q || a.u_host.u_regs.g_e[K].u_regs.sw_q || a.u_host.u_regs.g_e[K].u_regs.fwd_q)
        `EQ(u_host.u_regs.wdata_q)
    end   // no reset: defined one clk later
    // host queue: same requests in the same clks; result queue: same timing and valid bits (the data of J may differ)
    `EQ(u_hostdm.hq_rd_q) `EQ(u_hostdm.hq_wr_q) `EQ(u_hostdm.hq_cnt_q) `EQ(u_hostdm.pk_v_q)
    `EQ(u_hostdm.rq_rd_q) `EQ(u_hostdm.rq_wr_q) `EQ(u_hostdm.rq_cnt_q)
    assert (!a.u_hostdm.pk_v_q || (a.u_hostdm.pk_e_q == b.u_hostdm.pk_e_q && a.u_hostdm.pk_e_q == 2'(K) &&
                                   a.u_hostdm.pk_off_q == b.u_hostdm.pk_off_q));
    assert (a.u_hostdm.hq_cnt_q <= 3'd2 && {1'b0, a.u_hostdm.rq_cnt_q} + 4'(a.u_rings.hp_v_q) <= 4'd2);
    assert (a.u_hostdm.hq_wr_q == 1'(a.u_hostdm.hq_rd_q + a.u_hostdm.hq_cnt_q[0]));
    assert (a.u_hostdm.rq_wr_q == 1'(a.u_hostdm.rq_rd_q + a.u_hostdm.rq_cnt_q[0]));
    for (int i = 0; i < 2; i++) begin
      if (a.u_hostdm.hq_cnt_q == 3'd2 || (a.u_hostdm.hq_cnt_q == 3'd1 && a.u_hostdm.hq_rd_q == 1'(i))) begin
        assert (a.u_hostdm.hq_mem[i][46:32] == b.u_hostdm.hq_mem[i][46:32]);
        if (a.u_hostdm.hq_mem[i][46:44] == 3'd1 || a.u_hostdm.hq_mem[i][46:42] == {3'd4, 2'(K)})   // DMEM write, push to K
          assert (a.u_hostdm.hq_mem[i][31:0] == b.u_hostdm.hq_mem[i][31:0]);
        assert (a.u_hostdm.hq_mem[i][46:44] >= 3'd1 && a.u_hostdm.hq_mem[i][46:44] <= 3'd4 && !a.u_hostdm.hq_mem[i][43]);
        assert (a.u_hostdm.hq_mem[i][46:44] != 3'd3 || a.u_hostdm.hq_mem[i][43:42] == 2'(K));
      end
      if (a.u_hostdm.rq_cnt_q == 3'd2 || (a.u_hostdm.rq_cnt_q == 3'd1 && a.u_hostdm.rq_rd_q == 1'(i)))
        assert (a.u_hostdm.rq_mem[i][32] == b.u_hostdm.rq_mem[i][32]);
    end
    // rings: the slot counter, K's pointers and K's read in flight
    `EQ(u_rings.slot_r) `EQ(u_rings.hp_v_q) `EQ(u_rings.hp_ok_q)
    `EQ(u_rings.txh_q[K]) `EQ(u_rings.txt_q[K]) `EQ(u_rings.txc_q[K])
    `EQ(u_rings.rxh_q[K]) `EQ(u_rings.rxt_q[K]) `EQ(u_rings.rxc_q[K]) `EQ(u_rings.prio_r[K])
    assert (a.u_rings.slot_r <= 2'd2);
    assert ((a.u_rings.rdp_v_q && a.u_rings.rdp_e_q == 2'(K)) == (b.u_rings.rdp_v_q && b.u_rings.rdp_e_q == 2'(K)));
    // no request for engine e lands in engine e's own slot
    assert (!a.u_rings.rdp_v_q || 2'(a.u_rings.slot_r) == a.u_rings.rdp_e_q + 2'd1);
    assert (!b.u_rings.rdp_v_q || 2'(b.u_rings.slot_r) == b.u_rings.rdp_e_q + 2'd1);
    if (a.u_rings.rdp_v_q && a.u_rings.rdp_e_q == 2'(K)) f_landing: assert (kr_q);
    f_dmem: assert (!x_in_k || wa_q == wb_q);
  end

  // ---- the result: every input of engine K, and every pin that J does not drive -------------------------------------------
  always_comb if (live) begin
    `KEQ(clear) `KEQ(pins_in) `KEQ(imem_wr) `KEQ(cfg_we) `KEQ(cfg_addr) `KEQ(crc_a_ctl) `KEQ(crc_a_poly)
    `KEQ(crc_a_init) `KEQ(crc_a_xorout) `KEQ(crc_a_residue) `KEQ(crc_b_ctl) `KEQ(crc_b_poly) `KEQ(crc_b_init)
    `KEQ(crc_b_xorout) `KEQ(crc_b_residue) `KEQ(coder_tx_cfg) `KEQ(coder_rx_cfg) `KEQ(resync_cfg) `KEQ(crc_a_changed)
    `KEQ(crc_b_changed) `KEQ(line_changed) `KEQ(st_ctx) `KEQ(st_crx) `KEQ(st_rs) `KEQ(st_crc_ctl) `KEQ(st_crc_init)
    `KEQ(st_crc_bank) `KEQ(host_run) `KEQ(host_halt) `KEQ(host_step) `KEQ(host_restart) `KEQ(host_exec_valid)
    `KEQ(host_exec_word) `KEQ(host_tx_push) `KEQ(host_tx_din) `KEQ(chain_tx_push) `KEQ(host_rx_pop)
    `KEQ(dm_gnt) `KEQ(dm_rdata) `KEQ(dm_rvalid)
    f_in_cfg_wdata: assert (!(`EA.cfg_we || `EA.st_ctx || `EA.st_crx || `EA.st_rs || `EA.st_crc_ctl || `EA.st_crc_init) ||
                            `EA.cfg_wdata == `EB.cfg_wdata);
    f_in_chain_tx_din: assert (!`EA.chain_tx_push || `EA.chain_tx_din == `EB.chain_tx_din);
    f_in_imem: assert (iwe_a[K] == iwe_b[K] && (!iwe_a[K] || (iwa_a == iwa_b && iwd_a == iwd_b)));
    f_pins: assert (((uio_a ^ uio_b) & ~(`JA.chip_oe[7:0] | `JB.chip_oe[7:0])) == '0 && uo_a[5:3] == uo_b[5:3]);
    f_pin_oe: assert (((oe_a ^ oe_b) & ~(`JA.chip_oe[7:0] | `JB.chip_oe[7:0])) == '0);
  end
`endif
  // not vacuous: K gets a ring word while J uses the DMEM in one copy only; a host push reaches K's ring while J's pins differ
  always_comb f_cover_land: cover (live && a.tx_land[K] && den_a != den_b);
  always_comb f_cover_load: cover (live && iwe_a[J] && iwe_b[J] && iwd_a != iwd_b);   // two different programs
  always_comb f_cover_host: cover (live && a.host_ack && a.u_hostdm.host_kind == 3'd4 && a.u_hostdm.host_e == 2'(K) && uio_a != uio_b);
endmodule
