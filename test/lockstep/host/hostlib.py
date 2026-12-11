"""Host-interface lockstep (R6a): the golden ``Chip`` driven through its pins by ``SpiHost`` is recorded clk by
clk, then the exact same pin stimulus is replayed into the RTL (``host_dut``: sync2 + host_if + engine stub).

Both sides see identical per-clk inputs: the pins, and the few chip-level values the model computes elsewhere
(DMEM result queue head, TX overflow pulses, shared IRQ flag and engine flag pokes). Everything the interface
produces is compared after every clk: MISO, every op strobe (against the model's host-op log), the host
control masks, IMEM and EXEC strobes, the DMEM/TX request bus, the STATUS word, the shared IRQ flags and
every SPI target state field (docs/host.md "Counter widths (RTL)"). Register state is compared through the
real read path (READ_REG frames): ``scan_all`` reads every register of every block at the end of a stream.

The model side differs from a plain ``Chip`` in two places only (``LoggedChip``): host ops are logged, and
IMEM writes and EXEC never change an engine (the RTL here has no engines), so the model's engines keep
running the all-zero IMEM (`JMP ALWAYS 0`). TX_PUSH and RX_POP to an engine with an enabled ring are never
issued by the generators (the RTL ring pointer inputs are tied to 0): documented exclusion.
"""

from __future__ import annotations

import fcntl
import random
import re
import subprocess
import sys
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "sw"))   # this worktree's polyglot, not an installed copy

from polyglot import host as host_mod  # noqa: E402
from polyglot import regmap as rm  # noqa: E402
from polyglot import spi_target as sp  # noqa: E402
from polyglot.chip import Chip  # noqa: E402
from polyglot.host import SpiHost  # noqa: E402

M32 = 0xFFFFFFFF
CHUNK = 48
PORTS = [(m.group(1), m.group(2)) for m in re.finditer(r"^(PRE|POST)\((\w+),", (HERE / "ports.h").read_text(), re.M)]
NAMES = [n for k, n in PORTS if k == "PRE"] + [n for k, n in PORTS if k == "POST"]   # hostproc prints PRE then POST


class HostMismatch(AssertionError):
    pass


# ---------------------------------------------------------------------------------------------------------------
# model side
# ---------------------------------------------------------------------------------------------------------------
class LoggedChip(Chip):
    """Golden chip with a log of the host ops the SPI target issues each clk."""

    def __init__(self, n: int = 2):
        self.oplog: list[tuple] = []
        self.cleared = 0
        self.pops = 0
        self._applying = False
        super().__init__(n_engines=n)
        d = self.dmem
        orig = d.host_result

        def counted():
            before = len(d.rq)
            r = orig()
            if len(d.rq) < before:
                self.pops += 1
            return r

        d.host_result = counted   # host_result_ok drains through it, so each pop is counted once

        self.cfgev: set[tuple[str, int]] = set()   # model reloads: ("crc_a"|"crc_b"|"line", engine)
        for k, eng in enumerate(self.engines):
            def rc(cfg, k=k, eng=eng, orig=eng.reconfigure):
                old = eng.cfg
                if cfg.crc_a != old.crc_a:
                    self.cfgev.add(("crc_a", k))
                if cfg.crc_b != old.crc_b:
                    self.cfgev.add(("crc_b", k))
                if (cfg.coder_tx, cfg.coder_rx, cfg.resync) != (old.coder_tx, old.coder_rx, old.resync):
                    self.cfgev.add(("line", k))
                orig(cfg)

            eng.reconfigure = rc

    def host_reg_write(self, addr, val):
        self.oplog.append(("reg", addr, val & M32))
        super().host_reg_write(addr, val)

    def write_imem(self, engine, addr, word):
        self.oplog.append(("imem", engine, addr & 255, word & M32))
        super().write_imem(engine, addr, 0)   # the RTL under test has no IMEM: the model keeps its zero program

    def push_tx(self, engine, word):
        self.oplog.append(("push", engine, word & M32))
        super().push_tx(engine, word)

    def exec(self, engine, word):
        self.oplog.append(("exec", engine, word & M32))   # logged only: no injection (zero program stays)

    def ctrl(self, run=0, halt=0, step=0, restart=0):
        self.oplog.append(("regctrl" if self._applying else "ctrl", run, halt, step, restart))
        super().ctrl(run, halt, step, restart)

    def dmem_read(self, addr):
        self.oplog.append(("drd", addr % 512))
        super().dmem_read(addr)

    def dmem_write(self, addr, word):
        self.oplog.append(("dwr", addr % 512, word & M32))
        super().dmem_write(addr, word)

    def host_peek(self, engine, off):
        self.oplog.append(("peek", engine, off))
        super().host_peek(engine, off)

    def host_commit(self, engine):
        self.oplog.append(("commit", engine))
        super().host_commit(engine)

    def clear_err(self, mask):
        self.cleared |= mask
        super().clear_err(mask)

    def _apply_host(self):
        self._applying = True
        try:
            super()._apply_host()
        finally:
            self._applying = False


