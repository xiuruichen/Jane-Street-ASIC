// Abstract engine for f_chip_ni.sv: the ports of rtl/engine.sv, with no logic behind them. chip_ni.sby gives every output a
// free value on every clk (setundef -undriven -anyseq), so this engine can do all that a real engine can do and more: what is
// proven about the logic around it holds for every program.
// Written by formal/gen_engine_abs.py.
module engine #(
    parameter int FIFO_DEPTH = 2
) (
    input  logic                    clk,
    input  logic                    clear,
    // pins (already synchronized by the chip)
    input  logic [15:0]             pins_in,
    output logic [15:0]             pins_out,
    output logic [15:0]             pins_oe,
    // the same outputs as the chip merge sees them (side-set mask delayed one clk, see `smask_sh_q`)
    output logic [15:0]             chip_out,
    output logic [15:0]             chip_oe,
    // shared IRQ flags
    input  logic [7:0]              irq_in,
    output logic [7:0]              irq_set,
    output logic [7:0]              irq_clr,
    // IMEM read port
    output logic [isa_pkg::ISA_IMEM_AW-1:0]  imem_addr,
    input  logic [31:0]             imem_q,
    input  logic                    imem_wr,        // host IMEM write to this engine (refetch, see fetch.sv)
    // local register bus
    input  logic                    cfg_we,
    input  logic [7:0]              cfg_addr,
    input  logic [31:0]             cfg_wdata,
    output logic [31:0]             cfg_rdata,
    output logic                    cfg_err,
    // CRC bank / line coder configuration (single owner: host_eng_regs; ctl = {refout, refin, 0, 0, width[5:0]}),
    // host change pulses and accepted store-write strobes (the shared write data is on cfg_wdata)
    input  logic [7:0]              crc_a_ctl,
    input  logic [31:0]             crc_a_poly,
    input  logic [31:0]             crc_a_init,
    input  logic [31:0]             crc_a_xorout,
    input  logic [31:0]             crc_a_residue,
    input  logic [7:0]              crc_b_ctl,
    input  logic [31:0]             crc_b_poly,
    input  logic [31:0]             crc_b_init,
    input  logic [31:0]             crc_b_xorout,
    input  logic [31:0]             crc_b_residue,
    input  logic [10:0]             coder_tx_cfg,
    input  logic [10:0]             coder_rx_cfg,
    input  logic [4:0]              resync_cfg,
    input  logic                    crc_a_changed,
    input  logic                    crc_b_changed,
    input  logic                    line_changed,    // coder_tx/rx or RESYNC config changed: the LINE port is rebuilt
    input  logic                    st_ctx,
    input  logic                    st_crx,
    input  logic                    st_rs,
    input  logic                    st_crc_ctl,
    input  logic                    st_crc_init,
    input  logic                    st_crc_bank,
    // host control (applied at the end of the clk)
    input  logic                    host_run,
    input  logic                    host_halt,
    input  logic                    host_step,
    input  logic                    host_restart,
    input  logic                    host_exec_valid,
    input  logic [31:0]             host_exec_word,
    input  logic                    host_tx_push,     // TX FIFO port B: the host push (served second)
    input  logic [31:0]             host_tx_din,
    input  logic                    chain_tx_push,    // TX FIFO port A: a chain move or ring landing (served first)
    input  logic [31:0]             chain_tx_din,
    input  logic                    host_rx_pop,
    output logic [31:0]             host_rx_dout,
    output logic                    host_rx_empty,
    output logic [31:0]             host_rx_second,
    output logic                    host_rx_two,
    output logic                    chain_valid,
    output logic [31:0]             chain_head,
    output logic                    host_tx_full,
    output logic                    host_tx_room,   // a host TX push this clk is accepted (room after the engine pop and a port-A word)
    output logic                    tx_room1,       // port A accepted: len after the engine's pop < depth (dmem_rings tx_room1)
    output logic                    tx_room2,       // len after the pop + 1 < depth (dmem_rings tx_room2)
    output logic                    running,
    output logic                    exec_pending,
    output logic                    ovf_flag,
    // DMEM TDM port
    output logic                    dm_req,
    output logic                    dm_we,
    output logic [8:0]              dm_addr,
    output logic [31:0]             dm_wdata,
    input  logic                    dm_gnt,
    input  logic [31:0]             dm_rdata,
    input  logic                    dm_rvalid
);
endmodule
