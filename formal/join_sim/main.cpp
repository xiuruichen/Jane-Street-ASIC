// Replays a pin trace through f_join.sv from reset, with random power-up state. Every assumption and every assertion of the
// proof is checked on every clk (Verilator stops at the first one that is false). Prints how often each cover point was hit.
#include "Vf_join.h"
#include "Vf_join___024root.h"
#include "verilated.h"
#include "verilated_cov.h"
#include <cstdio>
#include <cstdlib>
int main(int argc, char** argv) {
  VerilatedContext ctx;
  ctx.randReset(2);
  ctx.randSeed(atoi(argv[2]));
  Vf_join t{&ctx};
  srand(atoi(argv[2]));
  t.any_x = atoi(argv[3]); t.any_y = rand();
  t.clk = 0; t.rst_n = 0; t.ui_in = 0x40; t.mosi_b = 0; t.uio_in = 0;
  auto* r = t.rootp;
  FILE* f = fopen(argv[1], "r");
  unsigned a, b, u; long n = 0;
  auto premise_m = [&] {       // K's program memory and its output register: equal garbage when reset takes hold
#ifdef F_K1
  r->f_join__DOT__b__DOT__imem1__DOT__mem = r->f_join__DOT__a__DOT__imem1__DOT__mem;
  r->f_join__DOT__b__DOT__imem1__DOT__dr_r = r->f_join__DOT__a__DOT__imem1__DOT__dr_r;
#else
  r->f_join__DOT__b__DOT__imem0__DOT__mem = r->f_join__DOT__a__DOT__imem0__DOT__mem;
  r->f_join__DOT__b__DOT__imem0__DOT__dr_r = r->f_join__DOT__a__DOT__imem0__DOT__dr_r;
#endif
  };
  auto clk = [&] { t.eval(); t.clk = 1; t.eval(); if (n == 1) premise_m(); t.clk = 0; t.eval(); n++; };
  for (int i = 0; i < 8; i++) clk();
  t.rst_n = 1;
  for (int i = 0; i < 20; i++) clk();
  while (fscanf(f, "%x %x %x", &a, &b, &u) == 3) { t.ui_in = a; t.mosi_b = b >> 5 & 1; t.uio_in = u; clk(); }
  ctx.coveragep()->write("work/coverage.dat");
  printf("%ld clks, no assumption and no assertion violated\n", n);
}
