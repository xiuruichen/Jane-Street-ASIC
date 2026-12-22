// Replays recorded chip pins into a netlist (or the RTL) and compares every output pin on every clock.
// stdin: 5 bytes per clock: ui_in, uio_in, then the expected uo_out, uio_out, uio_oe.
// argv: seed for the power-up state of every flop and SRAM word, and optionally a file for the pins the netlist drove.
#include TOP_H
#include <cstdio>
#include <cstdlib>

int main(int argc, char** argv) {
    VerilatedContext ctx;
    ctx.randReset(2);
    ctx.randSeed(argc > 1 ? atoi(argv[1]) : 1);
    FILE* out = argc > 2 ? fopen(argv[2], "wb") : nullptr;
    TOP dut{&ctx};
    dut.ena = 1;
    auto tick = [&](int ui, int uio) {
        dut.ui_in = ui;
        dut.uio_in = uio;
        dut.clk = 0;
        dut.eval();
        dut.clk = 1;
        dut.eval();
    };
    dut.rst_n = 0;
    for (int i = 0; i < 8; ++i) tick(64, 0);
    dut.rst_n = 1;
    // The shared-memory schedule is a counter that starts at reset, so the replay must start on its slot 0.
    const char* p = getenv("GL_PRE");
    for (int i = 0, n = p ? atoi(p) : 8; i < n; ++i) tick(64, 0);
    unsigned char r[5];
    long n = 0;
    for (; fread(r, 1, 5, stdin) == 5; ++n) {
        tick(r[0], r[1]);
        const unsigned char got[3] = {dut.uo_out, dut.uio_out, dut.uio_oe};
        if (out) fwrite(got, 1, 3, out);
        if (got[0] != r[2] || got[1] != r[3] || got[2] != r[4]) {
            printf("MISMATCH clk %ld: uo_out %02x want %02x, uio_out %02x want %02x, uio_oe %02x want %02x\n", n, got[0],
                   r[2], got[1], r[3], got[2], r[4]);
            return 1;
        }
    }
    if (out) fclose(out);
    printf("OK %ld\n", n);
    return n ? 0 : 2;
}
