// Persistent Verilator process for the standalone CRC / line-coder lockstep tests.
// Protocol (stdin, text): "B <n> <seed>": run n clks with a fresh model randomized from <seed> (x-initial
// unique); then n lines of "<in0> <in1> <in2> <in3>" (hex). Per clk two reply lines of 4 hex words: the outputs
// after the inputs settle but before the clock edge (pre), then after the edge (post). "Q" quits.
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include "Vcoder_wrap.h"
#include "verilated.h"

int main() {
  char cmd[8];
  while (scanf("%7s", cmd) == 1) {
    if (cmd[0] == 'Q') break;
    int n; unsigned seed;
    if (scanf("%d %u", &n, &seed) != 2) return 1;
    auto* ctx = new VerilatedContext;
    ctx->randReset(2);
    ctx->randSeed((int)seed);
    auto* top = new Vcoder_wrap{ctx};
    top->clk = 0; top->in0 = top->in1 = top->in2 = top->in3 = 0; top->eval();
    for (int i = 0; i < n; i++) {
      unsigned long long a, b, c, d;
      if (scanf("%llx %llx %llx %llx", &a, &b, &c, &d) != 4) return 1;
      top->in0 = a; top->in1 = b; top->in2 = c; top->in3 = d;
      top->clk = 0; top->eval();
      printf("%llx %llx %llx %llx\n", (unsigned long long)top->out0, (unsigned long long)top->out1,
             (unsigned long long)top->out2, (unsigned long long)top->out3);
      top->clk = 1; top->eval();
      top->clk = 0; top->eval();
      printf("%llx %llx %llx %llx\n", (unsigned long long)top->out0, (unsigned long long)top->out1,
             (unsigned long long)top->out2, (unsigned long long)top->out3);
    }
    fflush(stdout);
    top->final();
    delete top;
    delete ctx;
  }
  return 0;
}
