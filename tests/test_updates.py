import io
import json
import urllib.error

import pytest

from sryatool.core.updates import UpdateError, check_latest, fetch_latest


def test_a_newer_release_is_offered_with_its_link():
    info = check_latest("0.1.0", lambda: ("v0.2.0", "https://x/releases/v0.2.0"))
    assert info.status == "available" and info.latest == "0.2.0"
    assert info.url == "https://x/releases/v0.2.0" and info.current == "0.1.0"


@pytest.mark.parametrize("current", ["0.2.0", "0.3.0", "1.0.0"])
def test_the_same_or_an_older_release_is_up_to_date(current):
    info = check_latest(current, lambda: ("v0.2.0", "u"))
    assert info.status == "current" and info.url is None


@pytest.mark.parametrize("reason", ["no_release", "offline", "error"])
def test_each_kind_of_failure_keeps_its_own_reason(reason):
    def fetch():
        raise UpdateError(reason)
    assert check_latest("0.1.0", fetch).status == reason


def test_a_tag_that_is_not_a_version_is_an_error():
    assert check_latest("0.1.0", lambda: ("nightly", "u")).status == "error"


def test_fetch_reads_the_tag_and_url():
    def opener(request, timeout):
        assert request.get_full_url().endswith("/releases/latest")
        assert request.get_header("User-agent") == "Syriatool"
        return io.BytesIO(json.dumps(
            {"tag_name": "v0.2.0", "html_url": "https://x"}).encode())
    assert fetch_latest(opener) == ("v0.2.0", "https://x")


@pytest.mark.parametrize("error, reason", [
    (urllib.error.HTTPError("u", 404, "nf", {}, None), "no_release"),
    (urllib.error.HTTPError("u", 500, "err", {}, None), "error"),
    (urllib.error.URLError("no route"), "offline"),
    (TimeoutError("slow"), "offline")])
def test_fetch_turns_network_trouble_into_a_reason(error, reason):
    def opener(request, timeout):
        raise error
    with pytest.raises(UpdateError) as caught:
        fetch_latest(opener)
    assert caught.value.reason == reason
