"""Tests for the authorized-model auth advisor (pure Python, no device)."""
from types import SimpleNamespace

from sryatool.core.auth_advisor import (
    auth_mode_for_soc, requirement_for, requirement_for_profile)


def test_every_requirement_keeps_identity_read_only():
    for mode in ("brom_exploit", "preloader_emi", "da_v6_auth", "signed_fdl",
                 "firehose_no_auth", "firehose_vip_auth", "odin_signed", "anything"):
        assert requirement_for(mode).identity_readonly is True


def test_locked_modes_need_an_official_signed_artifact():
    for mode in ("da_v6_auth", "signed_fdl", "firehose_vip_auth", "odin_signed"):
        req = requirement_for(mode)
        assert req.needs_official_artifact is True
        assert req.can_proceed(has_official_artifact=False) is False   # fail-closed
        assert req.can_proceed(has_official_artifact=True) is True


def test_open_brom_needs_no_extra_artifact():
    req = requirement_for("brom_exploit")
    assert req.needs_official_artifact is False
    assert req.can_proceed(False) is True


def test_unknown_mode_is_fail_closed():
    req = requirement_for("some_future_mode")
    assert req.needs_official_artifact is True
    assert req.can_proceed(False) is False
    assert req.identity_readonly is True


def test_requirement_mentions_no_bypass_only_official_files():
    # The locked-mode guidance must point to official signed files, never a bypass.
    for mode in ("da_v6_auth", "firehose_vip_auth"):
        en = requirement_for(mode).summary("en").lower()
        assert "not bypass" in en or "not bypassed" in en
        assert "official" in requirement_for(mode).artifact("en").lower() or \
               "signed" in requirement_for(mode).artifact("en").lower()


def test_samsung_profile_requires_signed_odin():
    samsung = SimpleNamespace(platform="samsung", brand="Samsung",
                              security=SimpleNamespace(auth_mode="odin_signed"))
    assert requirement_for_profile(samsung).auth_mode == "odin_signed"


def test_mtk_profile_uses_its_auth_mode():
    mtk = SimpleNamespace(platform="mtk", brand="Xiaomi",
                          security=SimpleNamespace(auth_mode="da_v6_auth"))
    assert requirement_for_profile(mtk).auth_mode == "da_v6_auth"


def test_new_socs_are_recognised_and_routed():
    for soc in ("T616", "T620", "T760", "T820"):
        assert auth_mode_for_soc(soc) == "signed_fdl"
    for soc in ("SM4375", "SM6375", "SM7325"):
        assert auth_mode_for_soc(soc) == "firehose_vip_auth"
    assert auth_mode_for_soc("sm6375") == "firehose_vip_auth"   # case-insensitive
    assert auth_mode_for_soc(None) is None
    assert auth_mode_for_soc("MT6765") is None                  # not in the new set
