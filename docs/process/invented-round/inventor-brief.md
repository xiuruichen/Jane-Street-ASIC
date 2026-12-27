# Invent a wire protocol and its test

Invent one new communication protocol between two electronic devices, and write a test for it. Somebody else will later build the **device** from your sheet alone, without ever talking to you. Your test plays the **peer** on the other side of the wires and decides whether the device is right.

Your folder holds `limits.md` (what the wires and the device can do), `row.md` (the properties this protocol must have), `wires.py` and `softbench.py` (the bench: read both completely first). You cannot run anything yourself. After each of your turns the organiser runs a checker and sends you its output.

## The protocol
- It must be **new**. It must not be a published protocol, a renamed one, or a published one with small changes. Invent the framing, the coding, the check rule and the rules of the exchange yourself. Do not make it a variant of a well-known bus with other numbers.
- It must have every property in `row.md` and keep within `limits.md`.
- It should be a protocol that an engineer could want: give it a purpose, a name and a few message types or fields that matter. Make it as rich as a real small protocol, not a toy and not a puzzle. The full rules should fit on two pages.

## Files to write
1. **`sheet.md`**, for the person who builds the device. It must be complete and exact, because it is the only thing they get:
   purpose; table of wires (name, kind as in `wires.py`, who drives it, idle level); all times in ticks with minimum, nominal and maximum, and between which edges each is measured; coding, bit and byte order; frame layout; the check rule with a worked example in numbers; what the device does in every case that can occur, errors included; the exact keys and value ranges of the exchange dict; the exact return value of `transact` for every case (plain int, list of int, str or None, or a dict of these); one complete worked exchange.
   State every rule that your test enforces, and enforce no rule that is not stated. Do not describe how the test works, and give no advice on how to build the device.
2. **`judge.py`**, the test, with the interface described in `wires.py`. Import only `wires`, `math`, `zlib`, `collections`, `itertools`, `functools` or `dataclasses`. Every complaint is a short sentence that says which exchange and which rule was broken. Check timing against the limits on the sheet, with 2 ticks of grace. Check what was received, what the device returned, and that nothing extra happened on the wires.
3. **`reference.py`**, a correct device with the interface described in `softbench.py`, with at least six planted faults in `FAULTS`, chosen by `d.fault`. Include, where they apply: a wrong check field, a reply after the deadline, a timing outside the tolerance, a wrong bit or byte order, a last exchange that is left out, an answer to a message that must not be answered, and a wrong return value.

## Rules that every protocol shares
- When the device starts exchanges, it starts exchange k once `transact` is called for it. Give the longest time after which your peer gives up waiting; it must be at least 100,000 ticks, because the device's user is slow.
- When the **peer** starts exchanges or messages, there must be an "out" wire (set `READY` to its name) that the device holds high only while it is ready for the next exchange with all its values loaded. It goes low during the exchange and stays low until the next one is prepared. State on the sheet when it must go low (allow at least 200 ticks after the first edge of the exchange) and that it goes high again only after `transact` was called for the next exchange. The peer starts each exchange with `yield from w.begun(k)` and some time after it. Fields that the device needs in order to answer are in the exchange dict.
- Whatever the peer sends and the device is meant to find out must **not** be in the exchange dict. Take it from `w.rng` in `peers` and keep it in `w.log`.
- If the behaviour has several cases (errors, refusals, message types), make sure that **every** run contains each important case, whatever the random numbers are, for example with a shuffled fixed list. Use 6 to 12 exchanges.
- Use `w.span(min, nominal, max)` for every time of the peer that the sheet gives as a range, and `d.span(...)` for every time of the reference device.
- Outputs of the device may be at any level before its setup is over. From then on they must be at their idle levels.
- The device sees wires 3 ticks late and acts on a grid of 2 ticks. Every tolerance must leave room for that.
- `transact` returns after the exchange is over on the wires. Any pause between exchanges is allowed.
