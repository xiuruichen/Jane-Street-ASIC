"""Blind round: Arm TPIU trace UART, the published judge on sw/firmware/arm_tpiu_uart.pasm (docs/process/blind-round)."""
from blind_judges import check_blind


def test_arm_tpiu_blind_judge(request, tmp_path):
    check_blind(request, tmp_path, "arm_tpiu", {"uart.pasm": "arm_tpiu_uart.pasm"}, clocks=63056)
