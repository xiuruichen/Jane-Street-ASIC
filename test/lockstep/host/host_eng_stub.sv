// Test-only stand-in for the engine side of the local register bus (docs/host.md "Engine block"): the
// registers engine.sv owns (DIV, PIN_IN/OUT/SET/SIDE, SHIFT, WRAP, FLAGS, PC, STATE) with the engine's own
// validity predicate (counts <= 16, thresholds 1..32), refusal while running (`cfg_err`), local readback mux on
// cfg_addr, and the host run/halt flop. FLAGS is accepted while running (W1C, no cfg_err). PC is 0 and
// STATE.stalled is 0: the golden model's engines run the all-zero IMEM here (`JMP ALWAYS 0`), so both are
// constants (the model-side test fixture never loads or EXECs a real program).
// The chip's engine.sv does not provide cfg_rdata yet (it ties it to 0); this stub IS the contract the regmap
// is verified against: see the hook request in .superpowers/sdd/.../task-R6a-report.md.
module host_eng_stub (
    input  logic        clk,
    input  logic        clear,
    input  logic        cfg_we,
    input  logic [7:0]  cfg_addr,
    input  logic [31:0] cfg_wdata,
    output logic [31:0] cfg_rdata,
    output logic        cfg_err,
    input  logic        host_run,
    input  logic        host_halt,
    input  logic [5:0]  flag_poke,
    output logic        running,
    output logic        ovf
);
  logic        running_q, in_shr_q, out_shr_q, autopush_q, autopull_q, wrap_en_q;
  logic [15:0] div_int_q;
  logic [7:0]  div_frac_q, wrap_bottom_q, wrap_top_q;
  logic [3:0]  in_base_q, jmp_pin_q, out_base_q, set_base_q, side_base_q;
  logic [4:0]  out_count_q, set_count_q, side_count_q;
  logic [5:0]  push_thr_q, pull_thr_q, flags_q;

  logic valid, owned_cfg;
  always_comb begin
    valid = 1'b1;
    owned_cfg = cfg_addr == isa_pkg::REG_E_DIV_OFF || cfg_addr == isa_pkg::REG_E_PIN_IN_OFF ||
                cfg_addr == isa_pkg::REG_E_PIN_OUT_OFF || cfg_addr == isa_pkg::REG_E_PIN_SET_OFF ||
                cfg_addr == isa_pkg::REG_E_PIN_SIDE_OFF || cfg_addr == isa_pkg::REG_E_SHIFT_OFF ||
                cfg_addr == isa_pkg::REG_E_WRAP_OFF;
    case (cfg_addr)
      isa_pkg::REG_E_PIN_OUT_OFF:  valid = cfg_wdata[12:8] <= 5'd16;
      isa_pkg::REG_E_PIN_SET_OFF:  valid = cfg_wdata[12:8] <= 5'd16;
      isa_pkg::REG_E_PIN_SIDE_OFF: valid = cfg_wdata[12:8] <= 5'd16;
      isa_pkg::REG_E_SHIFT_OFF:
        valid = cfg_wdata[13:8] != 6'd0 && cfg_wdata[13:8] <= 6'd32 && cfg_wdata[21:16] != 6'd0 &&
                cfg_wdata[21:16] <= 6'd32;
      default: valid = 1'b1;
    endcase
  end
  logic ok, flags_w1c;
  assign ok        = cfg_we && owned_cfg && !running_q && valid;
  assign cfg_err   = cfg_we && owned_cfg && (running_q || !valid);
  assign flags_w1c = cfg_we && cfg_addr == isa_pkg::REG_E_FLAGS_OFF;

  always_ff @(posedge clk) begin
    if (clear) begin
      running_q <= 1'b0; div_int_q <= 16'd1; div_frac_q <= 8'd0; in_base_q <= 4'd0; jmp_pin_q <= 4'd0;
      out_base_q <= 4'd0; out_count_q <= 5'd0; set_base_q <= 4'd0; set_count_q <= 5'd0;
      side_base_q <= 4'd0; side_count_q <= 5'd0; in_shr_q <= 1'b1; out_shr_q <= 1'b1; autopush_q <= 1'b0;
      autopull_q <= 1'b0; push_thr_q <= 6'd32; pull_thr_q <= 6'd32; wrap_bottom_q <= 8'd0;
      wrap_top_q <= 8'd255; wrap_en_q <= 1'b0; flags_q <= 6'd0;
    end else begin
      running_q <= host_halt ? 1'b0 : host_run ? 1'b1 : running_q;
      flags_q <= flag_poke | (flags_q & ~(flags_w1c ? cfg_wdata[5:0] : 6'd0));
      if (ok) begin
        case (cfg_addr)
          isa_pkg::REG_E_DIV_OFF: begin
            div_int_q <= cfg_wdata[15:0]; div_frac_q <= cfg_wdata[23:16];
          end
          isa_pkg::REG_E_PIN_IN_OFF: begin
            in_base_q <= cfg_wdata[3:0]; jmp_pin_q <= cfg_wdata[11:8];
          end
          isa_pkg::REG_E_PIN_OUT_OFF: begin
            out_base_q <= cfg_wdata[3:0]; out_count_q <= cfg_wdata[12:8];
          end
          isa_pkg::REG_E_PIN_SET_OFF: begin
            set_base_q <= cfg_wdata[3:0]; set_count_q <= cfg_wdata[12:8];
          end
          isa_pkg::REG_E_PIN_SIDE_OFF: begin
            side_base_q <= cfg_wdata[3:0]; side_count_q <= cfg_wdata[12:8];
          end
          isa_pkg::REG_E_SHIFT_OFF: begin
            in_shr_q <= cfg_wdata[0]; out_shr_q <= cfg_wdata[1]; autopush_q <= cfg_wdata[2];
            autopull_q <= cfg_wdata[3]; push_thr_q <= cfg_wdata[13:8]; pull_thr_q <= cfg_wdata[21:16];
          end
          isa_pkg::REG_E_WRAP_OFF: begin
            wrap_bottom_q <= cfg_wdata[7:0]; wrap_top_q <= cfg_wdata[15:8]; wrap_en_q <= cfg_wdata[16];
          end
          default: ;
        endcase
      end
    end
  end

  always_comb begin
    cfg_rdata = 32'd0;
    case (cfg_addr)
      isa_pkg::REG_E_DIV_OFF:      cfg_rdata = {8'd0, div_frac_q, div_int_q};
      isa_pkg::REG_E_PIN_IN_OFF:   cfg_rdata = {20'd0, jmp_pin_q, 4'd0, in_base_q};
      isa_pkg::REG_E_PIN_OUT_OFF:  cfg_rdata = {19'd0, out_count_q, 4'd0, out_base_q};
      isa_pkg::REG_E_PIN_SET_OFF:  cfg_rdata = {19'd0, set_count_q, 4'd0, set_base_q};
      isa_pkg::REG_E_PIN_SIDE_OFF: cfg_rdata = {19'd0, side_count_q, 4'd0, side_base_q};
      isa_pkg::REG_E_SHIFT_OFF:
        cfg_rdata = {10'd0, pull_thr_q, 2'd0, push_thr_q, 4'd0, autopull_q, autopush_q, out_shr_q, in_shr_q};
      isa_pkg::REG_E_WRAP_OFF:     cfg_rdata = {15'd0, wrap_en_q, wrap_top_q, wrap_bottom_q};
      isa_pkg::REG_E_FLAGS_OFF:    cfg_rdata = {26'd0, flags_q};
      isa_pkg::REG_E_STATE_OFF:    cfg_rdata = {31'd0, running_q};
      default:                     cfg_rdata = 32'd0;
    endcase
  end
  assign running = running_q;
  assign ovf     = flags_q[0] | flags_q[4];
endmodule
