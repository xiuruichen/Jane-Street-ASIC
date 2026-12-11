// Persistent Verilator process for the standalone CRC / line-coder lockstep tests.
// Protocol (stdin, text): "B <n> <seed>": fresh model randomized from <seed> (x-initial unique), then run n clks;
// "C <n>": run n more clks on the same model (closed-loop tests); "Q" quits. Each command is followed by n lines
// "<in0> <in1> <in2> <in3>" (hex). Per clk two reply lines of 4 hex words: the outputs after the inputs settle but
// before the clock edge (pre), then after the edge (post).
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include "Vcoder_wrap.h"
#include "verilated.h"

int main() {
  char cmd[8];
  VerilatedContext* ctx = nullptr;
  Vcoder_wrap* top = nullptr;
  while (scanf("%7s", cmd) == 1) {
    if (cmd[0] == 'Q') break;
    int n;
    if (cmd[0] == 'B') {
      unsigned seed;
      if (scanf("%d %u", &n, &seed) != 2) return 1;
      if (top) { top->final(); delete top; delete ctx; }
      ctx = new VerilatedContext;
      ctx->randReset(2);
      ctx->randSeed((int)seed);
      top = new Vcoder_wrap{ctx};
      top->clk = 0; top->in0 = top->in1 = top->in2 = top->in3 = 0; top->eval();
    } else if (scanf("%d", &n) != 1 || !top) {
      return 1;
    }
    for (int i = 0; i < n; i++) {
      unsigned long long a, b, c, d;
      if (scanf("%llx %llx %llx %llx", &a, &b, &c, &d) != 4) return 1;
      top->in0 = a; top->in1 = b; top->in2 = c; top->in3 = d;
      top->clk = 0; top->eval();
      printf("%llx %llx %llx %llx %llx\n", (unsigned long long)top->out0, (unsigned long long)top->out1,
             (unsigned long long)top->out2, (unsigned long long)top->out3, (unsigned long long)top->out4);
      top->clk = 1; top->eval();
      top->clk = 0; top->eval();
      printf("%llx %llx %llx %llx %llx\n", (unsigned long long)top->out0, (unsigned long long)top->out1,
             (unsigned long long)top->out2, (unsigned long long)top->out3, (unsigned long long)top->out4);
    }
    fflush(stdout);
  }
  return 0;
}
