"""Blind round: DSI (Tridonic) lighting frames, the published judge on sw/firmware/dsi_tx.pasm (docs/process/blind-round).
Slow: about 5 M model clocks."""
import pytest

from blind_judges import check_blind


@pytest.mark.slow
def test_dsi_blind_judge(request, tmp_path):
    check_blind(request, tmp_path, "dsi", {"dsi.pasm": "dsi_tx.pasm"}, clocks=4971970)
