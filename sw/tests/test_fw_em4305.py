"""Blind round: EM4305 reader, run with the corrected judge (tests-corrected) on sw/firmware/em4305_rw.pasm
(docs/process/blind-round). The sealed judge fails this submission by design (results.md, the EM4305 section):
its sigrok window starts too early, and the corrected judge only moves that window. Slow: about 4.5 M model clocks."""
import pytest

from blind_judges import check_blind


@pytest.mark.slow
def test_em4305_blind_judge_corrected(request, tmp_path):
    check_blind(request, tmp_path, "em4305", {"em4305.pasm": "em4305_rw.pasm"}, clocks=4522586, corrected=True)
