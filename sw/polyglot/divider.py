"""Golden model of the fractional clock divider with edge resync.

period = int_part*256 + frac (8.8 fixed point), at least MIN_PERIOD = 512 (pipelined
fetch ruling of 2026-12-16: an engine ticks at most every second clk). Each clk:
acc += 256; if acc >= period and the tick is allowed, tick and acc -= period. When a
tick is due but not allowed (``allow=False``: the clk right after a tick, or the
fetched word is not valid yet, see docs/isa.md "Pipelined fetch") the accumulator
still advances and the tick is due on the next clk. Reset state: acc = 0, so the
first tick comes after ceil(period/256) clks.

Resync: ``step(resync_edge=True)`` *replaces* the accumulate on that clk:
acc = period//2, and that clk never ticks. The next tick then lands about
half a period later (mid-bit).

ISA mapping: SETR DIV writes the 16-bit integer part (``set_int``). CFG
DIV_FRAC imm[7:0] is the fraction (``set_frac``, 0..255). Setters do not touch ``acc``; if a
smaller period leaves acc >= period, a tick is due on every clk the guard allows
(every second clk) until acc < period.
"""

MIN_PERIOD = 512  # clks*256: two clks per tick at the fastest
INT_MAX = 0xFFFF
FRAC_IMM_MAX = 0xFF


class Divider:
    def __init__(self, int_part: int = 0, frac: int = 0):
        if not 0 <= int_part <= 0xFFFF:
            raise ValueError("int_part is 16 bits")
        if not 0 <= frac <= 0xFF:
            raise ValueError("frac is 8 bits")
        self.int_part = int_part
        self.frac = frac
        self.acc = 0

    def set_int(self, v: int) -> None:
        """SETR DIV: 16-bit integer part."""
        if not 0 <= v <= INT_MAX:
            raise ValueError("SETR DIV is 16 bits")
        self.int_part = v

    def set_frac(self, v: int) -> None:
        """CFG DIV_FRAC: 8-bit fraction v/256."""
        if not 0 <= v <= FRAC_IMM_MAX:
            raise ValueError("DIV_FRAC is 8 bits")
        self.frac = v

    @property
    def period(self) -> int:
        return max(self.int_part * 256 + self.frac, MIN_PERIOD)

    def step(self, resync_edge: bool = False, allow: bool = True) -> bool:
        p = self.period
        if resync_edge:
            self.acc = p // 2
            return False
        self.acc += 256
        if self.acc >= p and allow:
            self.acc -= p
            return True
        return False
