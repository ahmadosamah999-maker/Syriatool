"""What a technician reads when something fails."""

import re

import pytest

from sryatool.ui import problems
from sryatool.ui.problems import explain
from sryatool.ui.strings import _STRINGS, tr

PS = "Command '['powershell', '-NoProfile', '-Command', '\\n$ErrorAction = 1']' timed out"


@pytest.mark.parametrize("raw, code", [
    ("mtk gpt did not finish in 180 s; reconnect the phone in BROM/Preloader mode", "E410"),
    ("mtk r exited with 1\nPort - Device disconnected", "E411"),
    ("mtk gpt exited with 1\nDAA_SIG_VERIFY_FAILED (0x7024)", "E413"),
    ("could not read the partition table: no GPT header found\nlog", "E412"),
    ("short read of nvram: 5 of 10 bytes\nlog", "E420"),
    ("[WinError 2] The system cannot find the file specified", "E601"),
    ("[WinError 5] Access is denied", "E503"),
    ("spd_dump: usb_send failed", "E302"),
    ("adb reboot: error: device 'S1' not found", "E604"),
    ("erasing is not allowed for: nvram", "E605"),
    ("boot: missing image file boot.img", "E424"),
    ("Expecting ',' delimiter: line 7 column 3 (char 90)", "E504"),
    (PS, "E106"),
    ("mtk gpt exited with 1\\nInit EXT RAM failed. bootloader file does not match (431)", "E415"),
    ("DAXFlash - Uploading stage 2...\\nPort - Device disconnected", "E415"),
    ("Sending emi data ...\\nmtk gpt exited with 1", "E415"),
    ("anything else", "E999"),
])
def test_a_failure_becomes_a_code_and_what_to_do(raw, code):
    text = explain(raw)
    title, action = text.splitlines()
    assert f"[{code}]" in title and action.startswith("الحل: ")
    assert "powershell" not in text and "exited" not in text


def test_what_happened_to_the_phone_is_kept():
    text = explain("writing boot failed (it may be partly written): mtk w exited with 1\nx")
    assert text.startswith(tr("step_write").format(name="boot")) and "E411" in text
    text = explain(f"{tr('flash_crashed')}: boom")
    assert text.startswith(tr("flash_crashed")) and "E999" in text


def test_the_programs_own_sentences_are_not_replaced():
    for own in (tr("status_none"), tr("status_cancelled"), tr("writing_locked"),
                tr("chip_mismatch").format(firmware="MT6765", phone="MT6769")):
        assert explain(own) == own


def test_the_engines_words_go_to_the_support_report(monkeypatch):
    kept = []
    monkeypatch.setattr(problems, "_trace", kept.append)
    explain(PS)
    assert PS in kept[0]


def test_every_code_is_used_once_and_says_what_to_do():
    codes = {}
    for key, texts in _STRINGS.items():
        for text, fix in zip(texts, ("الحل: ", "Fix: "), strict=True):
            found = re.search(r"\[(E\d+)\]", text)
            if found:
                codes.setdefault(found.group(1), set()).add(key)
                assert key == "driver_missing" or text.split("\n")[1].startswith(fix), key
    assert len(codes) > 40 and all(len(keys) == 1 for keys in codes.values())
