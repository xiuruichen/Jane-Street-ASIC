// The replay harness behind a pipe: stdin and stdout carry the UART bytes of the board's serial port.
#include <cstdio>
#include <cstdlib>
#include <deque>
#include <fcntl.h>
#include <poll.h>
#include <unistd.h>
#include "Vreplay_core.h"

int main(int argc, char** argv) {
    VerilatedContext ctx;
    ctx.randReset(2);
    ctx.randSeed(argc > 1 ? atoi(argv[1]) : 1);
    Vreplay_core d{&ctx};
    d.clk = d.cclk = 0;
    d.uart_rx = 1;
    d.por_n = 0;
    std::deque<unsigned char> in;
    bool open = true;
    int tx_bit = -1, tx_cnt = 0, rx_bit = -1, rx_cnt = 0, sh = 0;
    long idle = 0;
    for (long t = 0;; ++t) {
        if (t == 20) d.por_n = 1;
        if (open && in.size() < 64 && t > 400 && (t & 63) == 0) {
            pollfd p{0, POLLIN, 0};
            if (poll(&p, 1, d.busy ? 0 : in.empty() && ++idle > 2000 ? 5 : 0) > 0) {
                unsigned char b[4096];
                const ssize_t n = read(0, b, sizeof b);
                if (n <= 0) open = false;
                else in.insert(in.end(), b, b + n), idle = 0;
            }
        }
        if (!open && in.empty() && tx_bit < 0) return 0;
        if (tx_bit < 0 && !in.empty()) { tx_bit = 0; tx_cnt = 0; }
        if (tx_bit >= 0) {
            d.uart_rx = tx_bit == 0 ? 0 : tx_bit == 9 ? 1 : in.front() >> (tx_bit - 1) & 1;
            if (++tx_cnt == CLKS_PER_BIT) {
                tx_cnt = 0;
                if (++tx_bit == 10) { tx_bit = -1; in.pop_front(); }
            }
        }
        const bool gate = d.run;            // like BUFGCE: the enable counts while the clock is low
        d.clk = 1;
        if (gate) d.cclk = 1;
        d.eval();
        d.clk = d.cclk = 0;
        d.eval();
        if (rx_bit < 0) {
            if (!d.uart_tx && t > 400) { rx_bit = 0; rx_cnt = CLKS_PER_BIT * 3 / 2; sh = 0; }
        } else if (--rx_cnt == 0) {
            rx_cnt = CLKS_PER_BIT;
            if (rx_bit < 8) sh |= d.uart_tx << rx_bit++;
            else {
                const unsigned char b = sh;
                if (!d.uart_tx || write(1, &b, 1) != 1) return 3;
                rx_bit = -1;
            }
        }
    }
}
