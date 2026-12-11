"""The stub boundary: what the RTL implements, what the fuzz generates and the ratchet baseline must agree."""
from pathlib import Path

from polyglot import fuzz, gen_hw

BASELINE = Path(__file__).resolve().parents[2] / "test" / "lockstep" / "implemented_baseline.txt"


def _entries(ops, conds, srcs, ins, outs) -> set[str]:
    return ({f"op {o.name}" for o in ops} | {f"cond {c.name}" for c in conds}
            | {f"wait_src {w.name}" for w in srcs} | {f"in_src {i.name}" for i in ins}
            | {f"out_dst {d.name}" for d in outs})


def test_fuzz_generates_exactly_what_the_rtl_implements():
    # a fuzz op the RTL lacks would fail the lockstep run; an implemented op the fuzz never emits is untested
    assert fuzz.FUZZ_OPS == set(gen_hw.IMPL_OPS)
    assert fuzz.FUZZ_CONDS == set(gen_hw.IMPL_CONDS)
    assert fuzz.FUZZ_WAIT_SRCS == set(gen_hw.IMPL_WAIT_SRCS)
    assert fuzz.FUZZ_IN_SRCS == set(gen_hw.IMPL_IN_SRCS)
    assert fuzz.FUZZ_OUT_DSTS == set(gen_hw.IMPL_OUT_DSTS)


def test_implemented_set_only_grows():
    base = {x for x in BASELINE.read_text().splitlines() if x and not x.startswith("#")}
    now = _entries(gen_hw.IMPL_OPS, gen_hw.IMPL_CONDS, gen_hw.IMPL_WAIT_SRCS, gen_hw.IMPL_IN_SRCS, gen_hw.IMPL_OUT_DSTS)
    assert base <= now, f"implemented ops/conds shrank (ratchet): {sorted(base - now)}"


def test_packaged_masks_match(tmp_path):
    pkg = (Path(__file__).resolve().parents[2] / "rtl" / "isa_pkg.sv").read_text()
    for name, members in (("ISA_IMPL_OPS", gen_hw.IMPL_OPS), ("ISA_IMPL_CONDS", gen_hw.IMPL_CONDS),
                          ("ISA_IMPL_WAIT_SRCS", gen_hw.IMPL_WAIT_SRCS), ("ISA_IMPL_IN_SRCS", gen_hw.IMPL_IN_SRCS),
                          ("ISA_IMPL_OUT_DSTS", gen_hw.IMPL_OUT_DSTS)):
        value = sum(1 << int(m) for m in members)
        assert f"localparam logic [31:0] {name} = 32'h{value:08X};" in pkg or f"{name} = 32'd{value};" in pkg
