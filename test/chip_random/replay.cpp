// Pin-level driver for lyrebird_top (the RTL, or a planted-fault copy of it).
// Same preamble as test/gl/replay.cpp: 8 clks with rst_n low (ui_in = 64, CS_n high), rst_n high, 8 idle clks.
// input file : 3 bytes per clk after the preamble: ui_in, uio_in, control (bit 0 = rst_n, bit 1 = ena).
// output file: 3 bytes per clk: uo_out, uio_out, uio_oe, sampled after the rising edge of that clk.
// argv       : seed (power-up state of every flop and SRAM word), input file, output file. Verilator takes seed 0
//              as "choose one", so the seed given to it is argv[1] + 1.
// Never stops early: the Python side compares the whole waveform, so every mismatch is reported, not just the first.
#include TOP_H
#include <cstdio>
#include <cstdlib>
#include <vector>

int main(int argc, char** argv) {
    if (argc != 4) {
        fprintf(stderr, "usage: %s seed in.bin out.bin\n", argv[0]);
        return 2;
    }
    VerilatedContext ctx;
    ctx.randReset(2);
    ctx.randSeed(atoi(argv[1]) + 1);
    FILE* in = fopen(argv[2], "rb");
    FILE* out = fopen(argv[3], "wb");
    if (!in || !out) {
        fprintf(stderr, "cannot open files\n");
        return 2;
    }
    TOP dut{&ctx};
    dut.ena = 1;
    unsigned char got[3];
    auto tick = [&](int ui, int uio) {
        dut.ui_in = ui;
        dut.uio_in = uio;
        dut.clk = 0;
        dut.eval();
        dut.clk = 1;
        dut.eval();
        got[0] = dut.uo_out;
        got[1] = dut.uio_out;
        got[2] = dut.uio_oe;
    };
    dut.rst_n = 0;
    for (int i = 0; i < 8; ++i) tick(64, 0);
    dut.rst_n = 1;
    for (int i = 0; i < 8; ++i) tick(64, 0);
    unsigned char r[3];
    long n = 0;
    while (fread(r, 1, 3, in) == 3) {
        dut.rst_n = r[2] & 1;
        dut.ena = r[2] >> 1 & 1;
        tick(r[0], r[1]);
        fwrite(got, 1, 3, out);
        ++n;
    }
    fclose(in);
    fclose(out);
    printf("DONE %ld\n", n);
    return 0;
}
