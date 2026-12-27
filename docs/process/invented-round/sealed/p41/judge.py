"""Test for HAGGLE: plays the pump and judges the controller. The rules are in sheet.md."""

# OPEN stands before STEP on purpose: when both fall in the same tick, the pump notices OPEN.
WIRES = {"OPEN": "out", "STEP": "out", "GOT": "in", "DEAL": "out", "LA": "od", "LB": "od", "LC": "od"}
IDLE = {"GOT": 0}
READY = None
MAX_TICKS = 1_200_000
TAIL = 3000

G = 2                                       # grace
PATIENCE = 120_000
LANES = ("LA", "LB", "LC")
SYMBOLS = {0: ("LA",), 1: ("LB",), 2: ("LC",), 3: ("LA", "LB"), "HEAD": ("LB", "LC"), "TAIL": ("LA", "LC")}
MEANING = {v: k for k, v in SYMBOLS.items()}
CASES = ("full", "full", "partial", "edge", "small", "poor", "both", "shut", "shut")


def transactions(rng):
    out = []
    for bay in rng.sample(range(64), len(CASES)):
        want = rng.randint(20, 4095)
        out.append({"bay": bay, "want": want, "least": rng.randint(10, want - 10), "grade": rng.randint(1, 14)})
    return out


def dibits(value, bits):
    return [value >> i & 3 for i in range(0, bits, 2)]


def parity(body):
    bits = [b for d in body for b in (d & 1, d >> 1)]
    p = [0, 0, 0, 1]
    for j, b in enumerate(bits):
        p[j % 3] ^= b
        if j // 3 % 2:
            p[3] ^= b
    return [p[0] + 2 * p[1], p[2] + 2 * p[3]]


def message(fields):
    """fields: list of (name, value, bits)"""
    body = [d for _, value, bits in fields for d in dibits(value, bits)]
    return ["HEAD"] + body + parity(body) + ["TAIL"]


def make_plan(rng, txns):
    cases = list(CASES)
    rng.shuffle(cases)
    plan = []
    for case, x in zip(cases, txns):
        want, least, low = x["want"], x["least"], x["grade"]
        if case == "shut":
            wait = rng.randint(0, 255)
            plan.append({"case": "shut", "wait": wait, "reply": {"result": "shut", "wait": wait}})
            continue
        good = rng.randint(low, 15)
        bad = rng.randint(0, low - 1)
        few = rng.choice((least - 1, rng.randint(0, least - 1)))
        offer, grade = {
            "full": (rng.randint(want, 4095), good),
            "partial": (rng.randint(least + 1, want - 1), good),
            "edge": (least, low),
            "small": (few, good),
            "poor": (rng.randint(least, 4095), bad),
            "both": (few, bad)}[case]
        reason = (1 if offer < least else 0) + (2 if grade < low else 0)
        p = {"offer": offer, "grade": grade}
        if reason:
            p.update(case="pass", reason=reason,
                     reply={"result": "passed", "reason": reason, "offer": offer, "grade": grade})
        else:
            amount, lot, left = min(want, offer), rng.randint(0, 65535), rng.randint(0, 4095)
            p.update(case="take", amount=amount, lot=lot, left=left,
                     reply={"result": "taken", "amount": amount, "offer": offer, "grade": grade,
                            "lot": lot, "left": left})
        plan.append(p)
    return plan


