// Mirrors: the host side of sw/lyrebird/chip.py (Chip.status via Regmap.status_word, clear_err, ctrl masks,
// IMEM/EXEC/DMEM/TX host ops) as driven by SpiTarget: the one block the chip assembly instantiates for the
// whole SPI host interface. It wires `host_spi` (frame decoder) to `host_regs` (register map) and adds the
// chip-level pieces both need: the STATUS word, the sticky error flags (wr_err, host_ovf, host_unf, hostq_ovf)
// with their ERR_FLAGS W1C, the CTRL mask merge (SPI CTRL command or the CTRL register, cut to N bits), the IMEM
// and EXEC strobes and the host request bus for the DMEM/TX/RX path.
// Inputs are the synced pins (the chip's sync2). All strobes are combinational in the clk of the op's final bit
// and applied by the consumer at the end of that clk (docs/host.md "Host operation timing").
//
// Host request bus (to the DMEM host slot logic): `hq_valid` with `hq_kind`
//   0 DRD   read DMEM word hq_addr          (result arrives in the result queue)
//   1 DWR   write DMEM word hq_addr = hq_wdata
//   2 PEEK  read the RX head of engine hq_eng at offset hq_addr[0] without consuming it (result queue)
//   3 PUSH  TX push of hq_wdata to engine hq_eng (ring if enabled, else the TX FIFO)
// `commit_valid` (+ `commit_eng`) consumes the RX head word (ring head or RX FIFO pop) and may coincide with a
// PEEK. `rd_req` pops the head of the result queue (`rd_data`, `rd_valid`, `rd_ok` are that head).
// Set pulses from the chip: `host_ovf_set[e]` (TX push dropped), `hostq_ovf_set` (a write or push found hostq
// full); `eng_ovf[e]` is the level `line_ovf | overflow` of engine e (STATUS [15:12]). A set wins over a clear
// in the same clk.
module host_if #(
    parameter int N = 2
) (
    input  logic            clk,
    input  logic            clear,
    // synced pins
    input  logic            sck,
    input  logic            cs_n,
    input  logic            mosi,
    output logic            miso,
    // engines' local register bus
    output logic [N-1:0]    eng_cfg_we,
    output logic [7:0]      eng_cfg_addr,
    output logic [31:0]     eng_cfg_wdata,
    input  logic [N*32-1:0] eng_cfg_rdata,
    input  logic [N-1:0]    eng_cfg_err,
    input  logic [N-1:0]    eng_running,
    input  logic [N-1:0]    eng_exec_pending,
    input  logic [N-1:0]    eng_ovf,
    input  logic [N*96-1:0] ring_ro,
    // host control masks (already cut to N bits)
    output logic [N-1:0]    host_run,
    output logic [N-1:0]    host_halt,
    output logic [N-1:0]    host_step,
    output logic [N-1:0]    host_restart,
    // IMEM write port and EXEC injection
    output logic [N-1:0]    imem_we,
    output logic [7:0]      imem_waddr,
    output logic [31:0]     imem_wdata,
    output logic [N-1:0]    exec_valid,
    output logic [31:0]     exec_word,
    // DMEM / FIFO host request bus
    output logic            hq_valid,
    output logic [1:0]      hq_kind,
    output logic [1:0]      hq_eng,
    output logic [15:0]     hq_addr,
    output logic [31:0]     hq_wdata,
    output logic            commit_valid,
    output logic [1:0]      commit_eng,
    input  logic [31:0]     rd_data,
    input  logic            rd_valid,
    input  logic            rd_ok,
    output logic            rd_req,
    // CRC bank / line coder configuration per engine (single owner), change pulses (see host_eng_regs)
    output logic [N*(7+1)-1:0] crc_a_ctl,
    output logic [N*(31+1)-1:0] crc_a_poly,
    output logic [N*(31+1)-1:0] crc_a_init,
    output logic [N*(31+1)-1:0] crc_a_xorout,
    output logic [N*(31+1)-1:0] crc_a_residue,
    output logic [N*(7+1)-1:0] crc_b_ctl,
    output logic [N*(31+1)-1:0] crc_b_poly,
    output logic [N*(31+1)-1:0] crc_b_init,
    output logic [N*(31+1)-1:0] crc_b_xorout,
    output logic [N*(31+1)-1:0] crc_b_residue,
    output logic [N*(10+1)-1:0] coder_tx_cfg,
    output logic [N*(10+1)-1:0] coder_rx_cfg,
    output logic [N*(4+1)-1:0] resync_cfg,
    output logic [N*4-1:0] rx_dest,
    output logic [N*40-1:0] ring_cfg,
    output logic [N-1:0]   set_tx,
    output logic [N-1:0]   set_rx,
    input  logic [N-1:0]    host_unf_set,     // ring pop found the RX ring empty (sticky host_unf)
    output logic [N-1:0]    crc_a_changed,
    output logic [N-1:0]    crc_b_changed,
    output logic [N-1:0]    coder_tx_changed,
    output logic [N-1:0]    coder_rx_changed,
    output logic [N-1:0]    st_ctx,
    output logic [N-1:0]    st_crx,
    output logic [N-1:0]    st_rs,
    output logic [N-1:0]    st_crc_ctl,
    output logic [N-1:0]    st_crc_init,
    output logic [N-1:0]    st_crc_bank,
    // chip flags
    input  logic [7:0]      irq_flags,
    output logic [7:0]      irq_flags_clr,
    output logic [7:0]      irq_out_mask,
    output logic            irq_out,
    input  logic [N-1:0]    host_ovf_set,
    input  logic            hostq_ovf_set,
    input  logic            wr_err_ext,       // chip-level write error (sim back door: EXEC while pending)
    output logic [31:0]     status,
    output logic            wr_err,
    output logic [N-1:0]    host_ovf          // sticky host_ovf bits (ERR_FLAGS), debug view
);
  localparam logic [7:0] C_WREG = 8'd1, C_WIMEM = 8'd3, C_WDMEM = 8'd4, C_RDMEM = 8'd5, C_TXPUSH = 8'd6,
                         C_RXPOP = 8'd7, C_EXEC = 8'd9, C_CTRL = 8'd10;

  logic        op_valid, unf_valid, spi_wr_err, regs_wr_err, ctrl_we;
  logic [7:0]  op_cmd;
  logic [1:0]  op_eng;
  logic [15:0] op_addr;
  logic [31:0] op_wdata, reg_rdata, err_clr, ctrl_val;

  host_spi #(.N(N)) u_spi (
      .clk(clk), .clear(clear), .sck(sck), .cs_n(cs_n), .mosi(mosi), .miso(miso), .op_valid(op_valid),
      .op_cmd(op_cmd), .op_eng(op_eng), .op_addr(op_addr), .op_wdata(op_wdata), .commit_valid(commit_valid),
      .unf_valid(unf_valid), .reg_rdata(reg_rdata), .status(status), .rd_data(rd_data), .rd_valid(rd_valid),
      .rd_ok(rd_ok), .rd_req(rd_req), .wr_err_set(spi_wr_err));

  host_regs #(.N(N)) u_regs (
      .clk(clk), .clear(clear), .reg_we(op_valid && op_cmd == C_WREG), .reg_addr(op_addr),
      .reg_wdata(op_wdata), .reg_rdata(reg_rdata), .eng_cfg_we(eng_cfg_we), .eng_cfg_addr(eng_cfg_addr),
      .eng_cfg_wdata(eng_cfg_wdata), .eng_cfg_rdata(eng_cfg_rdata), .eng_cfg_err(eng_cfg_err),
      .eng_running(eng_running), .eng_exec_pending(eng_exec_pending), .ring_ro(ring_ro),
      .irq_flags(irq_flags), .irq_flags_clr(irq_flags_clr), .irq_out_mask(irq_out_mask), .status(status),
      .err_clr(err_clr), .ctrl_we(ctrl_we), .ctrl_val(ctrl_val), .wr_err_set(regs_wr_err),
      .crc_a_ctl(crc_a_ctl), .crc_a_poly(crc_a_poly), .crc_a_init(crc_a_init), .crc_a_xorout(crc_a_xorout),
      .crc_a_residue(crc_a_residue), .crc_b_ctl(crc_b_ctl), .crc_b_poly(crc_b_poly), .crc_b_init(crc_b_init),
      .crc_b_xorout(crc_b_xorout), .crc_b_residue(crc_b_residue), .coder_tx_cfg(coder_tx_cfg),
      .coder_rx_cfg(coder_rx_cfg), .resync_cfg(resync_cfg), .crc_a_changed(crc_a_changed),
      .rx_dest(rx_dest), .ring_cfg(ring_cfg), .set_tx(set_tx), .set_rx(set_rx),
      .crc_b_changed(crc_b_changed), .coder_tx_changed(coder_tx_changed), .coder_rx_changed(coder_rx_changed),
      .st_ctx(st_ctx), .st_crx(st_crx), .st_rs(st_rs), .st_crc_ctl(st_crc_ctl), .st_crc_init(st_crc_init),
      .st_crc_bank(st_crc_bank));

  assign commit_eng = op_eng;

  // ---- host control masks: the SPI CTRL command or the CTRL register, cut to N bits ---------------------------
  logic        c_we;
  logic [31:0] c_val;
  assign c_we  = (op_valid && op_cmd == C_CTRL) || ctrl_we;
  assign c_val = ctrl_we ? ctrl_val : op_wdata;
  assign host_run     = c_we ? c_val[24 +: N] : '0;
  assign host_halt    = c_we ? c_val[16 +: N] : '0;
  assign host_step    = c_we ? c_val[8 +: N] : '0;
  assign host_restart = c_we ? c_val[0 +: N] : '0;
  wire unused_ctrl = &{1'b0, c_val[31:24+N], c_val[23:16+N], c_val[15:8+N], c_val[7:N]};

  // ---- IMEM write (refused with wr_err while the engine runs), EXEC (refused while one is pending) -------------
  logic imem_op, exec_op, imem_bad, exec_bad;
  always_comb begin
    imem_op = op_valid && op_cmd == C_WIMEM;
    exec_op = op_valid && op_cmd == C_EXEC;
    imem_we = '0;
    exec_valid = '0;
    imem_bad = 1'b0;
    exec_bad = 1'b0;
    for (int e = 0; e < N; e++) begin
      if (imem_op && op_eng == 2'(e)) begin
        imem_we[e] = ~eng_running[e];
        imem_bad = imem_bad | eng_running[e];
      end
      if (exec_op && op_eng == 2'(e)) begin
        exec_valid[e] = ~eng_exec_pending[e];
        exec_bad = exec_bad | eng_exec_pending[e];
      end
    end
  end
  assign imem_waddr = op_addr[7:0];
  assign imem_wdata = op_wdata;
  assign exec_word  = op_wdata;

  // ---- DMEM / FIFO host request bus -------------------------------------------------------------------------
  assign hq_valid = op_valid && (op_cmd == C_RDMEM || op_cmd == C_WDMEM || op_cmd == C_RXPOP ||
                                 op_cmd == C_TXPUSH);
  always_comb begin
    case (op_cmd)
      C_RDMEM: hq_kind = 2'd0;
      C_WDMEM: hq_kind = 2'd1;
      C_RXPOP: hq_kind = 2'd2;
      default: hq_kind = 2'd3;
    endcase
  end
  assign hq_eng   = op_eng;
  assign hq_addr  = op_addr;
  assign hq_wdata = op_wdata;

  // ---- sticky error flags and STATUS --------------------------------------------------------------------------
  logic [N-1:0] ovf_q, unf_q;
  logic         wr_err_q, hostq_q;
  logic [3:0]   ovf4, unf4, run4, eov4;
  logic [N-1:0] unf_set;
  always_comb begin
    unf_set = '0;
    for (int e = 0; e < N; e++) unf_set[e] = unf_valid && op_eng == 2'(e);
  end
  always_ff @(posedge clk) begin
    if (clear) begin
      ovf_q <= '0; unf_q <= '0; wr_err_q <= 1'b0; hostq_q <= 1'b0;
    end else begin
      for (int e = 0; e < N; e++) begin
        ovf_q[e] <= host_ovf_set[e] | (ovf_q[e] & ~err_clr[isa_pkg::REG_ST_HOST_OVF_LSB + e]);
        unf_q[e] <= unf_set[e] | host_unf_set[e] | (unf_q[e] & ~err_clr[isa_pkg::REG_ST_HOST_UNF_LSB + e]);
      end
      wr_err_q <= spi_wr_err | regs_wr_err | imem_bad | exec_bad | wr_err_ext |
                  (wr_err_q & ~err_clr[isa_pkg::REG_ST_WR_ERR_LSB]);
      hostq_q  <= hostq_ovf_set | (hostq_q & ~err_clr[isa_pkg::REG_ST_HOSTQ_OVF_LSB]);
    end
  end
  assign wr_err  = wr_err_q;
  assign host_ovf = ovf_q;
  assign irq_out = |(irq_flags & irq_out_mask);
  assign run4 = 4'(eng_running);
  assign ovf4 = 4'(ovf_q);
  assign unf4 = 4'(unf_q);
  assign eov4 = 4'(eng_ovf);
  assign status = {5'd0, irq_out, hostq_q, wr_err_q, irq_flags, eov4, unf4, ovf4, run4};

  wire unused_ok = &{1'b0, err_clr[31:26], err_clr[23:12], err_clr[3:0]};
endmodule
