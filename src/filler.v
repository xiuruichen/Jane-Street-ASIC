// FP3 lean engine: R0 baseline = SHARED_SHIFT_RO (one right-only funnel shifter, no X/Y shifters) + FIFO depth 2.
// Copy of hw/area/engine_skeleton.v (main ab32f3e) plus the pc_next_o output of the FP spike harness.
// Throwaway area-estimate skeleton of ONE Polyglot engine (ISA v1.1).
// Not functionally exact; contains the area-dominant state and datapath.
// Variants (via -D): ONE_BANK = 1 CRC bank instead of 2; FIFO_DEPTH=2 (default 4).
// R0 variants: NO_XY (drop the X/Y shifters, which have no ISA instruction),
// SHARED_SHIFT (one ISR/OSR shifter instance), SHARED_SHIFT_RO (same, right-only funnel
// shifter with bit-reversal muxes; implies NO_XY), CRC_LEAN (left-justified CRC bank, no width
// mask/tap mux, one aligner per engine), CRC_NORES (also drop `residue`, informational),
// DIV_LEAN (one subtract serves compare and update).
`ifdef SHARED_SHIFT
`define NO_XY
`endif
`ifdef SHARED_SHIFT_RO
`define NO_XY
`endif
`ifndef FIFO_DEPTH
`define FIFO_DEPTH 2
`endif

`ifdef CRC_LEAN
// Left-justified bank: crc/poly/init/xorout/residue live in bits [31:32-width]; tap is always bit 31.
module fill_crc_bank (
    input clk, input rst,
    input cfg_we, input [2:0] cfg_sel, input [31:0] cfg_data,
    input step, input bit_in, input load_init,
    output reg [31:0] crc, output ok, output [31:0] result,
    output [5:0] width_o, output [31:0] poly_o, output [31:0] init_o,
    output [31:0] xorout_o, output [31:0] residue_o, output [1:0] ref_o
);
    reg [5:0] width; reg [31:0] poly, init, xorout, residue; reg refin, refout;
`ifdef LATCH_CRC
    // informational: host-written parameters as level-sensitive latches (no enable mux, no reset gate on data path)
    wire we = cfg_we;
    always @* if (rst | (we & cfg_sel == 3'd0)) width = rst ? 6'd32 : cfg_data[5:0];
    always @* if (rst | (we & cfg_sel == 3'd1)) poly = rst ? 32'd0 : cfg_data;
    always @* if (rst | (we & cfg_sel == 3'd2)) init = rst ? 32'd0 : cfg_data;
    always @* if (rst | (we & cfg_sel == 3'd3)) xorout = rst ? 32'd0 : cfg_data;
    always @* if (rst | (we & cfg_sel == 3'd4)) residue = rst ? 32'd0 : cfg_data;
    always @* if (rst | (we & cfg_sel == 3'd5)) begin refin = rst ? 1'b0 : cfg_data[0]; refout = rst ? 1'b0 : cfg_data[1]; end
`else
    always @(posedge clk) begin
        if (rst) begin
            width <= 6'd32; poly <= 0; init <= 0; xorout <= 0; residue <= 0;
            refin <= 0; refout <= 0;
        end else if (cfg_we) begin
            case (cfg_sel)
                3'd0: width <= cfg_data[5:0];
                3'd1: poly <= cfg_data;
                3'd2: init <= cfg_data;
                3'd3: xorout <= cfg_data;
`ifndef CRC_NORES
                3'd4: residue <= cfg_data;
`endif
                3'd5: begin refin <= cfg_data[0]; refout <= cfg_data[1]; end
                default: ;
            endcase
        end
    end
