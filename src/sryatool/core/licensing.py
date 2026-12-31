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
import json
import os
import platform
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable
from dataclasses import dataclass

from sryatool.core import ed25519_pure

AUTHORIZE_PATH = "/functions/v1/sryatool-authorize"
HTTP_TIMEOUT = 12  # seconds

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


def device_identity(info) -> str:
    """The most stable id available from a read DeviceInfo-like object.

    Prefers a unique id (IMEI, or a serial in ``extra``); otherwise falls back to
    a composite of brand/model/chipset/storage, which still distinguishes most
    phones at the bench. Returns "" when nothing is known yet.
    """
    imei = getattr(info, "imei", None)
    if imei:
        return str(imei)
    extra = getattr(info, "extra", None) or {}
    serial = extra.get("serial") or extra.get("serial_no") or extra.get("sn")
    if serial:
        return str(serial)
    parts = [str(getattr(info, attr, "") or "")
             for attr in ("brand", "model", "chipset", "storage")]
    return ":".join(part for part in parts if part)


def device_fingerprint_for(platform_code: str, info) -> str:
    """Convenience: the voucher device binding for a read DeviceInfo."""
    return device_fingerprint(platform_code, device_identity(info))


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


def _http_post(url: str, payload: dict, headers: dict | None = None,
               timeout: float = HTTP_TIMEOUT) -> dict:
    """POST JSON and return the parsed JSON body (including a 4xx error body)."""
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=data, method="POST")
    request.add_header("Content-Type", "application/json")
    for name, value in (headers or {}).items():
        request.add_header(name, value)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:            # 402/403/500 carry an error body
        try:
            return json.loads(exc.read().decode("utf-8"))
        except Exception:
            raise LicenseError("server_error", f"HTTP {exc.code}")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise LicenseError("server_unreachable", str(exc) or type(exc).__name__)
    except ValueError as exc:                        # bad JSON
        raise LicenseError("server_error", f"bad response: {exc}")


class LicenseClient:
    """Asks the server to authorize one operation and verifies the voucher.

    ``transport(url, payload) -> dict`` is injectable so the licensing flow is
    testable without a network. The default transport is a plain HTTPS POST that
    sends the project's anon key (public) as the Supabase gateway ``apikey``.
    """

    def __init__(self, server_url: str, license_id: str, *, machine: str | None = None,
                 anon_key: str = "", public_key: bytes | None = None,
                 transport: Callable[[str, dict], dict] | None = None,
                 now: Callable[[], int] | None = None):
        self.server_url = server_url.rstrip("/")
        self.license_id = license_id
        self.machine = machine or machine_id()
        self._anon = anon_key
        self._public_key = public_key
        self._transport = transport or self._default_transport
        self._now = now or (lambda: int(time.time()))

    def _default_transport(self, url: str, payload: dict) -> dict:
        headers = {}
        if self._anon:
            headers["apikey"] = self._anon
            headers["Authorization"] = f"Bearer {self._anon}"
        return _http_post(url, payload, headers)

    def authorize(self, op: str, device: str | None) -> Voucher:
        """Return a verified Voucher that authorizes ``op`` here/now, or raise.

        Raises ``LicenseError`` when the server refuses (no credits, expired
        license, machine limit, ...), is unreachable, or the voucher does not
        verify — so a gated operation never proceeds without real authorization.
        """
        request = {"license": self.license_id, "machine": self.machine,
                   "device": device or "", "op": op}
        response = self._transport(self.server_url + AUTHORIZE_PATH, request)
        if not isinstance(response, dict):
            raise LicenseError("server_error", "unexpected response")
        if response.get("error"):
            raise LicenseError(str(response.get("reason") or response.get("error")),
                               f"server refused: {response.get('reason') or response.get('error')}")
        return verify_voucher(
            response, operation=op, machine=self.machine,
            device=(device or None), now=self._now(), public_key=self._public_key)
