RTL := rtl/isa_pkg.sv $(filter-out rtl/isa_pkg.sv,$(wildcard rtl/*.sv)) $(wildcard rtl/sim/RM*.sv)
BUILD := test/lockstep/build/pin_boot
.PHONY: check
check: $(BUILD)/Vpolyglot_top
	PYTHONPATH=sw python3 test/pin_boot/boot.py $<

$(BUILD)/Vpolyglot_top: $(RTL) test/pin_boot/pins.cpp
	mkdir -p $(BUILD)
	verilator --cc --exe --build -j 2 --top-module polyglot_top --Mdir $(BUILD) -Wno-UNOPTFLAT $(RTL) test/pin_boot/pins.cpp