@dataclass
class Recorder:
    """Stands in for the chip towards ``SpiHost`` (which only calls ``step``). Records inputs and expectations."""
    chip: LoggedChip
    seed: int = 1
    p_irq: float = 0.0       # per clk probability of poking shared IRQ flags / engine flags / an RX FIFO word
    p_flag: float = 0.0
    p_rx: float = 0.0
    rows: list = field(default_factory=list)
    exp: list = field(default_factory=list)

    def __post_init__(self):
        self.rng = random.Random(self.seed)

    def step(self, ui: int, uio: int = 0):
        ch, n = self.chip, self.chip.n
        rq = ch.dmem.rq
        rv, rok, rdata = int(bool(rq)), (int(ch.dmem.rqok[0]) if rq else 1), (rq[0] if rq else 0)
        hov0, hq0 = list(ch.host_ovf), ch.hostq_ovf
        run_pre = sum(int(e.running) << k for k, e in enumerate(ch.engines))
        ch.oplog, ch.cleared, ch.pops = [], 0, 0
        ch.cfgev = set()
        out = ch.step(ui, uio)
        ovf = sum(1 << k for k in range(n) if ch.host_ovf[k] and (not hov0[k] or ch.cleared >> (4 + k) & 1))
        hqs = int(ch.hostq_ovf and (not hq0 or bool(ch.cleared >> 25 & 1)))
        irq = flag = 0
        if self.p_irq and self.rng.random() < self.p_irq:
            irq = self.rng.randrange(1, 256)
            ch.irq_flags |= irq
        if self.p_flag and self.rng.random() < self.p_flag:
            e, bits = self.rng.randrange(n), self.rng.randrange(1, 64)
            for i, k in enumerate(rm.FLAG_BITS):
                if bits >> i & 1:
                    ch.engines[e].flags[k] = True
            flag = bits << (8 * e)
        if self.p_rx and self.rng.random() < self.p_rx:
            eng = ch.engines[self.rng.randrange(n)]
            if len(eng.rx_fifo) < eng.cfg.fifo_depth:
                eng.rx_fifo.append(self.rng.getrandbits(32))
        s = ch.spi
        pulse = {k: sum(1 << e for (kk, e) in ch.cfgev if kk == k) for k in ("crc_a", "crc_b", "line")}
        cfgs = {}
        for e in range(min(n, 2)):
            cfg = ch.engines[e].cfg
            for bank, nm in ((0, "a"), (1, "b")):
                raw = ch.regmap.crc[e][bank]
                cfgs[f"o_e{e}_crc_{nm}_ctl"] = (raw["ctl"] >> 8 & 3) << 6 | raw["ctl"] & 63   # packed {9:8, 5:0}
                for f in ("poly", "init", "xorout", "residue"):
                    cfgs[f"o_e{e}_crc_{nm}_{f}"] = raw[f]
            cfgs[f"o_e{e}_coder_tx_cfg"] = cfg.coder_tx.to_cfg()
            cfgs[f"o_e{e}_coder_rx_cfg"] = cfg.coder_rx.to_cfg()
            cfgs[f"o_e{e}_resync_cfg"] = cfg.resync
        self.rows.append((ui & 0xFF, irq, flag, ovf, hqs, rv, rok, rdata))
        self.exp.append(dict(
            cfgs=cfgs, pulse=pulse,
            miso=out[0] >> 7 & 1, ops=list(ch.oplog), pops=ch.pops, run_pre=run_pre,
            status=ch.regmap.status_word(), irq=ch.irq_flags, mask=ch.irq_out_mask,
            bitc=s.bitc, nbyte=s.nbyte, sh=s.sh, h0=s.hdr[0] if s.hdr else 0, cmd=0 if s.bad else s.cmd,
            bad=int(s.bad), addr=s.addr, acc=s.acc, wb=s.wb, wdone=int(s.wdone), hdone=int(s.hdone),
            dbit=s.dbit, dstart=int(s.dstart), out_sr=s.out_sr, cur=s.cur, sck_prev=s.sck_prev,
            outst=min(s.outst, 7), discard=min(s.discard, 7)))
        return out


