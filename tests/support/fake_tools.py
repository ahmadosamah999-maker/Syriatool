"""Stand-ins for mtk, edl, adb and fastboot, to pass as ``run=`` to the real code.

They are strict: a command they do not know exits non-zero, so an operation that starts
to use a new command fails here until that command is simulated too.
"""

from __future__ import annotations

import struct
import subprocess
import zlib
from pathlib import Path

from support.virtual_phone import VirtualPhone

_SECTOR = 512
SERIAL = "SIM0001"


def _done(argv, code: int, out: str = "", err: str = "") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(argv, code, out, err)


def make_gpt(sizes: dict[str, int]) -> bytes:
    """A valid primary GPT, CRCs included, for the app's own parser."""
    count = max(16, len(sizes))
    entries = bytearray(128 * count)
    start = 2048
    for index, (name, size) in enumerate(sizes.items()):
        sectors = size // _SECTOR
        struct.pack_into("<16s16sQQQ72s", entries, index * 128, b"t" * 16, b"u" * 16,
                         start, start + sectors - 1, 0, name.encode("utf-16-le"))
        start += sectors
    header = bytearray(92)
    struct.pack_into("<8sII", header, 0, b"EFI PART", 0x10000, 92)
    struct.pack_into("<QQ", header, 24, 1, start + 2048)
    struct.pack_into("<QIII", header, 72, 2, count, 128, zlib.crc32(entries))
    struct.pack_into("<I", header, 16, zlib.crc32(header))
    return bytes(_SECTOR) + bytes(header).ljust(_SECTOR, b"\0") + bytes(entries)


class FakeMtk:
    def __init__(self, phone: VirtualPhone):
        self.phone = phone

    def __call__(self, argv, **_kwargs):
        phone, args = self.phone, list(argv[1:])
        # No "CPU:" line: the name must then come from the app's own chip table.
        log = f"HW code: {phone.identity['hwcode']}\n"
        ok = True
        match args:
            case ["gpt", folder]:
                Path(folder, "gpt_main.bin").write_bytes(make_gpt(phone.sizes))
            case ["r", name, target]:
                Path(target).write_bytes(phone.dump(name))
            case ["r", name, target, "--offset", offset, "--length", length]:
                Path(target).write_bytes(phone.dump(name, int(offset, 0), int(length, 0)))
            case ["w", name, image]:
                ok = phone.write(name, Path(image).read_bytes())
            case ["e", name]:
                ok = phone.erase(name)
            case ["da", "seccfg", "unlock" | "lock"] | ["reset"]:
                ok = phone.command(*args)
            case _:
                return _done(argv, 2, f"unknown mtk command: {args}")
        return _done(argv, 0 if ok else 1, log if ok else log + "DA error")


class FakeEdl:
    def __init__(self, phone: VirtualPhone):
        self.phone = phone

    def __call__(self, argv, **_kwargs):
        phone, args = self.phone, list(argv[1:])
        sahara = (f"HWID: 0x{phone.identity['hwid']}00000000\n"
                  f"PK_HASH: 0x{phone.identity['pk_hash']}\n")
        if args == ["printgpt"]:
            return _done(argv, 1, sahara + "Loader needed\n")
        if args[0] != "--loader" or phone.identity["hwid"] not in Path(args[1]).name:
            return _done(argv, 1, sahara + "the phone rejected this Firehose\n")
        lun, rest = 0, []
        for word in args[2:]:
            if word.startswith("--lun="):
                lun = int(word.removeprefix("--lun="))
            elif not word.startswith("--memory="):
                rest.append(word)
        if rest != ["printgpt"] and len(rest) > 1 and lun != self._lun(rest[1]):
            return _done(argv, 1, f"no partition {rest[1]} in lun {lun}")
        ok = True
        match rest:
            case ["printgpt"]:
                return _done(argv, 0, sahara + self._table())
            case ["r", name, target]:
                Path(target).write_bytes(phone.dump(name))
            case ["w", name, image]:
                ok = phone.write(name, Path(image).read_bytes())
            case ["e", name]:
                ok = phone.erase(name)
            case _:
                return _done(argv, 2, f"unknown edl command: {rest}")
        return _done(argv, 0 if ok else 1, "" if ok else "Firehose error")

    def _lun(self, name: str) -> int:
        return 4 if name in self.phone.identity["lun4"] else 0

    def _table(self) -> str:
        lines, start = ["Memory: UFS"], 0x100000
        for lun in (0, 4):
            lines.append(f"Lun {lun}:")
            for name, size in self.phone.sizes.items():
                if self._lun(name) == lun:
                    lines.append(f"{name}: Offset {start:#018x}, Length {size:#018x}, Flags 0x0")
                    start += size
        return "\n".join(lines) + "\n"


class FakeAdb:
    PROPS = {
        "ro.product.brand": "Simulated", "ro.product.model": "SIM-1",
        "ro.build.version.release": "14", "ro.soc.model": "MT6765",
        "ro.boot.flash.locked": "1",
    }

    def __init__(self, phone: VirtualPhone):
        self.phone = phone

    def __call__(self, argv, **_kwargs):
        args = list(argv[1:])
        if args[:2] == ["-s", SERIAL]:
            args = args[2:]
        match args:
            case ["devices"]:
                return _done(argv, 0, f"List of devices attached\n{SERIAL}\tdevice\n\n")
            case ["get-state"]:
                return _done(argv, 0, "device\n")
            case ["shell", "getprop"]:
                return _done(argv, 0, "".join(f"[{k}]: [{v}]\n" for k, v in self.PROPS.items()))
            case ["shell", "dumpsys", "battery"]:
                return _done(argv, 0, "  level: 77\n")
            case (["reboot", *_] | ["shell", "settings", "put", *_]
                  | ["shell", "content", "insert", *_] | ["shell", "am", "start", *_]
                  | ["shell", "rm", "-rf", "/sdcard/*"]):
                ok = self.phone.command(*args)
                return _done(argv, 0 if ok else 1, "", "" if ok else "permission denied")
        return _done(argv, 2, "", f"unknown adb command: {args}")


class FakeFastboot:
    def __init__(self, phone: VirtualPhone):
        self.phone = phone

    def __call__(self, argv, **_kwargs):
        phone, args = self.phone, list(argv[1:])
        if args[:2] == ["-s", SERIAL]:
            args = args[2:]
        match args:
            case ["devices"]:
                return _done(argv, 0, f"{SERIAL}\tfastboot\n")
            case ["getvar", "all"]:
                if phone.fault == "tool_error":
                    return _done(argv, 1, "", "FAILED (remote: 'unknown variable')")
                return _done(argv, 0, "", "(bootloader) product: SIM-1\nFinished.\n")
            case ["erase", name]:
                ok = phone.erase(name)
            case ["flashing", "unlock" | "lock"] | ["reboot", *_]:
                ok = phone.command(*args)
            case _:
                return _done(argv, 2, "", f"unknown fastboot command: {args}")
        return _done(argv, 0 if ok else 1, "", "OKAY" if ok else "FAILED (remote: 'denied')")
