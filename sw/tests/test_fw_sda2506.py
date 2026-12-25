"""Blind round: SDA 2506 EEPROM host, the published judge on sw/firmware/sda2506_host.pasm (docs/process/blind-round)."""
from blind_judges import check_blind


def test_sda2506_blind_judge(request, tmp_path):
    check_blind(request, tmp_path, "sda2506", {"sda2506.pasm": "sda2506_host.pasm"}, clocks=1949388)