# ---------------------------------------------------------------------------------------------------------------
# RTL side
# ---------------------------------------------------------------------------------------------------------------
def ensure_built(n: int) -> Path:
    """Build the Verilator process once (file lock: parallel pytest workers must not build at the same time)."""
    exe = HERE / f"build_n{n}" / "hostproc"
    with open(HERE / ".build.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        r = subprocess.run(["make", "-C", str(HERE), f"N={n}"], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(f"hostproc build failed:\n{r.stdout[-3000:]}\n{r.stderr[-3000:]}")
    return exe


class RtlProc:
    def __init__(self, n: int):
        self.n = n
        self.p = subprocess.Popen([str(ensure_built(n)), "1"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True, bufsize=1 << 16)

    def reset(self, seed: int) -> None:
        self.p.stdin.write(f"R {seed}\n")
        self.p.stdin.flush()
        assert self.p.stdout.readline().strip() == "OK"

    def run(self, rows: list) -> list[dict]:
        out = []
        for i in range(0, len(rows), CHUNK):
            part = rows[i:i + CHUNK]
            self.p.stdin.write(f"B {len(part)}\n" + "".join(" ".join(f"{v:x}" for v in r) + "\n" for r in part))
            self.p.stdin.flush()
            for _ in part:
                line = self.p.stdout.readline()
                if not line:
                    raise RuntimeError(f"hostproc died: {self.p.poll()}")
                out.append(dict(zip(NAMES, map(int, line.split()))))
        return out

    def close(self) -> None:
        if self.p.poll() is None:
            self.p.stdin.write("Q\n")
            self.p.stdin.flush()
            self.p.wait(timeout=10)


def rtl_ops(r: dict) -> list[tuple]:
    ops = []
    if r["o_op_valid"]:
        c, e, a, w = r["o_op_cmd"], r["o_op_eng"], r["o_op_addr"], r["o_op_wdata"]
        ops.append({sp.CMD_WRITE_REG: ("reg", a, w), sp.CMD_WRITE_IMEM: ("imem", e, a & 255, w),
                    sp.CMD_WRITE_DMEM: ("dwr", a % 512, w), sp.CMD_READ_DMEM: ("drd", a % 512),
                    sp.CMD_TX_PUSH: ("push", e, w), sp.CMD_RX_POP: ("peek", e, a & 1),
                    sp.CMD_EXEC: ("exec", e, w),
                    sp.CMD_CTRL: ("ctrl", w >> 24, w >> 16 & 255, w >> 8 & 255, w & 255)}[c])
    if r["o_commit_valid"]:
        ops.append(("commit", r["o_op_eng"]))
    return sorted(ops)


def compare(rec: Recorder, rtl: list[dict], tag: str = "") -> None:
    n = rec.chip.n
    full = (1 << n) - 1
    unf_exp = 0
    for i, (ex, r) in enumerate(zip(rec.exp, rtl)):
        bad: list[tuple] = []

        def chk(name, got, want):
            if got != want:
                bad.append((name, got, want))

        ops = ex["ops"]
        chk("ops", rtl_ops(r), sorted(o for o in ops if o[0] != "regctrl"))
        chk("rd_req", r["o_rd_req"], int(ex["pops"] > 0))
        for key, k in (("o_run", 1), ("o_halt", 2), ("o_step", 3), ("o_restart", 4)):
            chk(key, r[key], sum(o[k] for o in ops if o[0] in ("ctrl", "regctrl")) & full)
        im = [o for o in ops if o[0] == "imem"]
        chk("imem_we", r["o_imem_we"], (1 << im[0][1]) if im and not ex["run_pre"] >> im[0][1] & 1 else 0)
        if im:
            chk("imem_waddr", r["o_imem_waddr"], im[0][2])
            chk("imem_wdata", r["o_imem_wdata"], im[0][3])
        xe = [o for o in ops if o[0] == "exec"]
        chk("exec_valid", r["o_exec_valid"], (1 << xe[0][1]) if xe else 0)
        if xe:
            chk("exec_word", r["o_exec_word"], xe[0][2])
        hq = [(k, o) for o in ops for k in [{"drd": 0, "dwr": 1, "peek": 2, "push": 3}.get(o[0])] if k is not None]
        chk("hq_valid", r["o_hq_valid"], int(bool(hq)))
        if hq:
            k, o = hq[0]
            chk("hq_kind", r["o_hq_kind"], k)
            if o[0] in ("drd", "dwr"):
                chk("hq_addr", r["o_hq_addr"] % 512, o[1])
            else:
                chk("hq_eng", r["o_hq_eng"], o[1])
            if o[0] == "dwr":
                chk("hq_wdata", r["o_hq_wdata"], o[2])
            if o[0] == "push":
                chk("hq_wdata", r["o_hq_wdata"], o[2])
        cm = [o for o in ops if o[0] == "commit"]
        chk("commit", r["o_commit"], int(bool(cm)))
        if cm:
            chk("commit_eng", r["o_commit_eng"], cm[0][1])
        chk("miso", r["o_miso"], ex["miso"])
        chk("status", r["o_status"], ex["status"])
        chk("irq_flags", r["o_irq_flags"], ex["irq"])
        chk("irq_mask", r["o_irq_mask"], ex["mask"])
        for key in ("bitc", "nbyte", "sh", "h0", "cmd", "bad", "addr", "acc", "wb", "wdone", "hdone", "dbit",
                    "dstart", "out_sr", "cur", "sck_prev", "outst", "discard"):
            chk(key, r["o_" + key], ex[key])
        chk("crc_a_changed", r["o_crc_a_chg"], ex["pulse"]["crc_a"])
        chk("crc_b_changed", r["o_crc_b_chg"], ex["pulse"]["crc_b"])
        chk("coder_tx_changed", r["o_ltx_chg"], ex["pulse"]["line"])
        chk("coder_rx_changed", r["o_lrx_chg"], ex["pulse"]["line"])
        for key, want in ex["cfgs"].items():
            chk(key, r[key], want)
        if bad:
            lo = max(0, i - 4)
            ctx = "\n".join(f"  clk {j}: ui={rec.rows[j][0]:#04x} model ops={rec.exp[j]['ops']} "
                            f"rtl ops={rtl_ops(rtl[j])} miso m/r={rec.exp[j]['miso']}/{rtl[j]['o_miso']}"
                            for j in range(lo, i + 1))
            raise HostMismatch(f"{tag} clk {i}: " + "; ".join(f"{k}: rtl={g:#x} model={w:#x}" if isinstance(w, int)
                                                              and isinstance(g, int) else f"{k}: rtl={g} model={w}"
                                                              for k, g, w in bad) + "\n" + ctx)


# ---------------------------------------------------------------------------------------------------------------
# stream execution
# ---------------------------------------------------------------------------------------------------------------
class Session:
    """One model chip + recorder + SpiHost; ``finish`` replays the recording into the RTL and compares."""

    def __init__(self, n: int = 2, sck_div: int = 4, seed: int = 1, p_irq: float = 0.0, p_flag: float = 0.0,
                 p_rx: float = 0.0):
        self.n = n
        self.chip = LoggedChip(n)
        self.rec = Recorder(self.chip, seed, p_irq, p_flag, p_rx)
        self.host = SpiHost(self.rec, sck_div=sck_div)
        self.seed = seed

    def ring_on(self, e: int, kind: str) -> bool:
        return (self.chip.dmem.tx if kind == "tx" else self.chip.dmem.rx)[e].enabled

    def run(self, cmd: tuple) -> None:
        h, k = self.host, cmd[0]
        if k == "wreg":
            h.write_reg(cmd[1], list(cmd[2]))
        elif k == "rreg":
            h.read_reg(cmd[1], cmd[2])
        elif k == "wimem":
            h.load_program(cmd[1], list(cmd[3]), cmd[2])
        elif k == "wdmem":
            h.write_dmem(cmd[1], list(cmd[2]))
        elif k == "rdmem":
            h.read_dmem(cmd[1], cmd[2])
        elif k == "push":
            if cmd[1] >= self.n or not self.ring_on(cmd[1], "tx"):
                h.tx_push(cmd[1], list(cmd[2]))
        elif k == "rxpop":
            if cmd[1] >= self.n or not self.ring_on(cmd[1], "rx"):
                h.rx_pop(cmd[1], cmd[2])
        elif k == "status":
            h.status()
        elif k == "exec":
            h.exec(cmd[1], cmd[2])
        elif k == "ctrl":
            h.ctrl(*cmd[1:5])
        elif k == "abort":
            h.abort(list(cmd[1]), cmd[2])
        elif k == "raw":
            h.frame(list(cmd[1]), cmd[2])
        elif k == "idle":
            h.idle(cmd[1])
        else:
            raise ValueError(cmd)

    def scan_all(self) -> None:
        """Read every register (and some unmapped/out-of-range ones) through the real read path."""
        self.host.read_reg(0x000, 9)
        for e in range(self.n):
            self.host.read_reg(0x100 * (e + 1), 38)
        self.host.read_reg(0x100 * (self.n + 1), 2)   # first block above N reads 0
        self.host.read_reg(0x1000, 1)                 # addr[15:12] != 0

    def finish(self, rtl: RtlProc, tag: str = "") -> None:
        rtl.reset(self.seed)
        compare(self.rec, rtl.run(self.rec.rows), tag)


_PROCS: dict[int, RtlProc] = {}


def rtl_for(n: int) -> RtlProc:
    if n not in _PROCS:
        _PROCS[n] = RtlProc(n)
    return _PROCS[n]


def close_all() -> None:
    for p in _PROCS.values():
        p.close()
    _PROCS.clear()
