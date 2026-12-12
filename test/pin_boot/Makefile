RTL := rtl/isa_pkg.sv $(filter-out rtl/isa_pkg.sv,$(wildcard rtl/*.sv)) $(wildcard rtl/sim/RM*.sv)
BUILD := test/lockstep/build/pin_boot
PYTHON ?= python3
.DEFAULT_GOAL := check
CELLS := $(PDK_ROOT)/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog
.PHONY: mapped
mapped: $(BUILD)/mapped.v
	PYTHONPATH=sw $(PYTHON) test/pin_boot/boot.py --vectors $(BUILD)/vectors.hex
	iverilog -g2012 -s mapped -o $(BUILD)/mapped.vvp $(CELLS)/sg13cmos5l_udp.v $(CELLS)/sg13cmos5l_stdcell.v test/sram_model/*.v rtl/sim/RM_IHPSG13_1P_512x32_c2_bm_bist.sv $< test/pin_boot/mapped.sv
	vvp $(BUILD)/mapped.vvp +vectors=$(BUILD)/vectors.hex
	sha256sum $< $(BUILD)/vectors.hex

$(BUILD)/mapped.v: $(RTL) scripts/rtl_synth.sh $(wildcard rtl/stubs/*.sv)
	mkdir -p $(BUILD)
	scripts/rtl_synth.sh $(BUILD)/area.json $@
.PHONY: check
check: $(BUILD)/Vpolyglot_top
	PYTHONPATH=sw $(PYTHON) test/pin_boot/boot.py $<

$(BUILD)/Vpolyglot_top: $(RTL) test/pin_boot/pins.cpp
	mkdir -p $(BUILD)
	verilator --cc --exe --build -j 2 --top-module polyglot_top --Mdir $(BUILD) -Wno-UNOPTFLAT $(RTL) test/pin_boot/pins.cpp
