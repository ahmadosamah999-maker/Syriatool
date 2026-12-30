"""Client-side licensing: verify a server-signed operation voucher.

The business model gates sensitive operations (FRP reset, bootloader unlock, ...)
behind a server. Before such an operation runs, the app asks the licensing
server for a **voucher**: a short-lived authorization, bound to this PC and the
target phone, that the server signs with its Ed25519 private key. The app holds
only the matching **public key** and verifies the signature here with the
project's own ``ed25519_pure`` (no new dependency). A cracked client cannot forge
a voucher, and nothing runs without a fresh, valid one — so the gate cannot be
patched out offline.

The canonical signed message is a fixed, pipe-delimited string so the Python
client and the Deno/TypeScript edge function produce byte-identical input:

    v | license | machine | device | op | issued | expires | nonce

None of the token fields may contain ``|`` (the server emits only safe tokens:
ids, hex, integers).
"""

from __future__ import annotations

import base64
import hashlib
import os
import platform
import uuid
from dataclasses import dataclass

from sryatool.core import ed25519_pure

VOUCHER_VERSION = 1
CLOCK_SKEW = 60          # seconds of tolerance on issued/expires
_SEP = "|"

# The server's Ed25519 public key (32 bytes), hex. Provided at release time via
# the SRYATOOL_LICENSE_PUBKEY environment variable, or by filling this constant in
# the build. Empty and unset means "fail closed": every voucher is rejected.
# The matching private seed lives only in the server's secret, never in the app.
PUBLIC_KEY_HEX = ""


class LicenseError(Exception):
    """A voucher is missing, malformed, unsigned by us, expired, or mismatched.

    ``reason`` is a stable machine code (for logs/analytics); ``str`` is a short
    English message. Nothing device-touching may proceed when this is raised.
    """

    def __init__(self, reason: str, message: str = ""):
        super().__init__(message or reason)
        self.reason = reason


@dataclass(frozen=True)
class Voucher:
    license: str
    machine: str
    device: str
    op: str
    issued: int
    expires: int
    nonce: str
    version: int = VOUCHER_VERSION

    def canonical(self) -> bytes:
        """The exact bytes the server signed."""
        parts = (self.version, self.license, self.machine, self.device,
                 self.op, self.issued, self.expires, self.nonce)
        for token in (self.license, self.machine, self.device, self.op, self.nonce):
            if _SEP in str(token):
                raise LicenseError("bad_token", "a voucher field contains a separator")
        return _SEP.join(str(part) for part in parts).encode("utf-8")


def machine_id() -> str:
    """A stable, non-identifying id for this PC, to bind a license to one machine.

    Derived from the host name and the primary MAC, hashed; never sent in clear.
    """
    raw = f"{platform.node()}:{uuid.getnode():012x}".encode("utf-8", "replace")
    return hashlib.sha256(raw).hexdigest()[:32]


def device_fingerprint(platform_code: str, identity: str) -> str:
    """Bind a voucher to one phone: a hash of its platform + serial/soc/imei.

    ``identity`` is whatever uniquely and stably names the connected phone that
    is available in the current mode (serial, soc+storage, ...). It is hashed so
    no raw identifier travels in the voucher.
    """
    raw = f"{platform_code}:{identity}".encode("utf-8", "replace")
    return hashlib.sha256(raw).hexdigest()[:32]


def _public_key(public_key: bytes | None) -> bytes:
    if public_key is not None:
        return public_key
    hex_key = PUBLIC_KEY_HEX or os.environ.get("SRYATOOL_LICENSE_PUBKEY", "")
    if not hex_key:
        raise LicenseError("no_trust_anchor", "no licensing public key is configured")
    try:
        key = bytes.fromhex(hex_key)
    except ValueError as exc:
        raise LicenseError("bad_trust_anchor", str(exc))
    if len(key) != 32:
        raise LicenseError("bad_trust_anchor", "public key must be 32 bytes")
    return key


def parse_voucher(signed: dict) -> tuple[Voucher, bytes]:
    """Split a signed voucher dict into its payload and raw signature bytes."""
    if not isinstance(signed, dict):
        raise LicenseError("malformed", "voucher must be an object")
    try:
        voucher = Voucher(
            license=str(signed["license"]),
            machine=str(signed["machine"]),
            device=str(signed["device"]),
            op=str(signed["op"]),
            issued=int(signed["issued"]),
            expires=int(signed["expires"]),
            nonce=str(signed["nonce"]),
            version=int(signed.get("v", signed.get("version", VOUCHER_VERSION))),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise LicenseError("malformed", f"voucher field: {exc}")
    sig_b64 = signed.get("sig")
    if not isinstance(sig_b64, str):
        raise LicenseError("malformed", "missing signature")
    try:
        signature = base64.b64decode(sig_b64, validate=True)
    except (ValueError, base64.binascii.Error) as exc:
        raise LicenseError("malformed", f"signature: {exc}")
    if len(signature) != 64:
        raise LicenseError("malformed", "signature must be 64 bytes")
    return voucher, signature


def verify_voucher(
    signed: dict,
    *,
    operation: str,
    machine: str,
    device: str | None,
    now: int,
    public_key: bytes | None = None,
) -> Voucher:
    """Return the Voucher if it authorizes ``operation`` here and now, else raise.

    Checks, in order: version, signature (server-minted), operation match, machine
    binding, device binding (when ``device`` is given), and the validity window.
    """
    key = _public_key(public_key)
    voucher, signature = parse_voucher(signed)
    if voucher.version != VOUCHER_VERSION:
        raise LicenseError("version", f"unsupported voucher version {voucher.version}")
    if not ed25519_pure.verify(voucher.canonical(), signature, key):
        raise LicenseError("bad_signature", "voucher is not signed by the server")
    if voucher.op != operation:
        raise LicenseError("wrong_operation",
                           f"voucher is for {voucher.op!r}, not {operation!r}")
    if voucher.machine != machine:
        raise LicenseError("wrong_machine", "voucher was issued for another PC")
    if device is not None and voucher.device != device:
        raise LicenseError("wrong_device", "voucher was issued for another phone")
    if now < voucher.issued - CLOCK_SKEW:
        raise LicenseError("not_yet_valid", "voucher start time is in the future")
    if now > voucher.expires + CLOCK_SKEW:
        raise LicenseError("expired", "voucher has expired; request a new one")
    return voucher
