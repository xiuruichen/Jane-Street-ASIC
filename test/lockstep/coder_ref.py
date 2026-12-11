"""LinePort-based reference for the standalone line_tx / line_rx wrapper (see test/lockstep/coder/)."""
from __future__ import annotations

import crc_ref  # noqa: F401  (puts test/lockstep/coder on sys.path)
from polyglot.engine_line import LinePort

SL_TABLE = [0, 0, 1, 2, 3, 3, 4, 5, 6, 6, 7, 8, 9, 12, 15, 15]


def bits_of(buf: list[int]) -> int:
    return sum(b << i for i, b in enumerate(buf))


class LineRef:
    """One LinePort stepped with the same per-clk inputs as the RTL wrapper (spec.IN_FIELDS dicts)."""

    def __init__(self):
        self.lp = LinePort(0, 0)

    def step(self, d: dict) -> tuple[int | None, dict]:
        """Apply one clk; returns (rx decoded bit or None, expected post-edge outputs)."""
        lp = self.lp
        bit = None
        if d.get("clear"):
            self.lp = lp = LinePort(0, 0)
        elif d.get("rebuild"):
            flags = dict(lp.flags)
            if d.get("unf_clr"):
                flags["line_unf"] = False
            for k, i in (("line_ovf", 0), ("stuff_err", 1), ("line_err", 2)):
                if d.get("flag_clr", 0) >> i & 1:
                    flags[k] = False
            self.lp = lp = LinePort(d["tx_rebuild_cfg"], d["rx_rebuild_cfg"])
            lp.flags.update(flags)
        else:
            if d.get("unf_clr"):
                lp.flags["line_unf"] = False
            for k, i in (("line_ovf", 0), ("stuff_err", 1), ("line_err", 2)):
                if d.get("flag_clr", 0) >> i & 1:
                    lp.flags[k] = False
            if d.get("tx_cfg_we"):
                lp.set_tx(d["tx_cfg_imm"])
            if d.get("force_we"):
                lp.set_force(d["force_imm"])
            if d.get("push_en"):
                n, data = d["push_n"], d["push_data"]
                lp.ltx.extend((data >> k) & 1 for k in range(n))
            if d.get("rx_cfg_we"):
                lp.set_rx(d["rx_cfg_imm"])
            if d.get("pop_en"):
                del lp.lrx[:d["pop_n"]]
            if d.get("tx_tick"):
                lp.tx_tick()
            if d.get("rx_tick"):
                bit = lp.rx_tick(d.get("p_in", 0), d.get("n_in", 0))
        return bit, self.expected()

    def expected(self) -> dict:
        lp, tx, rx = self.lp, self.lp.tx, self.lp.rx
        return dict(
            p=lp.out[0], n=lp.out[1], oe_release=int(lp.oe_released), ltx_cnt=len(lp.ltx),
            ltx_buf=bits_of(lp.ltx), tx_empty=int(lp.tx_empty()), tx_en=int(lp.tx_en),
            force_pending=int(lp.force_pending), force_active=int(lp.force_active), tx_sent=int(lp.sent),
            line_unf=int(lp.flags["line_unf"]), tx_imm=lp.tx_imm, force_imm_q=lp.force_imm,
            tx_level=tx.level, tx_ones=min(tx.ones, 16), tx_slot=tx.slot, tx_second=tx.second,
            tx_stuff=int(tx.stuff_pending),
            rx_cnt=len(lp.lrx), rx_buf=bits_of(lp.lrx), rx_en=int(lp.rx_en), rx_imm=lp.rx_imm,
            both_low=int(lp.both_low), flag_ovf=int(lp.flags["line_ovf"]), flag_stuff=int(lp.flags["stuff_err"]),
            flag_lerr=int(lp.flags["line_err"]), rx_prev=int(rx.prev), rx_ones=min(rx.ones, 16),
            rx_slot=rx.slot, rx_first=rx.first, rx_hunting=int(rx.hunting),
        )

    def mask_buf(self, exp: dict) -> dict:
        return exp


def mask_view(post: dict, exp: dict) -> tuple[dict, dict]:
    """Compare only the valid bits of the line buffers (bits at and above the count are don't-care in RTL)."""
    g = dict(post)
    g["ltx_buf"] &= (1 << exp["ltx_cnt"]) - 1
    g["rx_buf"] &= (1 << exp["rx_cnt"]) - 1
    return {k: g[k] for k in exp}, exp
