"""Tests for client-side voucher verification (no Qt, no network)."""

import base64

import pytest

from sryatool.core import ed25519_pure
from types import SimpleNamespace

from sryatool.core.licensing import (
    CLOCK_SKEW,
    LicenseClient,
    LicenseError,
    Voucher,
    device_fingerprint,
    device_fingerprint_for,
    device_identity,
    machine_id,
    verify_voucher,
)

# A test server key pair. generate_keypair() returns (seed, public_key).
SEED, PUBLIC = ed25519_pure.generate_keypair()
OTHER_SEED, OTHER_PUBLIC = ed25519_pure.generate_keypair()

MACHINE = "pc-abc123"
DEVICE = "dev-xyz789"
OP = "mtk_erase_frp"
NOW = 1_700_000_000


def _sign(voucher: Voucher, seed: bytes = SEED) -> dict:
    sig = ed25519_pure.sign(voucher.canonical(), seed)
    return {
        "v": voucher.version, "license": voucher.license, "machine": voucher.machine,
        "device": voucher.device, "op": voucher.op, "issued": voucher.issued,
        "expires": voucher.expires, "nonce": voucher.nonce,
        "sig": base64.b64encode(sig).decode("ascii"),
    }


def _voucher(**over) -> Voucher:
    base = dict(license="L1", machine=MACHINE, device=DEVICE, op=OP,
               issued=NOW - 10, expires=NOW + 300, nonce="deadbeef")
    base.update(over)
    return Voucher(**base)


def test_valid_voucher_is_accepted():
    signed = _sign(_voucher())
    out = verify_voucher(signed, operation=OP, machine=MACHINE, device=DEVICE,
                         now=NOW, public_key=PUBLIC)
    assert out.op == OP and out.license == "L1"


def test_tampered_payload_is_rejected():
    signed = _sign(_voucher())
    signed["op"] = "mtk_unlock_bootloader"  # change op after signing
    with pytest.raises(LicenseError) as exc:
        verify_voucher(signed, operation="mtk_unlock_bootloader", machine=MACHINE,
                       device=DEVICE, now=NOW, public_key=PUBLIC)
    assert exc.value.reason == "bad_signature"


def test_signature_from_another_key_is_rejected():
    signed = _sign(_voucher(), seed=OTHER_SEED)
    with pytest.raises(LicenseError) as exc:
        verify_voucher(signed, operation=OP, machine=MACHINE, device=DEVICE,
                       now=NOW, public_key=PUBLIC)
    assert exc.value.reason == "bad_signature"


def test_wrong_operation_is_rejected():
    signed = _sign(_voucher())
    with pytest.raises(LicenseError) as exc:
        verify_voucher(signed, operation="mtk_fix_logo_hang", machine=MACHINE,
                       device=DEVICE, now=NOW, public_key=PUBLIC)
    assert exc.value.reason == "wrong_operation"


def test_wrong_machine_is_rejected():
    signed = _sign(_voucher())
    with pytest.raises(LicenseError) as exc:
        verify_voucher(signed, operation=OP, machine="other-pc", device=DEVICE,
                       now=NOW, public_key=PUBLIC)
    assert exc.value.reason == "wrong_machine"


def test_wrong_device_is_rejected():
    signed = _sign(_voucher())
    with pytest.raises(LicenseError) as exc:
        verify_voucher(signed, operation=OP, machine=MACHINE, device="other-phone",
                       now=NOW, public_key=PUBLIC)
    assert exc.value.reason == "wrong_device"


def test_expired_voucher_is_rejected():
    signed = _sign(_voucher(issued=NOW - 1000, expires=NOW - 500))
    with pytest.raises(LicenseError) as exc:
        verify_voucher(signed, operation=OP, machine=MACHINE, device=DEVICE,
                       now=NOW, public_key=PUBLIC)
    assert exc.value.reason == "expired"


def test_not_yet_valid_voucher_is_rejected():
    signed = _sign(_voucher(issued=NOW + 500, expires=NOW + 800))
    with pytest.raises(LicenseError) as exc:
        verify_voucher(signed, operation=OP, machine=MACHINE, device=DEVICE,
                       now=NOW, public_key=PUBLIC)
    assert exc.value.reason == "not_yet_valid"


