#!/bin/bash
# programs.sh OUTDIR: run three firmware tests on the golden model and save the pins of the chip, clock by clock.
#   spi.hex   SPI controller, 10 MHz, one engine
#   i2c.hex   I2C controller, 400 kHz, with a target that answers on the pins
#   both.hex  SPI controller on engine 0 and UART transmitter on engine 1 at once, fed through the shared memory;
#             the first 60,000 clocks of the test
set -eu
root=$(cd "$(dirname "$0")/../.." && pwd)
mkdir -p "$1"; out=$(cd "$1" && pwd)
cd "$root/sw"
record() {   # NAME CLOCKS TEST
  rm -rf "$out/$1.d"; mkdir "$out/$1.d"
  REC="$out/$1.d" PYTHONPATH="$root/test/gl:$PWD" "${PYTHON:-python3}" -m pytest -q -p gl_shadow -p no:cacheprovider \
    --gl-sim "$root/test/sdf/record.py" "tests/$3"
  n=$(head -1 "$out/$1.d/00.hex"); [ "$n" -gt "$2" ] && n=$2
  { echo "$n"; sed -n "2,$((n + 1))p" "$out/$1.d/00.hex"; } > "$out/$1.hex"
  rm -r "$out/$1.d"
}
record spi 999999 'test_fw_spi.py::test_spi_modes_bits_order[clk/6@2-0-8-msb]'
record i2c 999999 'test_fw_i2c.py::test_write_transaction[400000]'
record both 60000 'test_fw_concurrency.py::test_spi_controller_and_uart_tx_simultaneously'
