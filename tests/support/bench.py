"""The app's real backend, engine and maintenance service, wired to a simulated phone."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from sryatool.core.maintenance_service import CancelToken, MaintenanceResult, MaintenanceService
from sryatool.core.pac_extractor import chip_folder_slug, find_local_spd_fdls
from sryatool.core.qcom_loaders import import_firehose_folder
from sryatool.core.types import DeviceMode
from sryatool.detect.monitor import Connected
from sryatool.engines.adb_engine import AdbEngine
from sryatool.engines.fastboot_engine import FastbootEngine
from sryatool.engines.mtk_backend import MtkBackend
from sryatool.engines.mtk_engine import MtkEngine
from sryatool.engines.qcom_backend import QcomBackend
from sryatool.engines.qcom_engine import QcomEngine
from sryatool.engines.spd_backend import SpdBackend
from sryatool.engines.spd_engine import SpdEngine
from support.fake_tools import FakeAdb, FakeEdl, FakeFastboot, FakeMtk
from support.virtual_phone import KIB, MIB, VirtualPhone

PK_HASH = "1bebe3863a6781db4b01086063007334de9e5ca14971c7c4f4358ec9d79cda46"
OTHER_HWID = "deadbee1"  # belongs to no phone; its loader must never be chosen

_DATA = {"cache": 256 * KIB, "userdata": 3 * MIB, "metadata": 256 * KIB, "frp": 128 * KIB}
SIZES = {
    "mtk": {**_DATA, "persistent": 128 * KIB, "boot": 128 * KIB, "nvram": 64 * KIB,
            "nvdata": 64 * KIB, "protect1": 64 * KIB, "protect2": 64 * KIB,
            "nvcfg": 64 * KIB, "proinfo": 64 * KIB, "seccfg": 64 * KIB,
            "preloader": 64 * KIB},
    # spd_dump reports whole megabytes.
    "spd": {name: MIB for name in (
        "cache", "userdata", "metadata", "frp", "persist", "misc", "boot", "splloader",
        "uboot", "fixnv1", "fixnv2", "runtimenv1", "runtimenv2", "prodnv")},
    "qcom": {**_DATA, "config": 128 * KIB, "boot_a": 128 * KIB, "xbl_a": 64 * KIB,
             **{name: 64 * KIB for name in (
                 "modemst1", "modemst2", "fsg", "fsc", "persist", "efs1", "efs2", "efs3",
                 "xbl", "xbl_config", "sbl1", "tz", "rpm", "hyp", "devinfo")}},
    "adb": {},
    "fastboot": {"frp": 128 * KIB, "config": 128 * KIB},
}
# Named in CLAUDE.md as never to be written or erased.
PROTECTED = {
    "mtk": ("preloader", "nvram", "nvdata", "protect1", "protect2", "nvcfg", "proinfo", "seccfg"),
    "spd": ("splloader", "uboot", "fixnv1", "fixnv2", "runtimenv1", "runtimenv2", "prodnv"),
    "qcom": ("modemst1", "modemst2", "fsg", "fsc", "persist", "efs1", "efs2", "efs3",
             "xbl", "xbl_config", "sbl1", "tz", "rpm", "hyp", "devinfo"),
}
# One ordinary chip each, for the tests that are about operations.
TYPICAL = {
    "mtk": {"hwcode": "0x766"},
    "spd": {"chip": "Unisoc T603", "preset": "T603", "fdl": ["0x65000800", "0x9efffe00"]},
    "qcom": {"hwid": "001b80e1"},
    "adb": {},
    "fastboot": {},
}
_MODES = {
    "mtk": DeviceMode.MTK_BROM, "spd": DeviceMode.SPD_DOWNLOAD,
    "qcom": DeviceMode.QUALCOMM_EDL, "adb": DeviceMode.ADB, "fastboot": DeviceMode.FASTBOOT,
}


@dataclass
class Bench:
    platform: str
    phone: VirtualPhone
    backend: Any  # None for adb and fastboot, whose engines run the tool themselves
    engine: Any
    service: MaintenanceService

    def run(self, profile) -> MaintenanceResult:
        """Run a maintenance profile the way the app does."""
        return self.service.run(profile, "", CancelToken(), lambda _line: None,
                                lambda _pct: None, lambda _phase: None, wait_timeout=1)


def make_bench(tmp_path: Path, platform: str, identity: dict | None = None, *,
               writing: bool = True, fault: str | None = None) -> Bench:
    identity = {**TYPICAL[platform], **(identity or {})}
    if platform == "qcom":
        identity = {"pk_hash": PK_HASH, "lun4": ["boot_a", "xbl_a"], **identity}
    phone = VirtualPhone.create(tmp_path / "phone", identity, SIZES[platform], fault)
    work = str(tmp_path / "work")
    backend = None
    if platform == "mtk":
        backend = MtkBackend(["mtk"], work, allow_write=writing, run=FakeMtk(phone))
        engine = MtkEngine(backend)
    elif platform == "qcom":
        backend = QcomBackend(["edl"], work, loaders_dir=_firehose_index(tmp_path, identity),
                              allow_write=writing, run=FakeEdl(phone))
        engine = QcomEngine(backend)
    elif platform == "spd":
        tool = Path(__file__).with_name("fake_spd_dump.py")
        fdl1, fdl2 = _fdl_files(tmp_path, identity["preset"])
        first, second = identity.get("sent", identity["fdl"])
        backend = SpdBackend([sys.executable, str(tool), str(phone.folder)], work,
                             fdl1=fdl1, fdl1_addr=first, fdl2=fdl2, fdl2_addr=second,
                             allow_write=writing)
        engine = SpdEngine(backend)
    elif platform == "adb":
        engine = AdbEngine("adb", run=FakeAdb(phone))
    elif platform == "fastboot":
        engine = FastbootEngine("fastboot", run=FakeFastboot(phone))
    else:
        raise ValueError(f"no simulated phone for platform {platform!r}")
    service = MaintenanceService(SimpleNamespace(**{platform: engine}), poll_interval=0.01)
    service.on_event(Connected(_MODES[platform], 1, 1))
    return Bench(platform, phone, backend, engine, service)


def _firehose_index(tmp_path: Path, identity: dict) -> str:
    """Import two loaders with the app's importer; only one fits this phone."""
    source, target = tmp_path / "firehose", tmp_path / "loaders"
    source.mkdir()
    for hwid in (identity["hwid"], OTHER_HWID):
        body = b"\x7fELF\x02\x01\x01" + hwid.encode() + bytes(4096)
        (source / f"{hwid}_{PK_HASH[:32]}_fhprg_ufs.elf").write_bytes(body)
    result = import_firehose_folder(str(source), str(target))
    assert len(result.added) == 2, result
    return str(target)


def _fdl_files(tmp_path: Path, preset: str) -> tuple[str, str]:
    """Put FDL files where the technician would, then let the app find them."""
    folder = tmp_path / "loaders" / "spd" / chip_folder_slug(preset)
    folder.mkdir(parents=True)
    (folder / "fdl1.bin").write_bytes(b"RAW_FDL1")
    (folder / "fdl2.bin").write_bytes(b"RAW_FDL2")
    found = find_local_spd_fdls(str(tmp_path / "loaders"), preset)
    assert all(found), f"the app does not find the FDL files of {preset}"
    return found
