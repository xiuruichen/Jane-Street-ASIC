# Outsider held-out challenge

A held-out test is only worth something if anyone can check that (a) the chip was fixed before the questions were asked, (b) the questions were chosen by someone else and could not be changed after the fact, and (c) the answers needed no hardware change. This kit makes all three checkable from a public clone with standard tools. Nothing in it depends on us being trusted.

The claim it supports: **a protocol we have never seen runs as firmware on the frozen chip design, with an independent oracle, with the RTL and the physical design byte-identical to the submitted ones.**

The page to send to a challenger is [`outsider-request.md`](outsider-request.md). Tools are in [`scripts/challenge/`](../../scripts/challenge/), unit-tested in [`sw/tests/test_challenge_tools.py`](../../sw/tests/test_challenge_tools.py). A full rehearsal is recorded in [`challenge-dry-run/`](challenge-dry-run/) and [`challenge-dry-run.md`](challenge-dry-run.md).

## Protocol

**1. Seal at freeze (before any pick).**
- Tag the frozen commit (`rtl-freeze`).
- `python scripts/challenge/seal_gds.py seal --gds <submitted .gds> --info info.yaml --tag rtl-freeze --out seal.json` writes a manifest with the SHA-256 of the exact GDS and `info.yaml`, a hash of the GDS content without its date stamps (so that a rebuild of the same design still matches), the git commit and tag, and the git tree hashes of `rtl/` and `src/`.
- Publish `seal.json`, its SHA-256 and the GDS SHA-256 in a **public GitHub release** on the tag. GitHub's release timestamp is the public time. Anyone can check a downloaded GDS with `seal_gds.py verify seal.json --gds <file> --info info.yaml`.
- Optional extra timestamp: `ots stamp seal.json` (the `opentimestamps-client` pip package; no account needed) makes `seal.json.ots`, anchored in Bitcoin after a few hours (`ots upgrade`, then `ots verify`). We tried it in the dry run: stamping worked against the public calendars with no account. The proof stays pending until the Bitcoin block confirms, so do it early.

**2. An outsider names protocols we have never seen.** The challenger is not on the team. The pick can be one protocol or several. We do not suggest, narrow or reword it. A pick that already has firmware in `sw/firmware/` is declared as such and does not count.

**3. Commit, then reveal.**
- The challenger writes the pick and a random nonce, and publishes **only the commit**: `python scripts/challenge/commit_pick.py --pick "<text>"` prints `SHA-256("lyrebird-pick-v1|" + nonce + "|" + pick)`. They post the 64-hex commit as a comment on a public GitHub issue (comment time is the commit time) and keep `reveal.json` (pick and nonce) private.
- The nonce stops anyone, including us, from guessing a short pick by hashing candidate names.
- When ready they post the reveal (pick and nonce). Anyone checks it with `verify_pick.py --commit <hex> --pick "<text>" --nonce <hex>`.
- The commit is public before the reveal, so the pick cannot be changed to suit what we already had. The reveal time starts our clock.

**4. We write firmware and tests only.**
- New `.pasm` firmware, a test against an independent oracle (a third-party decoder such as sigrok, scapy, `crcmod`, or, when none exists, a decoder written from the published spec that shares no code with the firmware, and labelled as such), and docs.
- Every commit is pushed publicly as it is made, so git commit times form the timeline.
- **No RTL change is possible, and that is the proof:** `scripts/challenge/verify_no_rtl_change.sh rtl-freeze <solution-ref>` checks that `rtl/`, `src/` and `info.yaml` have the same git hashes at the tag and at **every** solution commit (so an edit that is later reverted still fails), and that `git diff` is empty. It lists what the solution did change. If the pick needs an ISA feature the chip lacks, we say so; a failure reported honestly is a result.

**5. Report the time.** From the reveal comment to the first commit whose test passes with the independent oracle, in git and GitHub timestamps. We also report anything that failed on the way, the number of instructions, and which oracle checked it.

## What this does and does not prove

- It proves the *design was fixed first* (seal), the *pick was not adapted* (commit-reveal) and *firmware was enough* (hash check on `rtl/`, `src/`, `info.yaml`).
- It does not prove the GDS corresponds to the RTL: that is the gate-level and LVS story in the write-up. The seal ties the GDS hash to the commit, nothing more.
- Every solution runs on the golden model, on the RTL and on the gate-level netlist of the submitted layout. The gate-level run replays the recorded pins with zero delay; timing is covered by static timing analysis and by a simulation of three programs with the extracted delays (`test/sdf`).
- A weak or tiny pick says little about flexibility. We publish the pick, the oracle and the instruction count so a reader can weigh it.
- The challenger can be anyone with a GitHub account, including a rival team. That is the point.

## Tools

| Tool | Purpose |
|---|---|
| `seal_gds.py seal` / `verify` | hash GDS and `info.yaml`, record commit, tag and `rtl/`/`src/` tree hashes; check a file against a seal |
| `commit_pick.py` | produce the public commit and a private `reveal.json` |
| `verify_pick.py` | check a reveal against the public commit |
| `verify_no_rtl_change.sh` | prove `rtl/`, `src/`, `info.yaml` unchanged at every commit between the tag and the solution |

Run all unit tests: `cd sw && python -m pytest tests/test_challenge_tools.py -q`.
