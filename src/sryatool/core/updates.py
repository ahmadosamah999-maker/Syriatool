"""Ask GitHub whether a newer Syriatool release exists. No Qt here.

Only a check: it reads the latest release and compares versions, and never downloads
or installs anything. The window opens the release page in the browser for that.
"""

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass

RELEASES_API = (
    "https://api.github.com/repos/ahmadosamah999-maker/Syriatool/releases/latest")
_VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")


@dataclass(frozen=True)
class UpdateInfo:
    """``status``: available, current, no_release, offline or error."""

    status: str
    current: str
    latest: str | None = None  # "0.2.0"
    url: str | None = None  # the release page, when one is newer


class UpdateError(Exception):
    """``reason``: no_release, offline or error."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _version(text: str | None) -> tuple[int, int, int] | None:
    found = _VERSION.search(text or "")
    return tuple(int(part) for part in found.groups()) if found else None


def fetch_latest(urlopen=urllib.request.urlopen, timeout: float = 10) -> tuple[str, str]:
    """(tag, url) of the latest release; raise UpdateError on any problem."""
    request = urllib.request.Request(
        RELEASES_API,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "Syriatool"})
    try:
        with urlopen(request, timeout=timeout) as response:
            data = json.load(response)
    except urllib.error.HTTPError as exc:
        raise UpdateError("no_release" if exc.code == 404 else "error") from exc
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        raise UpdateError("offline") from exc
    except ValueError as exc:  # not JSON
        raise UpdateError("error") from exc
    tag = data.get("tag_name") if isinstance(data, dict) else None
    if not tag:
        raise UpdateError("no_release")
    return str(tag), str(data.get("html_url") or "")


def check_latest(current: str, fetch=fetch_latest) -> UpdateInfo:
    """Compare ``current`` with the latest release; never raises."""
    try:
        tag, url = fetch()
    except UpdateError as exc:
        return UpdateInfo(exc.reason, current)
    except Exception:  # a fetch must not take the check down
        return UpdateInfo("error", current)
    latest, mine = _version(tag), _version(current)
    if latest is None or mine is None:
        return UpdateInfo("error", current)
    text = ".".join(str(part) for part in latest)
    if latest > mine:
        return UpdateInfo("available", current, text, url or None)
    return UpdateInfo("current", current, text)
