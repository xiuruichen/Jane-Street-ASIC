# Verilator build of the host-interface lockstep process: `make -C test/lockstep/host` -> build_n2/hostproc
# (and `make N=3` -> build_n3/hostproc). -j2: the box is shared with floorplan hardens. Needs verilator >= 5.020.
ROOT    := ../../..
N       ?= 2
VERILATOR ?= verilator
RTL_SV  := $(ROOT)/rtl/isa_pkg.sv $(ROOT)/rtl/sync2.sv $(ROOT)/rtl/host_spi.sv $(ROOT)/rtl/host_eng_regs.sv \
           $(ROOT)/rtl/host_regs.sv $(ROOT)/rtl/host_if.sv
TB_SV   := host_eng_stub.sv host_dut.sv

build_n$(N)/hostproc: hostproc.cpp ports.h $(TB_SV) $(RTL_SV)
	$(VERILATOR) --cc --exe --build -j 2 --top-module host_dut --Mdir build_n$(N) -GN=$(N) \
	  --x-initial unique --x-assign unique -Wno-fatal -Wno-lint -Wno-style \
	  -CFLAGS "-O2 -I$(CURDIR)" -o hostproc $(RTL_SV) $(TB_SV) hostproc.cpp

clean:
	rm -rf build_n2 build_n3
.PHONY: clean
