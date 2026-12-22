# Compiles a signed-off netlist into a pin replay program (see gl_shadow.py).
#   make -f test/gl/Makefile NETLIST=path/to/tt_um_x.v OUT=dir [control]
NETLIST ?= gl/netlist.v
OUT ?= gl
JOBS ?= 4
CELLS := $(PDK_ROOT)/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog
SRAM := $(wildcard test/sram_model/*.v) rtl/sim/RM_IHPSG13_1P_512x32_c2_bm_bist.sv
TOP := $(shell sed -n 's/^module \(tt_um_[a-z0-9_]*\).*/\1/p' $(NETLIST) | head -1)
VFLAGS = --cc --exe --build -j $(JOBS) -O3 --x-assign fast --x-initial unique --timescale 1ns/1ps -DFUNCTIONAL \
  --no-timing -Wno-fatal -Wno-lint -Wno-style -Wno-UNOPTFLAT -Wno-STMTDLY --top-module $(TOP) \
  -CFLAGS '-O2 -DTOP=V$(TOP) -DTOP_H=\"V$(TOP).h\"'
.PHONY: all control
all: $(OUT)/glsim

$(OUT)/cells.v: $(NETLIST) test/gl/cells.py
	python3 test/gl/cells.py $(NETLIST) $(CELLS)/sg13cmos5l_stdcell.v $(CELLS)/sg13cmos5l_udp.v $@

$(OUT)/glsim: $(OUT)/cells.v test/gl/replay.cpp $(SRAM)
	verilator $(VFLAGS) --Mdir $(OUT)/obj $(OUT)/cells.v $(NETLIST) $(SRAM) $(CURDIR)/test/gl/replay.cpp
	cp $(OUT)/obj/V$(TOP) $@

control: $(OUT)/glsim
	PYTHONPATH=sw:sw/tests python3 test/gl/control.py $(OUT)/glsim