class Pump:
    def __init__(self, w):
        self.w = w
        self.name = ""
        self.ref = 0            # tick of the last GOT edge (or of the rise of OPEN)
        self.level = 0          # level of STEP and GOT after the last step
        self.steps = 0
        self.free_from = None   # since when the device must leave the lanes alone

    def fail(self, text):
        self.w.fail(f"{self.name}: {text}")

    # ---- single steps ----
    def request(self, lo, hi, what, deadline=False):
        """Wait for the next change of STEP. Returns its tick."""
        w = self.w
        got = yield from w.change(("OPEN", "STEP"), 6000)
        if got is None:
            self.fail(f"no STEP edge came for {what}")
        if got == "OPEN":
            self.fail(f"OPEN fell although {what} was still to come")
        gap = w.t - self.ref
        since = "the rise of OPEN" if self.steps == 0 else "the last GOT edge"
        if gap < lo - G:
            self.fail(f"the STEP edge for {what} came too early, {gap} ticks after {since} (at least {lo})")
        if gap > hi + G:
            word = "missed the reaction deadline" if deadline else "came too late"
            self.fail(f"the STEP edge for {what} {word}, {gap} ticks after {since} (at most {hi})")
        self.level ^= 1
        self.steps += 1
        return w.t

    def acknowledge(self, ts, delay, what):
        """Change GOT so that the edge is on the wire at ts + delay."""
        w = self.w
        yield from w.until(ts + delay - 1)
        if w.edges("STEP", ts + 1, w.t + 1):
            self.fail(f"STEP changed again before GOT had answered the step for {what}")
        if w.level("OPEN") == 0:
            self.fail(f"OPEN fell before GOT had answered the step for {what}")
        w.drive("GOT", self.level)
        self.ref = w.t + 1

    def lanes_free(self, what):
        """The device must not have pulled a lane low since self.free_from."""
        w = self.w
        for n in LANES:
            now = None
            for t, v in w.drives[n]:
                if t <= self.free_from:
                    now = v
                elif t <= w.t and v is not None:
                    now = v
                    break
            if now is not None:
                self.fail(f"the device pulled {n} low while the lanes must be left to the pump ({what}; "
                          "let go 30 ticks before the pump's first step)")

    # ---- whole messages ----
    def receive(self, title, fields, first):
        """The device talks. ``first``: (lo, hi) for the first step."""
        w = self.w
        want = message(fields)
        got = []
        for i in range(len(want)):
            what = f"symbol {i + 1} of {title}"
            ts = yield from self.request(*(first if i == 0 else (40, 400)), what)
            for n in LANES:
                if w.edges(n, ts - 30 + G + 1, ts + 1):
                    self.fail(f"{n} was not steady from 30 ticks before the STEP edge for {what}")
            sym = MEANING.get(tuple(n for n in LANES if w.level(n) == 0))
            if sym is None:
                self.fail(f"the lanes showed no valid symbol at the STEP edge for {what}")
            if i == 0 and sym != "HEAD":
                self.fail(f"{title} did not begin with HEAD but with {sym}")
            if 0 < i < len(want) - 1 and sym in ("HEAD", "TAIL"):
                self.fail(f"{what} was {sym}, but a dibit belongs there")
            if i == len(want) - 1 and sym != "TAIL":
                self.fail(f"{title} did not end with TAIL after {len(want)} symbols but went on with {sym}")
            got.append(sym)
            yield from self.acknowledge(ts, w.span(40, 80, 240), what)
            for n in LANES:
                if w.edges(n, ts + 1, w.t + 1):
                    self.fail(f"{n} changed before GOT had answered the step for {what}")
        at = 1
        for name, value, bits in fields:
            part = got[at:at + bits // 2]
            at += bits // 2
            seen = sum(d << 2 * i for i, d in enumerate(part))
            if seen != value:
                self.fail(f"field {name} of {title} was {seen} instead of {value} (lowest dibit first)")
        if got[-3:-1] != want[-3:-1]:
            self.fail(f"the parity dibits of {title} were {got[-3]} {got[-2]} instead of {want[-3]} {want[-2]}")

    def send(self, title, fields):
        """The pump talks."""
        w = self.w
        for i, sym in enumerate(message(fields)):
            what = f"symbol {i + 1} of the pump's {title}" if i > 1 else f"symbol {i + 1} of the pump's answer"
            ts = yield from self.request(40, 400, what)
            if i == 0:
                self.free_from = ts - 30 + G
            self.lanes_free(what)
            delay = w.span(40, 400, 2000) if i == 0 else w.span(40, 80, 240)
            lead = w.span(30, min(40, delay - 5), delay - 5)
            yield from w.until(ts + delay - lead - 1)
            for n in LANES:
                if n in SYMBOLS[sym]:
                    w.drive(n, 0)
                else:
                    w.release(n)
            yield from self.acknowledge(ts, delay, what)

    def handover(self, take):
        w = self.w
        end = self.ref                      # GOT edge of the TAIL of the QUOTE
        ts = yield from self.request(40, 150, "the handover after QUOTE", True)
        rises = w.edges("DEAL", end, ts + 1)
        if take:
            if w.level("DEAL") == 0:
                self.fail("DEAL was not high at the handover although the quote is acceptable")
            if len(rises) != 1:
                self.fail("DEAL must rise exactly once between the end of QUOTE and the handover")
            if rises[0][0] > ts - 20 + G:
                self.fail(f"DEAL rose only {ts - rises[0][0]} ticks before the handover's STEP edge (at least 20)")
        elif rises or w.level("DEAL"):
            self.fail("DEAL went high although the quote is not acceptable")
        delay = w.span(40, 80, 240)
        lead = w.span(30, min(40, delay - 5), delay - 5)
        yield from w.until(ts + delay - lead - 1)
        for n in LANES:
            w.release(n)
        yield from self.acknowledge(ts, delay, "the handover")
        self.lanes_free("handover")
        self.free_from = None
        return ts

    def closing(self, after, hi, deadline):
        w = self.w
        got = yield from w.change(("OPEN", "STEP"), 6000)
        if got is None:
            self.fail(f"OPEN did not fall after {after}")
        if got == "STEP":
            self.fail(f"STEP changed after {after}, but no step may follow and OPEN must fall first")
        tc = w.t
        gap = tc - self.ref
        if gap < 40 - G:
            self.fail(f"OPEN fell too early, {gap} ticks after the end of {after} (at least 40)")
        if gap > hi + G:
            word = "missed the reaction deadline" if deadline else "came too late"
            self.fail(f"the fall of OPEN {word}, {gap} ticks after the end of {after} (at most {hi})")
        if self.free_from is not None:
            self.lanes_free(after)
        yield from w.until(tc + 40 + G)
        for n in ("STEP", "DEAL"):
            if w.level(n):
                self.fail(f"{n} was not low 40 ticks after OPEN fell")
        for n in LANES:
            if w.dev[n] is not None:
                self.fail(f"the device still held {n} low 40 ticks after OPEN fell")
        yield from w.until(tc + w.span(60, 100, 200) - 1)
        w.drive("GOT", 0)
        for n in LANES:
            w.release(n)
        return tc

    # ---- one exchange ----
    def exchange(self, k, txn, p, last):
        """``last``: tick at which OPEN fell last, or None. Returns the tick at which it falls now."""
        w = self.w
        self.name = f"exchange {k + 1}"
        yield from w.begun(k)
        early = w.edges("OPEN", 0 if last is None else last + 1, w.t)
        if early:
            if last is not None and early[0][0] - last < 300 - G:
                self.fail(f"OPEN was low for only {early[0][0] - last} ticks before it (at least 300)")
            self.fail("OPEN changed before this exchange was asked for")
        opened = yield from w.wait("OPEN", 1, PATIENCE)
        if opened is None:
            self.fail(f"OPEN did not rise within {PATIENCE} ticks")
        if last is not None and opened - last < 300 - G:
            self.fail(f"OPEN was low for only {opened - last} ticks before it (at least 300)")
        window = {"open": opened, "close": None, "steps": 0, "deal": 0}
        w.log["windows"].append(window)
        if w.level("STEP"):
            self.fail("STEP was not 0 when OPEN rose")
        self.ref, self.level, self.steps, self.free_from = opened, 0, 0, None

        yield from self.receive("ASK", [("kind", 1, 2), ("bay", txn["bay"], 6), ("want", txn["want"], 12)], (60, 400))
        if p["case"] == "shut":
            yield from self.send("SHUT", [("kind", 2, 2), ("wait", p["wait"], 8)])
            self.no_deal(opened)
            tc = yield from self.closing("SHUT", 150, True)
        else:
            yield from self.send("QUOTE", [("kind", 1, 2), ("offer", p["offer"], 12), ("grade", p["grade"], 4)])
            self.no_deal(opened)
            take = p["case"] == "take"
            agreed = yield from self.handover(take)      # STEP edge of the handover, where DEAL was judged
            if take:
                yield from self.receive("TAKE", [("kind", 2, 2), ("amount", p["amount"], 12)], (40, 400))
                yield from self.send("SLIP", [("kind", 3, 2), ("lot", p["lot"], 16), ("left", p["left"], 12)])
                tc = yield from self.closing("SLIP", 150, True)
                if w.edges("DEAL", agreed + 1, tc):
                    self.fail("DEAL did not stay high until OPEN fell")
                window["deal"] = 2
            else:
                yield from self.receive("PASS", [("kind", 3, 2), ("reason", p["reason"], 2)], (40, 400))
                tc = yield from self.closing("PASS", 400, False)
        window["steps"] = self.steps
        window["close"] = tc
        return tc

    def no_deal(self, opened):
        if self.w.level("DEAL") or self.w.edges("DEAL", opened, self.w.t + 1):
            self.fail("DEAL went high before the pump's answer was over")


def pump(w, txns):
    p = Pump(w)
    last = None
    for k, txn in enumerate(txns):
        last = yield from p.exchange(k, txn, w.log["plan"][k], last)


def peers(w, txns):
    w.log["plan"] = make_plan(w.rng, txns)
    w.log["windows"] = []
    return [pump(w, txns)]


def check(w, txns, replies):
    windows = w.log["windows"]
    for k in range(len(txns)):
        if k >= len(windows):
            w.fail(f"exchange {k + 1} never took place on the wires")
        if windows[k]["close"] is None:
            w.fail(f"exchange {k + 1} was not finished on the wires")

    # nothing extra on the wires
    for n in ("OPEN", "STEP", "DEAL"):
        if w.trace[n][0][1]:
            w.fail(f"before exchange 1: {n} was not at its idle level 0 after the setup")
    for n in LANES:
        if w.drives[n][0][1] is not None:
            w.fail(f"before exchange 1: the device pulled {n} low while no exchange was running")
    spans = [(x["open"], x["close"] + 40 + G) for x in windows]

    def outside(t):
        return not any(a <= t <= b for a, b in spans)

    def near(t):
        done = sum(1 for a, _ in spans if a <= t)
        return f"after exchange {done}" if done else "before exchange 1"

    for n in ("OPEN", "STEP", "DEAL"):
        for t, _ in w.edges(n):
            if outside(t):
                w.fail(f"{near(t)}: {n} changed while no exchange was running")
    for n in LANES:
        for t, v in w.drives[n][1:]:
            if v is not None and outside(t):
                w.fail(f"{near(t)}: the device pulled {n} low while no exchange was running")
    for k, (x, (a, b)) in enumerate(zip(windows, spans)):
        for n, count in (("OPEN", 2), ("STEP", x["steps"] + x["steps"] % 2), ("DEAL", x["deal"])):
            seen = len(w.edges(n, a, b + 1))
            if seen != count:
                w.fail(f"exchange {k + 1}: {n} changed {seen} times instead of {count}")

    # what the user got
    for k, p in enumerate(w.log["plan"]):
        want, got = p["reply"], replies[k] if k < len(replies) else None
        if not isinstance(got, dict) or got != want or any(type(got[i]) is not type(want[i]) for i in want):
            w.fail(f"exchange {k + 1}: transact returned {got!r} instead of {want!r}")
