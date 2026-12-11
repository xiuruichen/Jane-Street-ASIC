// Persistent Verilator process for the standalone dmem_rings lockstep. Same protocol as test/lockstep/coder/drv.cpp:
// "B <n> <seed>" fresh model + n clks, "C <n>" continue, "Q". Per clk NIN input words in, two lines of NOUT words
// out (pre-edge, post-edge). NIN/NOUT come from the generated dims.h.
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include "Vdmem_wrap.h"
#include "dims.h"
#include "verilated.h"

static Vdmem_wrap* top;

static void emit() {
  unsigned long long o[8] = {0};
  o[0] = top->out0;
#if NOUT > 1
  o[1] = top->out1;
#endif
#if NOUT > 2
  o[2] = top->out2;
#endif
#if NOUT > 3
  o[3] = top->out3;
#endif
#if NOUT > 4
  o[4] = top->out4;
#endif
#if NOUT > 5
  o[5] = top->out5;
#endif
#if NOUT > 6
  o[6] = top->out6;
#endif
#if NOUT > 7
  o[7] = top->out7;
#endif
  for (int k = 0; k < NOUT; k++) printf(k ? " %llx" : "%llx", o[k]);
  printf("\n");
}

int main() {
  char cmd[8];
  VerilatedContext* ctx = nullptr;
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
      top = new Vdmem_wrap{ctx};
      top->clk = 0;
      top->eval();
    } else if (scanf("%d", &n) != 1 || !top) {
      return 1;
    }
    for (int i = 0; i < n; i++) {
      unsigned long long w[8] = {0};
      for (int k = 0; k < NIN; k++) if (scanf("%llx", &w[k]) != 1) return 1;
      top->in0 = w[0];
#if NIN > 1
      top->in1 = w[1];
#endif
#if NIN > 2
      top->in2 = w[2];
#endif
#if NIN > 3
      top->in3 = w[3];
#endif
#if NIN > 4
      top->in4 = w[4];
#endif
#if NIN > 5
      top->in5 = w[5];
#endif
#if NIN > 6
      top->in6 = w[6];
#endif
#if NIN > 7
      top->in7 = w[7];
#endif
      top->clk = 0; top->eval();
      emit();
      top->clk = 1; top->eval();
      top->clk = 0; top->eval();
      emit();
    }
    fflush(stdout);
  }
  return 0;
}
