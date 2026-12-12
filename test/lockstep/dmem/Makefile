# Verilator builds of the standalone dmem_rings process: `make -C test/lockstep/dmem` -> build/n2/dmem_proc, build/n3/dmem_proc
# One build at a time, -j2. Needs verilator >= 5.020.
ROOT := ../../..
VERILATOR ?= verilator
SRC := $(ROOT)/rtl/dmem_rings.sv

all: build/n2/dmem_proc build/n3/dmem_proc

build/n%/dmem_proc: drv.cpp dmem_spec.py $(SRC)
	mkdir -p build/n$*
	python3 dmem_spec.py $* build/n$*
	$(VERILATOR) --cc --exe --build -j 2 --top-module dmem_wrap --Mdir build/n$*/obj --x-initial unique \
	  --x-assign unique -Wno-fatal -Wno-lint -Wno-style -CFLAGS "-O2 -I$(CURDIR)/build/n$*" -o ../dmem_proc \
	  build/n$*/dmem_wrap.sv $(SRC) drv.cpp

clean:
	rm -rf build
.PHONY: all clean
