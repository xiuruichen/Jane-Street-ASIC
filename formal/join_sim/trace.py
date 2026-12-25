"""Pin traces for the isolation proof's simulation check: one host session, twice. Engine K streams I2S audio in both runs.
Engine J runs a UART in run a and a servo pulse in run b, is loaded while K plays, and gets different data.
Usage: trace.py K FILE. Each line of FILE: ui_in of run a, ui_in of run b, uio_in (hex)."""
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "sw"), str(ROOT / "sw/tests")]
from fw_helpers import build  # noqa: E402
from lyrebird.asm import assemble  # noqa: E402
from lyrebird.host import SpiHost  # noqa: E402


class Pins:
    def __init__(self):
        self.log = []

    def step(self, ui, uio):
        self.log.append((ui, uio))
        return 0, 0, 0


# Empties its ring as fast as the engine can, so that both engines and the host want the memory at the same time.
DRAIN = """
.config {{
    out_base={pin} out_count=1
    set_base={pin} set_count=1
}}
    set pindirs, 1
next:
    pull block
    out pins, 1
    jmp next
"""


def session(K, prog_j, data_j, exec_j, prog_j2):
    J, noise = 1 - K, random.Random(7)
    free = [(noise.getrandbits(5), noise.getrandbits(8)) for _ in range(256)]
    pins = Pins()
    h = SpiHost(pins, sck_div=8, drive=lambda c: free[c // 100 % 256])
    words = prog_j.words + [0] * (32 - len(prog_j.words))
    h.load_program(K, build("i2s_tx.pasm").words)
    h.configure(K, build("i2s_tx.pasm").config)
    h.set_ring(K, "tx", 0, 64)
    h.tx_push(K, [0xA5A50000 + 0x1357 * i for i in range(24)])
    h.start(1 << K)
    h.load_program(J, words)              # while K plays
    h.configure(J, prog_j.config)
    h.set_ring(J, "tx", 64, 64)
    h.tx_push(J, data_j)
    h.start(1 << J)
    for i in range(12):
        h.tx_push(K, [0x5A000000 + 0x10101 * i, 0xC3C30000 + i])
        h.tx_push(J, [data_j[i]])
    h.halt(1 << J)
    h.exec(J, exec_j)
    h.load_program(J, words[::-1])
    h.restart(1 << J)
    words = prog_j2.words + [0] * (32 - len(prog_j2.words))
    h.load_program(J, words)
    h.configure(J, prog_j2.config)
    h.halt(1 << K)                        # K gets a fast program too, the same in both runs
    h.load_program(K, assemble(DRAIN.format(pin=0)).words)
    h.configure(K, assemble(DRAIN.format(pin=0)).config)
    h.restart(1 << K)
    for i in range(4):                    # both rings fill while the engines are stopped, then both run
        for w in range(48):
            h.tx_push(J, [data_j[w % 16] + i])
            h.tx_push(K, [0x3C000000 + 0x501 * w + i])
        h.start(3)
        h.idle(1500 + 7 * i)
        h.halt(3)
    return pins.log


K = int(sys.argv[1])
rnd = random.Random(1)
a = session(K, build("uart_tx.pasm", PIN=5), [rnd.getrandbits(32) for _ in range(16)], build("uart_tx.pasm", PIN=5).words[0], assemble(DRAIN.format(pin=5)))
b = session(K, build("pwm_servo.pasm", PIN=6), [rnd.getrandbits(32) for _ in range(16)], 0, build("pwm_servo.pasm", PIN=6))
assert len(a) == len(b) and all((x[0] ^ y[0]) & ~0x20 == 0 and x[1] == y[1] for x, y in zip(a, b))
Path(sys.argv[2]).write_text("".join(f"{x[0]:x} {y[0]:x} {x[1]:x}\n" for x, y in zip(a, b)))
