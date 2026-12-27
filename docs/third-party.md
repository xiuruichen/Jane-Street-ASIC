# Licences and third-party material

Everything in this repository, hardware, software and documentation, is under the [Apache License 2.0](../LICENSE), except for the public-domain material listed here.

| Material | Where | Source | Licence |
|---|---|---|---|
| Tiny Tapeout project template | `src/tt_um_lyrebird.v`, `src/sram_bb.v`, `test/`, `.github/workflows/gds.yaml`: started from it | Tiny Tapeout | Apache-2.0 |
| SRAM power stripes | `odb_stripes.py`, `librelane_plugin_sram_pdn.py` | [Ken Pettit](https://github.com/kdp1965/ihp-um-janestreet-prism) | Apache-2.0 |
| Flow scripts, changed | `src/pdn_cfg.tcl`, `rsz_postcts_collapse.tcl`, `grt_cong.tcl` | [LibreLane](https://github.com/librelane/librelane) | Apache-2.0 |
| Timing files of the standard cells, one number changed | [`src/lib/`](../src/lib) | [IHP Open PDK](https://github.com/IHP-GmbH/IHP-Open-PDK) | Apache-2.0 |
| SRAM simulation models | [`test/sram_model/`](../test/sram_model) | IHP Open PDK | Apache-2.0 |
| 31 recordings of real devices, stored as edge lists | [`sw/tests/captures/`](../sw/tests/captures) | [sigrok-dumps](verification/real-captures.md), commit `0ad13477` | public domain: its README says so for all files unless noted otherwise, and the README files beside these recordings note nothing else |

The tests also run outside programs: sigrok, tshark, scapy, multimon-ng, rtl_433, Verilator, Yosys and others. They are installed when needed, are not part of this repository and are not part of the chip. The website loads Pyodide and Mermaid from a public server.

The SRAM macros and standard cells inside the layout come from the IHP PDK, which Tiny Tapeout supplies.
