"""Blind round: AC'97 link, the published judge on sw/firmware/ac97_link.pasm (engine 0) and ac97_capture.pasm (engine 1)
(docs/process/blind-round). Written blind; the submission cites no specification."""
from blind_judges import check_blind


def test_ac97_blind_judge(request, tmp_path):
    check_blind(request, tmp_path, "ac97",
                {"link.pasm": "ac97_link.pasm", "capture.pasm": "ac97_capture.pasm"}, clocks=65540)
