"""Blind round: seven-segment display driver, the published judge on sw/firmware/seg7_drive.pasm (docs/process/blind-round)."""
from blind_judges import check_blind


def test_seven_segment_blind_judge(request, tmp_path):
    check_blind(request, tmp_path, "seven_segment", {"seg.pasm": "seg7_drive.pasm"}, clocks=39340)
