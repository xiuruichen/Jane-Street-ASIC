"""Blind round: JTAG shifter, the published judges of MIPS EJTAG (jtag_ejtag) and STM32 two-TAP chain (jtag_stm32) on
the same program, sw/firmware/jtag_shift.pasm (docs/process/blind-round). The two submissions published identical programs."""
from blind_judges import check_blind


def test_ejtag_blind_judge(request, tmp_path):
    check_blind(request, tmp_path, "jtag_ejtag", {"jtag.pasm": "jtag_shift.pasm"}, clocks=156334)


def test_stm32_jtag_blind_judge(request, tmp_path):
    check_blind(request, tmp_path, "jtag_stm32", {"jtag.pasm": "jtag_shift.pasm"}, clocks=120026)
