from __future__ import annotations
import shutil, subprocess, sys, tempfile
from pathlib import Path
from .loader_pack_manager import LoaderPackManager, is_valid_mtk_preloader, is_valid_qualcomm_firehose
from .mtk_da_inspector import inspect_mtk_da

PUBLIC_REPOS = {
    "mtkclient_loaders": "https://github.com/bkerler/mtkclient.git",
    "qcom_loaders": "https://github.com/bkerler/Loaders.git",
}

def sync_public_loaders(loaders_root: Path | str = "loaders", targets: list[str] | None = None) -> dict[str, int]:
    root = Path(loaders_root)
    mtk_dir, pre_dir, qcom_dir = root / "mtk", root / "preloaders", root / "qualcomm"
    for d in (mtk_dir, pre_dir, qcom_dir):
        d.mkdir(parents=True, exist_ok=True)
    stats = {"mtk_da": 0, "mtk_preloaders": 0, "qualcomm": 0}
    with tempfile.TemporaryDirectory(prefix="sryatool_sync_") as tmp:
        for name in (targets or list(PUBLIC_REPOS)):
            url = PUBLIC_REPOS.get(name)
            if not url:
                continue
            repo_dir = Path(tmp) / name
            print(f"[*] Cloning {name} ...")
            proc = subprocess.run(["git", "clone", "--depth", "1", url, str(repo_dir)], capture_output=True, text=True)
            if proc.returncode != 0:
                print(f"[!] Failed {name}: {proc.stderr.strip()}")
                continue
            if name == "mtkclient_loaders":
                src = repo_dir / "mtkclient" / "Loader"
                if src.exists():
                    for f in src.rglob("*.bin"):
                        if inspect_mtk_da(f).valid:
                            shutil.copy2(f, mtk_dir / f.name); stats["mtk_da"] += 1
                        elif is_valid_mtk_preloader(f):
                            shutil.copy2(f, pre_dir / f.name); stats["mtk_preloaders"] += 1
            elif name == "qcom_loaders":
                for ext in ("*.elf", "*.mbn", "*.bin"):
                    for f in repo_dir.rglob(ext):
                        if is_valid_qualcomm_firehose(f):
                            dest = qcom_dir / f.parent.name
                            dest.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(f, dest / f.name); stats["qualcomm"] += 1
    LoaderPackManager(root).scan_and_build_index()
    print(f"[+] Sync complete: {stats}")
    return stats

if __name__ == "__main__":
    sync_public_loaders("loaders", sys.argv[1:] or None)
