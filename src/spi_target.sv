// Mirrors: sw/polyglot/spi_target.py class SpiTarget (step(sck, csn, mosi), snapshot()) and the frame rules of
// docs/host.md "SPI target (P7c)": mode 0, MSB first, big-endian fields, SCK <= clk/4, MISO launched at the
// synced rising edge one bit ahead, CS_n high resets the frame, an op commits when its last bit is seen. Inputs
// are already 2-flop synchronized by the chip (sync2); the SCK edge is detected here in the clk domain.
// This is the chip.sv-compatible shell around the real decoder `host_spi` (see there for the op bus, the
// timing contract and the SCK/clk ratio limit). It issues one decoded op per commit (`op_valid`, `op_cmd` =
// SPI command code, engine, 16-bit address, 32-bit data) and consumes the host read-data path (`rd_*`, the
// result queue of docs/isa.md "Host read path"). `op_addr` always carries the address register, so it is also
// the READ_REG address for the regmap read feeding `reg_rdata`. The strobes the shell has no port for
// (`commit_valid`, `unf_valid`) are only on `host_spi`: the chip assembly instantiates `host_if` instead.
module spi_target #(
    parameter int N = 2
) (
    input  logic        clk,
    input  logic        clear,
    input  logic        sck,
    input  logic        cs_n,
    input  logic        mosi,
    output logic        miso,
    output logic        op_valid,
    output logic [7:0]  op_cmd,
    output logic [1:0]  op_eng,
    output logic [15:0] op_addr,
    output logic [31:0] op_wdata,
    input  logic [31:0] reg_rdata,
    input  logic [31:0] status,
    input  logic [31:0] rd_data,
    input  logic        rd_valid,
    input  logic        rd_ok,
    output logic        rd_req,
    output logic        wr_err_set
);
  logic commit_valid, unf_valid;
  host_spi #(.N(N)) u_core (
      .clk(clk), .clear(clear), .sck(sck), .cs_n(cs_n), .mosi(mosi), .miso(miso), .op_valid(op_valid),
      .op_cmd(op_cmd), .op_eng(op_eng), .op_addr(op_addr), .op_wdata(op_wdata), .commit_valid(commit_valid),
      .unf_valid(unf_valid), .reg_rdata(reg_rdata), .status(status), .rd_data(rd_data), .rd_valid(rd_valid),
      .rd_ok(rd_ok), .rd_req(rd_req), .wr_err_set(wr_err_set));
  wire unused_ok = &{1'b0, commit_valid, unf_valid};
endmodule