`endif
    wire fb = crc[31] ^ (bit_in ^ refin);
    wire [31:0] nxt = {crc[30:0], 1'b0} ^ (fb ? poly : 32'd0);
    always @(posedge clk) begin
        if (rst || load_init) crc <= init;
        else if (step) crc <= nxt;
    end
    reg [31:0] rev; integer i;
    always @* for (i = 0; i < 32; i = i + 1) rev[i] = crc[31-i];
    assign result = (refout ? rev : crc) ^ xorout;
`ifdef CRC_NORES
    assign ok = (crc == 32'd0);
`else
    assign ok = (crc == residue);
`endif
    assign width_o = width; assign poly_o = poly; assign init_o = init;
    assign xorout_o = xorout; assign residue_o = residue; assign ref_o = {refout, refin};
endmodule
`else
module fill_crc_bank (
    input clk, input rst,
    input cfg_we, input [2:0] cfg_sel, input [31:0] cfg_data,
    input step, input bit_in, input load_init,
    output reg [31:0] crc, output ok, output [31:0] result,
    output [5:0] width_o, output [31:0] poly_o, output [31:0] init_o,
    output [31:0] xorout_o, output [31:0] residue_o, output [1:0] ref_o
);
    reg [5:0] width; reg [31:0] poly, init, xorout, residue; reg refin, refout;
`ifdef LATCH_CRC
    // informational: host-written parameters as level-sensitive latches (no enable mux, no reset gate on data path)
    wire we = cfg_we;
    always @* if (rst | (we & cfg_sel == 3'd0)) width = rst ? 6'd32 : cfg_data[5:0];
    always @* if (rst | (we & cfg_sel == 3'd1)) poly = rst ? 32'd0 : cfg_data;
    always @* if (rst | (we & cfg_sel == 3'd2)) init = rst ? 32'd0 : cfg_data;
    always @* if (rst | (we & cfg_sel == 3'd3)) xorout = rst ? 32'd0 : cfg_data;
    always @* if (rst | (we & cfg_sel == 3'd4)) residue = rst ? 32'd0 : cfg_data;
    always @* if (rst | (we & cfg_sel == 3'd5)) begin refin = rst ? 1'b0 : cfg_data[0]; refout = rst ? 1'b0 : cfg_data[1]; end
`else
    always @(posedge clk) begin
        if (rst) begin
            width <= 6'd32; poly <= 0; init <= 0; xorout <= 0; residue <= 0;
            refin <= 0; refout <= 0;
        end else if (cfg_we) begin
            case (cfg_sel)
                3'd0: width <= cfg_data[5:0];
                3'd1: poly <= cfg_data;
                3'd2: init <= cfg_data;
                3'd3: xorout <= cfg_data;
                3'd4: residue <= cfg_data;
                3'd5: begin refin <= cfg_data[0]; refout <= cfg_data[1]; end
                default: ;
            endcase
        end
    end
`endif
    wire [5:0] wm1 = width - 6'd1;
    wire fb = crc[wm1[4:0]] ^ (bit_in ^ refin);
    wire [31:0] mask = (width >= 6'd32) ? 32'hFFFFFFFF : ((32'd1 << width[4:0]) - 32'd1);
    wire [31:0] nxt = (((crc << 1) ^ (fb ? poly : 32'd0))) & mask;
    always @(posedge clk) begin
        if (rst || load_init) crc <= init;
        else if (step) crc <= nxt;
    end
    // reflect-out via bit reverse mux
    reg [31:0] rev; integer i;
    always @* for (i = 0; i < 32; i = i + 1) rev[i] = crc[31-i];
    assign result = (refout ? rev : crc) ^ xorout;
    assign ok = (crc == residue);
    assign width_o = width; assign poly_o = poly; assign init_o = init;
    assign xorout_o = xorout; assign residue_o = residue; assign ref_o = {refout, refin};
endmodule
`endif

module fill_fifo32 (
    input clk, input rst, input push, input [31:0] din, input pop,
    output [31:0] dout, output empty, output full, output [2:0] count
);
    localparam D = `FIFO_DEPTH;
    reg [31:0] mem [0:D-1];
    reg [1:0] wp, rp; reg [2:0] cnt;
    assign empty = (cnt == 0); assign full = (cnt == D);
    assign dout = mem[rp[$clog2(D)-1:0]];
    assign count = cnt;
    wire do_push = push & ~full, do_pop = pop & ~empty;
`ifdef LATCH_FIFO
    // informational: storage words as latches, enabled by the write-pointer decode
    genvar gi;
    generate for (gi = 0; gi < D; gi = gi + 1) begin : g_mem
        always @* if (do_push & (wp == gi)) mem[gi] = din;
    end endgenerate
`endif
    always @(posedge clk) begin
        if (rst) begin wp <= 0; rp <= 0; cnt <= 0; end
        else begin
            if (do_push) begin
`ifndef LATCH_FIFO
                mem[wp[$clog2(D)-1:0]] <= din;
`endif
                wp <= (wp == D-1) ? 2'd0 : wp + 2'd1; end
            if (do_pop) rp <= (rp == D-1) ? 2'd0 : rp + 2'd1;
            cnt <= cnt + {2'b0, do_push} - {2'b0, do_pop};
        end
    end
endmodule

// bit-per-tick line encoder (TX): NRZ / NRZI / Manchester, bit stuffing, force.
module fill_line_tx (
    input clk, input rst, input tick,
    input [3:0] mode, input inv, input idle, input [3:0] stuff_len, input diff,
    input load, input [31:0] load_data, input [5:0] load_cnt,
    input force_en, input force_p, input force_n,
    output reg [31:0] buf_o, output reg [5:0] cnt, output reg lvl,
    output reg [3:0] stuff_cnt, output reg half, output p, output n, output busy
);
    wire bitv = buf_o[0];
    wire do_stuff = (stuff_len != 0) && (stuff_cnt == stuff_len);
    wire cur = do_stuff ? 1'b0 : bitv;
    wire man = mode[1];
    wire nrzi_next = cur ? lvl : ~lvl;
    wire line_nrz = cur;
    reg out_lvl;
    always @* begin
        if (man) out_lvl = half ? ~(cur ^ mode[0]) : (cur ^ mode[0]);
        else if (mode[0]) out_lvl = nrzi_next;
        else out_lvl = line_nrz;
    end
    always @(posedge clk) begin
        if (rst) begin buf_o <= 0; cnt <= 0; lvl <= 1'b1; stuff_cnt <= 0; half <= 0; end
        else if (load) begin buf_o <= load_data; cnt <= load_cnt; end
        else if (tick && cnt != 0) begin
            if (man && !half) half <= 1'b1;
            else begin
                half <= 1'b0; lvl <= out_lvl;
                if (do_stuff) stuff_cnt <= 0;
                else begin
                    buf_o <= {1'b0, buf_o[31:1]}; cnt <= cnt - 6'd1;
                    stuff_cnt <= bitv ? stuff_cnt + 4'd1 : 4'd0;
                end
            end
        end
    end
    wire pv = (force_en ? force_p : out_lvl) ^ inv;
    assign p = (cnt != 0 || force_en) ? pv : idle;
    assign n = force_en ? force_n : (diff ? ~p : 1'b0);
    assign busy = (cnt != 0) | half | force_en;
endmodule

module fill_line_rx (
    input clk, input rst, input tick,
    input [3:0] mode, input inv, input idle, input [3:0] stuff_len, input diff,
    input p_in, input n_in,
    output reg [31:0] buf_o, output reg [5:0] cnt, output reg prev,
    output reg [3:0] stuff_cnt, output reg stuff_err, output reg both_low
);
    wire pi = p_in ^ inv;
    wire man = mode[1];
    reg dec;
    always @* begin
        if (man) dec = pi ^ mode[0];
        else if (mode[0]) dec = ~(pi ^ prev);
        else dec = pi;
    end
    wire skip = (stuff_len != 0) && (stuff_cnt == stuff_len);
    always @(posedge clk) begin
        if (rst) begin buf_o <= 0; cnt <= 0; prev <= idle; stuff_cnt <= 0; stuff_err <= 0; both_low <= 0; end
        else if (tick) begin
            prev <= pi;
            both_low <= diff & ~p_in & ~n_in;
            if (skip) begin stuff_cnt <= 0; if (dec) stuff_err <= 1'b1; end
            else begin
                buf_o <= {dec, buf_o[31:1]}; if (cnt != 6'd32) cnt <= cnt + 6'd1;
                stuff_cnt <= dec ? stuff_cnt + 4'd1 : 4'd0;
            end
        end
    end
endmodule
