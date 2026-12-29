"""Turns what an engine reports into what a technician can act on.

Every failure is shown as a title with its code, then what to do. The engine's own words,
such as a command or a program's output, only go to the support report.
"""

import re
from collections.abc import Callable

from sryatool.ui.strings import _STRINGS, tr

_trace: Callable[[str], None] = lambda text: None

# The first that matches wins; group 1, if there is one, is added to the title.
_RULES = [(re.compile(pattern, re.IGNORECASE), key) for pattern, key in (
    (r"No space left|WinError 112", "err_disk"),
    (r"file not found, pick it again in the settings: .*?([^\\/]+)$", "err_file_gone"),
    (r"WinError 2\b|No such file or directory", "err_tool_missing"),
    (r"WinError (?:5|32)\b|Permission denied|Access is denied", "err_access"),
    (r"DAA_SIG_VERIFY|SLA_\w*(?:FAIL|ERROR)", "err_mtk_protected"),
    (r"bootloader file does not match|Init EXT RAM failed|\(431\)|Sending emi data|DRAM config needed|Uploading stage 2|Error on sending emi", "err_da_mismatch"),
    (r"no backend available", "err_mtk_usb"),
    (r"^mtk \w+ did not finish", "err_mtk_wait"),
    (r"^mtk \w+ exited with", "err_mtk_lost"),
    (r"partition table|GPT|mtk saved no", "err_mtk_table"),
    (r"short read of (\S+):|returned no dump", "err_read_short"),
    (r"no partition named (\S+)|no such partition", "err_no_partition"),
    (r"verification failed: (\S+)|could not be verified|still holds data", "err_verify"),
    (r"(\S+): (?:the scatter says|image .*is larger)", "err_firmware"),
    (r"(\S+): (?:no image|image |missing image|partition size unknown|Android sparse)",
     "err_image"),
    (r"^spd_dump:", "err_spd_lost"),
    (r"(?:not allowed for|protected partition): (.*)", "err_protected"),
    (r"must be erased together", "err_together"),
    (r"not in the scatter|more than once in the scatter|nothing to do|not downloadable",
     "err_selection"),
    (r"disconnected", "err_mtk_lost"),
    (r"no answer within|timed out", "status_timeout"),
    (r"command not allowed: (.*)", "err_command"),
    (r"unsupported characters", "err_input"),
    (r"^(?:adb|fastboot) .*?: (?:error: )?(.*)", "err_refused"),
    (r"line (\d+) column", "err_json"),
)]
# Texts that say what happened to the phone; the reason after them is explained too.
_KEEP = ("flash_crashed", "flash_not_started", "backup_failed", "list_failed")
_STEP = re.compile(r"^(backup of|writing|erasing) (\S+) failed(?: \(.*?\))?: ", re.DOTALL)
_STEPS = {"backup of": "step_backup", "writing": "step_write", "erasing": "step_erase"}


def set_trace(write: Callable[[str], None]) -> None:
    """Where the engine's own words go."""
    global _trace
    _trace = write


def note(details: str) -> None:
    """Keep the engine's own words for the support report."""
    _trace(f"(details) {details}")


def with_detail(text: str, detail: str) -> str:
    """Add ``detail`` to the title, before the line that says what to do."""
    title, newline, action = text.partition("\n")
    return f"{title} ({detail}){newline}{action}" if detail else text


def has_code(text: str) -> bool:
    """True for a text that was already explained."""
    return re.search(r"\[E\d{3}\]", text) is not None


def _is_ours(raw: str) -> bool:
    """True for the program's own sentences, such as "wrong firmware"."""
    for texts in _STRINGS.values():
        for text in texts:
            start = text.partition("{")[0].rstrip(".")
            if len(start) >= 12 and start in raw:
                return True
    return False


def explain(raw: str) -> str:
    """The text to show for the failure ``raw``; it can have a second line."""
    raw = raw.strip()
    for key in _KEEP:
        head, found, rest = raw.partition(f"{tr(key)}: ")
        if found and not head:
            return f"{tr(key)}\n{explain(rest)}"
    step = _STEP.match(raw)
    if step:
        title = tr(_STEPS[step.group(1)]).format(name=step.group(2))
        return f"{title}\n{explain(raw[step.end():])}"
    if has_code(raw):
        return raw
    for pattern, key in _RULES:
        found = pattern.search(raw)
        if found:
            note(raw)
            groups = [group for group in found.groups() if group]
            detail = groups[0].splitlines()[0].strip()[:90] if groups else ""
            return with_detail(tr(key), detail)
    if _is_ours(raw):
        return raw
    note(raw)
    return tr("err_unknown")
