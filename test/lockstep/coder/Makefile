# Verilator build of the standalone CRC / line-coder process: `make -C test/lockstep/coder` -> build/coder_proc
# One build at a time, -j2 (the box is shared). Needs verilator >= 5.020.
ROOT := ../../..
VERILATOR ?= verilator
SRC := $(ROOT)/rtl/crc_reg.sv $(ROOT)/rtl/crc_core.sv $(ROOT)/rtl/crc_actmux.sv $(ROOT)/rtl/line_tx.sv $(ROOT)/rtl/line_rx.sv cfg_store.sv

build/coder_proc: drv.cpp spec.py gen_wrap.py $(SRC)
	mkdir -p build
	python3 gen_wrap.py build/coder_wrap.sv
	$(VERILATOR) --cc --exe --build -j 2 --top-module coder_wrap -DPOLYGLOT_SIM --assert --Mdir build/obj --x-initial unique \
	  --x-assign unique -Wno-fatal -Wno-lint -Wno-style -CFLAGS "-O2" -o ../coder_proc \
	  build/coder_wrap.sv $(SRC) drv.cpp

clean:
	rm -rf build
.PHONY: clean
