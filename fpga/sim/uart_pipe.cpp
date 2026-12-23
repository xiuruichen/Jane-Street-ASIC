// Verilator model of cmod_core behind a pipe. stdin: u32 count, then that many UART bytes. stdout: the same number of
// bytes minus the frame length bytes, as given by a second u32. PPM shifts the PC's bit rate against the board's.
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>
#include "Vcmod_core.h"

int main(int argc, char** argv) {
    const double cpb = CLKS_PER_BIT * (1.0 + (argc > 1 ? atof(argv[1]) : 0) * 1e-6);
    VerilatedContext ctx;
    ctx.randReset(2);
    ctx.randSeed(argc > 2 ? atoi(argv[2]) : 1);
    Vcmod_core d{&ctx};
    auto tick = [&] { d.clk = 0; d.eval(); d.clk = 1; d.eval(); };
    d.uart_rx = 1;
    d.rst_n = 0;
    for (int i = 0; i < 8; ++i) tick();
    d.rst_n = 1;
    for (int i = 0; i < 8; ++i) tick();
    uint32_t n[2];
    while (fread(n, 4, 2, stdin) == 2) {
        std::vector<uint8_t> in(n[0]), out;
        if (n[0] && fread(in.data(), 1, n[0], stdin) != n[0]) return 2;
        int rx = -1, cnt = 0, sh = 0;
        const long send = (long)(n[0] * 10 * cpb) + 1, limit = send + 40 * CLKS_PER_BIT + 200;
        for (long t = 0; t < limit; ++t) {
            const long bit = (long)(t / cpb), k = bit / 10, b = bit % 10;
            d.uart_rx = k >= (long)in.size() ? 1 : b == 0 ? 0 : b == 9 ? 1 : (in[k] >> (b - 1)) & 1;
            tick();
            if (rx < 0) {
                if (!d.uart_tx) { rx = 0; cnt = CLKS_PER_BIT * 3 / 2; sh = 0; }
            } else if (--cnt == 0) {
                cnt = CLKS_PER_BIT;
                if (rx < 8) sh |= d.uart_tx << rx++;
                else { if (!d.uart_tx) return 3; out.push_back(sh); rx = -1; }
            }
        }
        if (out.size() != n[1]) fprintf(stderr, "got %zu bytes, expected %u\n", out.size(), n[1]);
        out.resize(n[1]);
        fwrite(out.data(), 1, out.size(), stdout);
        fflush(stdout);
    }
}
