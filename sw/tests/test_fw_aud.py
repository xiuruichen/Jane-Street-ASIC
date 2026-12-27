"""Blind round: AUD branch trace, the published judge on sw/firmware/aud_trace.pasm (engine 0) and aud_feed.pasm
(engine 1) (docs/process/blind-round)."""
from blind_judges import check_blind


def test_aud_blind_judge(request, tmp_path):
    check_blind(request, tmp_path, "aud", {"trace.pasm": "aud_trace.pasm", "feed.pasm": "aud_feed.pasm"}, clocks=36644)
