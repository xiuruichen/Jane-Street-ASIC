#include "Vpolyglot_top.h"
#include <cstdio>

int main() {
    Vpolyglot_top dut;
    dut.ena = 1;
    dut.uio_in = 0;
    auto tick = [&](int ui) {
        dut.ui_in = ui;
        dut.clk = 0;
        dut.eval();
        dut.clk = 1;
        dut.eval();
    };
    dut.rst_n = 0;
    for (int i = 0; i < 8; ++i) tick(64);
    dut.rst_n = 1;
    for (int i = 0; i < 8; ++i) tick(64);
    for (int ui; (ui = getchar()) != EOF;) {
        tick(ui);
        putchar(dut.uo_out);
        putchar(dut.uio_out);
        putchar(dut.uio_oe);
    }
    dut.final();
}
