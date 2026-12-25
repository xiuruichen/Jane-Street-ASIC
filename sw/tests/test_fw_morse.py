"""Blind round: the published judge of the Morse keyer, run on sw/firmware/morse_tx.pasm (docs/process/blind-round)."""
from blind_judges import check_blind


def test_morse_blind_judge(request, tmp_path):
    check_blind(request, tmp_path, "morse", {"morse.pasm": "morse_tx.pasm"}, clocks=934918)
