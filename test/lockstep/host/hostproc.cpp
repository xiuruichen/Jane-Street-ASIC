// Persistent Verilator process for the host-interface lockstep (test/lockstep/host/hostlib.py). Line protocol on
// stdin, replies on stdout (flushed per command); nothing else may print to stdout or stderr.
//
//   R <seed>   re-randomize every flop from <seed> (x-initial unique), hold clear for 4 clks, release.
//   B <n>      then n input lines "ui irq_poke flag_poke ovf_set hostq_set rd_valid rd_ok rd_data" (hex).
//              Per line: apply the inputs, read the combinational strobes (PRE), clock once, read the
//              state (POST); one line per clk with the PRE values then the POST values in the order of
//              ports.h (decimal, space separated). The first clk after R is model cycle 0.
//   Q          quit
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "Vhost_dut.h"
#include "verilated.h"

static Vhost_dut* top;
static VerilatedContext* ctx;

static void rebuild(unsigned seed) {
  if (top) {
    top->final();
    delete top;
    delete ctx;
  }
  ctx = new VerilatedContext;
  ctx->randReset(2);
  ctx->randSeed((int)seed);
  top = new Vhost_dut{ctx};
  top->clk = 0;
  top->clear = 1;
  top->ui = top->irq_poke = top->flag_poke = top->ovf_set = top->hostq_set = 0;
  top->rd_valid = top->rd_ok = top->rd_data = 0;
  top->eval();
}

static void edge() {
  top->clk = 1;
  top->eval();
  top->clk = 0;
  top->eval();
}

int main(int argc, char** argv) {
  rebuild(argc > 1 ? (unsigned)strtoul(argv[1], nullptr, 10) : 1);
  char line[512];
  while (fgets(line, sizeof line, stdin)) {
    if (line[0] == 'Q') break;
    if (line[0] == 'R') {
      unsigned seed = (unsigned)strtoul(line + 1, nullptr, 10);
      rebuild(seed);
      for (int i = 0; i < 4; i++) edge();
      top->clear = 0;
      top->eval();
      printf("OK\n");
      fflush(stdout);
    } else if (line[0] == 'B') {
      int n = atoi(line + 1);
      for (int k = 0; k < n; k++) {
        unsigned long long v[8];
        if (!fgets(line, sizeof line, stdin)) return 1;
        if (sscanf(line, "%llx %llx %llx %llx %llx %llx %llx %llx", &v[0], &v[1], &v[2], &v[3], &v[4], &v[5],
                   &v[6], &v[7]) != 8)
          return 2;
        top->ui = v[0];
        top->irq_poke = v[1];
        top->flag_poke = v[2];
        top->ovf_set = v[3];
        top->hostq_set = v[4];
        top->rd_valid = v[5];
        top->rd_ok = v[6];
        top->rd_data = v[7];
        top->eval();
#define PRE(n, w) printf("%llu ", (unsigned long long)top->n);
#define POST(n, w)
#include "ports.h"
        edge();
#undef PRE
#undef POST
#define PRE(n, w)
#define POST(n, w) printf("%llu ", (unsigned long long)top->n);
#include "ports.h"
        printf("\n");
      }
      fflush(stdout);
    }
  }
  top->final();
  return 0;
}
