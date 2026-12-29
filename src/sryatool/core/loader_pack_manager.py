from __future__ import annotations
import hashlib, json
from pathlib import Path
from typing import Any
from .mtk_da_inspector import inspect_mtk_da

def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()

def is_encrypted_pandora(path: Path) -> bool:
    try:
        head = path.open("rb").read(540)
        return b"PND_SPRD" in head or (len(head) > 262 and head[257:262] == b"ustar")
    except OSError:
        return False

def is_valid_qualcomm_firehose(path: Path) -> bool:
    try:
        head = path.open("rb").read(64)
        if head.startswith(b"\x7fELF"):
            return True
        return len(head) >= 8 and int.from_bytes(head[0:4], "little") <= 40 and int.from_bytes(head[4:8], "little") in (3, 4, 5, 6)
    except OSError:
        return False

def is_valid_mtk_preloader(path: Path) -> bool:
    try:
        head = path.open("rb").read(4096)
        return any(s in head for s in (b"EMMC_BOOT", b"SF_BOOT", b"UFS_BOOT", b"BRLYT", b"MMM\x01"))
    except OSError:
        return False

class LoaderPackManager:
    def __init__(self, loaders_root: Path | str = "loaders") -> None:
        self.root = Path(loaders_root)
        self.mtk_dir, self.pre_dir = self.root / "mtk", self.root / "preloaders"
        self.spd_dir, self.qcom_dir = self.root / "spd", self.root / "qualcomm"
        self.index_path = self.root / "index.json"

    def scan_and_build_index(self) -> dict[str, Any]:
        idx: dict[str, Any] = {"mtk_da": [], "mtk_preloaders": [], "spd": {}, "qualcomm": [], "rejected": []}
        if self.mtk_dir.exists():
            for p in sorted(self.mtk_dir.rglob("*.bin")):
                r = inspect_mtk_da(p)
                if r.valid:
                    idx["mtk_da"].append({"file": str(p.relative_to(self.root)), "identifier": r.identifier, "format": r.format_type, "hw_codes": r.hw_codes, "sha256": r.sha256, "size": r.size_bytes})
                else:
                    idx["rejected"].append({"file": str(p.relative_to(self.root)), "reason": r.reason})
        if self.pre_dir.exists():
            for p in sorted(self.pre_dir.rglob("*.bin")):
                if is_valid_mtk_preloader(p) and not is_encrypted_pandora(p):
                    idx["mtk_preloaders"].append({"file": str(p.relative_to(self.root)), "name": p.stem, "sha256": _sha256(p), "size": p.stat().st_size})
                else:
                    idx["rejected"].append({"file": str(p.relative_to(self.root)), "reason": "Invalid/encrypted preloader"})
        pf = self.spd_dir / "spd_profiles.json"
        profiles = json.loads(pf.read_text(encoding="utf-8")).get("profiles", {}) if pf.exists() else {}
        if self.spd_dir.exists():
            for d in sorted(x for x in self.spd_dir.iterdir() if x.is_dir()):
                f1, f2 = d / "fdl1.bin", d / "fdl2.bin"
                if not (f1.exists() and f2.exists()):
                    continue
                if is_encrypted_pandora(f1) or is_encrypted_pandora(f2):
                    idx["rejected"].append({"file": str(d.relative_to(self.root)), "reason": "Encrypted Pandora PND_SPRD"})
                    continue
                a = profiles.get(d.name, {})
                idx["spd"][d.name] = {"fdl1": str(f1.relative_to(self.root)), "fdl2": str(f2.relative_to(self.root)), "fdl1_addr": a.get("fdl1_addr", "0x00005500"), "fdl2_addr": a.get("fdl2_addr", "0x9efffe00")}
        if self.qcom_dir.exists():
            for ext in ("*.elf", "*.mbn", "*.bin"):
                for p in sorted(self.qcom_dir.rglob(ext)):
                    if is_valid_qualcomm_firehose(p) and not is_encrypted_pandora(p):
                        idx["qualcomm"].append({"file": str(p.relative_to(self.root)), "name": p.stem, "sha256": _sha256(p), "size": p.stat().st_size})
                    else:
                        idx["rejected"].append({"file": str(p.relative_to(self.root)), "reason": "Invalid Firehose"})
        self.root.mkdir(parents=True, exist_ok=True)
        self.index_path.write_text(json.dumps(idx, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return idx

    def load_index(self) -> dict[str, Any]:
        return json.loads(self.index_path.read_text(encoding="utf-8")) if self.index_path.exists() else self.scan_and_build_index()

    def select_mtk_da(self, hw_code: int | str | None = None) -> Path | None:
        das = self.load_index().get("mtk_da", [])
        if not das:
            return None
        if hw_code is not None:
            norm = f"0x{hw_code:04x}" if isinstance(hw_code, int) else hw_code.lower()
            for e in das:
                if norm in [c.lower() for c in e.get("hw_codes", [])]:
                    return self.root / e["file"]
        best = sorted(das, key=lambda e: (e.get("identifier", ""), e.get("size", 0)), reverse=True)[0]
        return self.root / best["file"]

    def select_spd_profile(self, chip: str) -> dict[str, str]:
        spd = self.load_index().get("spd", {})
        if chip not in spd:
            raise KeyError(f"No verified FDL1/FDL2 for {chip}")
        e = spd[chip]
        return {"fdl1": str(self.root / e["fdl1"]), "fdl2": str(self.root / e["fdl2"]), "fdl1_addr": e["fdl1_addr"], "fdl2_addr": e["fdl2_addr"]}

    def find_qualcomm_firehose(self, keyword: str) -> list[Path]:
        kw = keyword.lower()
        return [self.root / i["file"] for i in self.load_index().get("qualcomm", []) if kw in i["name"].lower() or kw in i["file"].lower()]