def test_clock_skew_tolerated_at_the_edge():
    signed = _sign(_voucher(issued=NOW - 10, expires=NOW - CLOCK_SKEW + 1))
    out = verify_voucher(signed, operation=OP, machine=MACHINE, device=DEVICE,
                         now=NOW, public_key=PUBLIC)
    assert out.op == OP


def test_device_not_checked_when_none():
    signed = _sign(_voucher())
    out = verify_voucher(signed, operation=OP, machine=MACHINE, device=None,
                         now=NOW, public_key=PUBLIC)
    assert out.device == DEVICE


def test_no_trust_anchor_fails_closed():
    signed = _sign(_voucher())
    with pytest.raises(LicenseError) as exc:  # no public_key and none configured
        verify_voucher(signed, operation=OP, machine=MACHINE, device=DEVICE, now=NOW)
    assert exc.value.reason == "no_trust_anchor"


def test_malformed_voucher_is_rejected():
    with pytest.raises(LicenseError) as exc:
        verify_voucher({"license": "L1"}, operation=OP, machine=MACHINE,
                       device=DEVICE, now=NOW, public_key=PUBLIC)
    assert exc.value.reason == "malformed"


def test_fingerprint_and_machine_id_are_stable_hex():
    a = device_fingerprint("mtk", "SERIAL123")
    b = device_fingerprint("mtk", "SERIAL123")
    assert a == b and len(a) == 32 and int(a, 16) >= 0
    assert len(machine_id()) == 32


def _minting_transport(seed=SEED):
    """A fake server that mints a valid voucher for whatever is requested."""
    def transport(_url, payload):
        voucher = Voucher(license=payload["license"], machine=payload["machine"],
                          device=payload["device"], op=payload["op"],
                          issued=NOW - 5, expires=NOW + 300, nonce="cafebabe")
        return {
            "v": 1, "license": voucher.license, "machine": voucher.machine,
            "device": voucher.device, "op": voucher.op, "issued": voucher.issued,
            "expires": voucher.expires, "nonce": voucher.nonce,
            "sig": base64.b64encode(ed25519_pure.sign(voucher.canonical(), seed)).decode("ascii"),
        }
    return transport


def test_client_authorize_accepts_valid_voucher():
    client = LicenseClient("https://x.supabase.co", "L1", machine=MACHINE,
                           public_key=PUBLIC, transport=_minting_transport(), now=lambda: NOW)
    voucher = client.authorize(OP, DEVICE)
    assert voucher.op == OP and voucher.license == "L1"


def test_client_authorize_raises_on_server_refusal():
    def transport(_url, _payload):
        return {"error": "not_authorized", "reason": "insufficient_credits"}
    client = LicenseClient("https://x.supabase.co", "L1", machine=MACHINE,
                           public_key=PUBLIC, transport=transport)
    with pytest.raises(LicenseError) as exc:
        client.authorize(OP, DEVICE)
    assert exc.value.reason == "insufficient_credits"


def test_client_authorize_rejects_forged_voucher():
    client = LicenseClient("https://x.supabase.co", "L1", machine=MACHINE,
                           public_key=PUBLIC, transport=_minting_transport(seed=OTHER_SEED),
                           now=lambda: NOW)
    with pytest.raises(LicenseError) as exc:
        client.authorize(OP, DEVICE)
    assert exc.value.reason == "bad_signature"


def test_device_identity_prefers_unique_ids():
    assert device_identity(SimpleNamespace(imei="350000000000001")) == "350000000000001"
    assert device_identity(SimpleNamespace(imei=None, extra={"serial": "R58X"})) == "R58X"
    composite = device_identity(SimpleNamespace(
        imei=None, extra={}, brand="Xiaomi", model="Redmi 9A", chipset="MT6765", storage="eMMC"))
    assert composite == "Xiaomi:Redmi 9A:MT6765:eMMC"
    assert device_identity(SimpleNamespace(imei=None, extra={})) == ""


def test_device_fingerprint_for_is_stable_and_distinguishes_phones():
    a = SimpleNamespace(imei="350000000000001", extra={})
    b = SimpleNamespace(imei="350000000000002", extra={})
    fa1 = device_fingerprint_for("mtk", a)
    fa2 = device_fingerprint_for("mtk", a)
    fb = device_fingerprint_for("mtk", b)
    assert fa1 == fa2 and len(fa1) == 32
    assert fa1 != fb  # different phones -> different binding
    assert fa1 == device_fingerprint("mtk", "350000000000001")
