/*
 * Copyright (c) 2026 Tiny Tapeout B.V.
 * SPDX-License-Identifier: Apache-2.0
 */

`default_nettype none

// Tiny Tapeout wrapper around the real chip (rtl/lyrebird_chip.sv, copied to src/ by scripts/sync_tt_src.sh).
// Pinout: docs/host.md "Chip pins". The instance name "core" is part of the SRAM macro paths in src/config.json
// (core.imem0, core.imem1, core.dmem), which are the explicit macro instances inside lyrebird_chip.
module tt_um_lyrebird (
    input  wire [7:0] ui_in,    // Dedicated inputs
    output wire [7:0] uo_out,   // Dedicated outputs
    input  wire [7:0] uio_in,   // IOs: Input path
    output wire [7:0] uio_out,  // IOs: Output path
    output wire [7:0] uio_oe,   // IOs: Enable path (active high: 0=input, 1=output)
    input  wire       ena,      // always 1 when the design is powered
    input  wire       clk,      // clock
    input  wire       rst_n     // reset_n - low to reset
);

  lyrebird_chip #(.N_ENGINES(2)) core (
      .clk    (clk),
      .rst_n  (rst_n),
      .ena    (ena),
      .ui_in  (ui_in),
      .uo_out (uo_out),
      .uio_in (uio_in),
      .uio_out(uio_out),
      .uio_oe (uio_oe)
  );

endmodule
