"""Blind round: 1-Wire master, the published judges of DS2433 (ds243x) and DS2408 (ds2408) on the same program,
sw/firmware/onewire_master.pasm. The two blind submissions published identical programs (docs/process/blind-round)."""
import pytest

from blind_judges import check_blind


def test_ds2433_blind_judge(request, tmp_path):
    check_blind(request, tmp_path, "ds243x", {"onewire.pasm": "onewire_master.pasm"}, clocks=2615398)


def test_ds2408_blind_judge(request, tmp_path):
    check_blind(request, tmp_path, "ds2408", {"onewire.pasm": "onewire_master.pasm"}, clocks=1414752)
