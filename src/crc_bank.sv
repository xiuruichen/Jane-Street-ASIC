// Mirrors: sw/polyglot/crc.py class Crc / CrcConfig and the register layout of sw/polyglot/regmap.py
// (crc_raw: ctl = width | refin<<8 | refout<<9, plus POLY, INIT, XOROUT, RESIDUE; all stored raw as 32 bits,
// used masked to width). One bank = host-loaded parameters + its own CRC register; the engine has two
// (crc_a, crc_b) selected by CFG CRC_CTL. `step` consumes one data bit (MSB-first Galois LFSR, bits fed in
// wire order, no reflection hardware); `load_init` is CRC RESET; `ok` is CRC_OK (masked poly != 0 and raw
// register == masked residue). cfg_sel: 0 CTL, 1 POLY, 2 INIT, 3 XOROUT, 4 RESIDUE.
//
// Host config write (engine halted, Engine.reconfigure): if the MASKED configuration changes (width, refin,
// refout, or the written field under the width mask), the register reloads init & mask. Rewriting an equal
// masked value keeps the register. Priority in one clk: cfg_we > load_init > step.
// width = ctl[5:0]; 0 and >32 are undefined by the model (it raises). Here >= 32 means 32; 0 gives an empty mask.
module crc_bank (
    input  logic        clk,
    input  logic        clear,
    input  logic        cfg_we,
    input  logic [2:0]  cfg_sel,
    input  logic [31:0] cfg_wdata,
    input  logic        step,
    input  logic        bit_in,
    input  logic        load_init,
    output logic [31:0] crc,
    output logic        ok,
    output logic [31:0] result,
    output logic [31:0] cfg_rdata
);
  logic [5:0]  width_q;
  logic        refin_q, refout_q;
  logic [31:0] poly_q, init_q, xorout_q, res_q, reg_q;

  wire we_ctl  = cfg_we && (cfg_sel == 3'd0);
  wire we_poly = cfg_we && (cfg_sel == 3'd1);
  wire we_init = cfg_we && (cfg_sel == 3'd2);
  wire we_xor  = cfg_we && (cfg_sel == 3'd3);
  wire we_res  = cfg_we && (cfg_sel == 3'd4);

  wire [5:0]  w_next = we_ctl ? cfg_wdata[5:0] : width_q;
  logic [31:0] m_cur, m_next;
  for (genvar i = 0; i < 32; i++) begin : g_mask  // thermometer: bit i set for i < width (>= 32: all ones)
    assign m_cur[i]  = width_q[5] | (6'(i) < width_q);
    assign m_next[i] = w_next[5] | (6'(i) < w_next);
  end

  always_comb begin
    case (cfg_sel)
      3'd0:    cfg_rdata = {22'd0, refout_q, refin_q, 2'd0, width_q};
      3'd1:    cfg_rdata = poly_q;
      3'd2:    cfg_rdata = init_q;
      3'd3:    cfg_rdata = xorout_q;
      3'd4:    cfg_rdata = res_q;
      default: cfg_rdata = '0;
    endcase
  end

  // masked-config change detect (model: Crc config dataclass compare)
  wire chg_ctl  = we_ctl && ((cfg_wdata[5:0] != width_q) || (cfg_wdata[8] != refin_q) ||
                             (cfg_wdata[9] != refout_q));
  wire chg_data = (we_poly | we_init | we_xor | we_res) && (((cfg_wdata ^ cfg_rdata) & m_cur) != 32'd0);
  wire reload_cfg = chg_ctl | chg_data;

  // CRC step: fb = msb ^ bit; reg = (reg << 1) ^ (fb ? poly : 0), masked to width
  wire [4:0]  msb_idx = width_q[5] ? 5'd31 : (width_q[4:0] - 5'd1);
  wire        fb      = reg_q[msb_idx] ^ bit_in;
  wire [31:0] step_nx = ((reg_q << 1) ^ (fb ? poly_q : 32'd0)) & m_cur;
  wire [31:0] init_nx = (we_init ? cfg_wdata : init_q) & m_next;  // also the CRC RESET value (m_next == m_cur without a ctl write)

  always_ff @(posedge clk) begin
    if (clear) begin
      width_q  <= 6'd32;
      refin_q  <= 1'b0;
      refout_q <= 1'b0;
      poly_q   <= '0;
      init_q   <= '0;
      xorout_q <= '0;
      res_q    <= '0;
      reg_q    <= '0;
    end else begin
      if (we_ctl) begin
        width_q  <= cfg_wdata[5:0];
        refin_q  <= cfg_wdata[8];
        refout_q <= cfg_wdata[9];
      end
      if (we_poly) poly_q   <= cfg_wdata;
      if (we_init) init_q   <= cfg_wdata;
      if (we_xor)  xorout_q <= cfg_wdata;
      if (we_res)  res_q    <= cfg_wdata;
      if (cfg_we) begin
        if (reload_cfg) reg_q <= init_nx;
      end else if (load_init) begin
        reg_q <= init_nx;
      end else if (step) begin
        reg_q <= step_nx;
      end
    end
  end

  // value(): refout reverses the register over the width, then xorout
  logic [31:0] rev32;
  for (genvar i = 0; i < 32; i++) begin : g_rev
    assign rev32[i] = reg_q[31-i];
  end
  wire [4:0]  rsh   = 5'd0 - width_q[4:0];  // 32 - width (width 32 -> 0)
  wire [31:0] rev_w = rev32 >> rsh;
  wire [31:0] v_pre = refout_q ? rev_w : reg_q;

  assign crc    = reg_q;
  assign result = (v_pre ^ xorout_q) & m_cur;
  assign ok     = ((poly_q & m_cur) != 32'd0) && (((reg_q ^ res_q) & m_cur) == 32'd0);
endmodule
