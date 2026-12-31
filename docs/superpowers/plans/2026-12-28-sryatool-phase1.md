# Syriatool — Phase 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Windows 11 desktop tool (Syriatool) that auto-detects a connected phone's mode, reads device info, performs guarded service/FRP resets, and flashes official firmware while strictly protecting IMEI and boot identity partitions.

**Architecture:** A PySide6 (Qt6) desktop app. Pure logic (USB mode identification, scatter parsing, info parsing, protected-partition guarding, flash orchestration) lives in plain Python modules that are unit-tested without hardware. Device I/O is isolated behind thin engine wrappers (`AdbEngine` over the `adb` CLI; `MtkEngine` over the `mtkclient` library) injected into the UI so they can be mocked in tests. Real USB/flash behavior is integration-tested by the technician on real hardware.

**Tech Stack:** Python 3.11+, PySide6, mtkclient (MediaTek BROM/DA), pyusb+libusb (enumeration), Google platform-tools `adb` (bundled exe, invoked via subprocess), pytest, PyInstaller.

**Spec:** `docs/superpowers/specs/2026-12-28-sryatool-design.md`

## Global Constraints

- Target OS: **Windows 11 (64-bit) only**. Dev/unit tests run cross-platform; USB/flash integration is Windows-only.
- Language/UI: Python 3.11+, PySide6 (Qt6), **Arabic-first UI (RTL layout)** with English fallback strings.
- **Strict hardware safety boundary:** Never rewrite IMEI or erase/overwrite protected identity/boot partitions (`preloader`, `nvram`, `nvdata`, `proinfo`, `splloader`, `fixnv*`, `prodnv`). Authorized FRP reset operations on dedicated lock partitions (`frp`, `persistent`, `persist`, `config`) are in scope.
- **Protected partitions** — `preloader`, `nvram`, `nvdata`, `protect1`, `protect2`, `nvcfg`, `proinfo`, `seccfg` — are never written by default; writing them requires an explicit per-flash "dead-boot" opt-in.
- Mode-aware info: IMEI, battery, Android version, build are read **only in ADB mode**; flash-mode (BROM/Preloader) exposes chip id, storage type/size, and partition table only. IMEI is display-only, never written.
- Firmware is supplied by the technician from disk; the app never downloads or hosts firmware or loaders.
- No license system in Phase 1.
- Dependencies are installed via pip on the Windows build machine; this sandbox may block installs, so tasks must be runnable once deps are present.

## Review Focus

1. **Scatter with protected partitions + "flash all":** a careless flash-all must leave `preloader`/`nvram`/`seccfg`/identity partitions deselected and guarded, so an official firmware flash can't silently brick identity/bootloader. → Task 2 + Task 4 tests.
2. **Scatter references a firmware image file missing on disk:** flashing must validate every selected partition's image exists and is size-sane before writing anything, and fail clearly. → Task 2 + Task 4 tests.
3. **adb device present but `unauthorized`/`offline`:** info read must return a clear "authorize on phone" state, not blanks or a crash. → Task 3 tests.
4. **mtkclient error or USB drop mid-flash:** the engine must surface the failure to the log and report failure (never a silent/partial success), and the UI must return to a safe idle state. → Task 4 + Task 7 tests.
5. **Unknown/unlisted VID:PID (unexpected mode):** identification returns `UNKNOWN` and the UI shows "unrecognized mode" instead of mis-driving an engine. → Task 1 + Task 5 tests.

---

### Task 1: Device-mode identification + core types

**Files:**
- Create: `src/sryatool/core/types.py`
- Create: `src/sryatool/detect/usb_ids.py`
- Test: `tests/test_usb_ids.py`

**Interfaces:**
- Produces: `DeviceMode` (Enum: `ADB`, `FASTBOOT`, `MTK_BROM`, `MTK_PRELOADER`, `SPD_DOWNLOAD`, `QUALCOMM_EDL`, `SAMSUNG_DOWNLOAD`, `UNKNOWN`); `DeviceInfo` dataclass (fields: `mode: DeviceMode`, `brand: str|None`, `model: str|None`, `chipset: str|None`, `android_version: str|None`, `build: str|None`, `storage: str|None`, `battery: int|None`, `security_patch: str|None`, `imei: str|None`, `extra: dict`); `Partition` dataclass (`name: str`, `start: int`, `size: int`, `index: int`, `region: str`, `is_download: bool`, `file_name: str|None`); `identify_mode(vid: int, pid: int, usb_class: int|None = None) -> DeviceMode`.

- [ ] **Step 1: Write the failing test** in `tests/test_usb_ids.py`

```python
import pytest
from sryatool.detect.usb_ids import identify_mode
from sryatool.core.types import DeviceMode

@pytest.mark.parametrize("vid,pid,expected", [
    (0x0E8D, 0x0003, DeviceMode.MTK_BROM),
    (0x0E8D, 0x2000, DeviceMode.MTK_PRELOADER),
    (0x0E8D, 0x2001, DeviceMode.MTK_PRELOADER),
    (0x1782, 0x4D00, DeviceMode.SPD_DOWNLOAD),
    (0x05C6, 0x9008, DeviceMode.QUALCOMM_EDL),
    (0x04E8, 0x685D, DeviceMode.SAMSUNG_DOWNLOAD),
    (0x1234, 0x9999, DeviceMode.UNKNOWN),
])
def test_identify_mode(vid, pid, expected):
    assert identify_mode(vid, pid) == expected
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_usb_ids.py -v`
Expected: FAIL (module/function not defined)

- [ ] **Step 3: Implement `types.py` (the dataclasses/enum above) and `identify_mode(...)` in `usb_ids.py`**

`identify_mode` looks up a `(vid, pid)` table; MTK `0x0E8D:0x2000/0x2001` → `MTK_PRELOADER`, `0x0003` → `MTK_BROM`; unknown pairs → `UNKNOWN`. ADB/Fastboot are detected by USB class later, not by this table (return `UNKNOWN` when only vid/pid are unrecognized).

- [ ] **Step 4: Run test to verify it passes** — Run: `pytest tests/test_usb_ids.py -v` — Expected: PASS

- [ ] **Step 5: Commit** — `git add -A && git commit -m "add device-mode identification and core types"`

---

### Task 2: MTK scatter parser + protected-partition classification

**Files:**
- Create: `src/sryatool/scatter/parser.py`
- Test: `tests/test_scatter_parser.py`
- Test fixture: `tests/fixtures/sample_scatter.txt`

**Interfaces:**
- Consumes: `Partition` from Task 1.
- Produces: `parse_scatter(text: str) -> list[Partition]`; `PROTECTED_PARTITIONS: frozenset[str]`; `is_protected(name: str) -> bool`; `validate_images(partitions: list[Partition], firmware_dir: str) -> list[str]` (returns list of human-readable problems: missing files, zero-size images; empty list == OK).

- [ ] **Step 1: Write failing tests** in `tests/test_scatter_parser.py`

```python
from sryatool.scatter.parser import parse_scatter, is_protected, validate_images

def test_parse_scatter_extracts_partitions(sample_scatter_text):
    parts = parse_scatter(sample_scatter_text)
    names = [p.name for p in parts]
    assert "boot" in names and "preloader" in names
    boot = next(p for p in parts if p.name == "boot")
    assert boot.is_download is True and boot.file_name == "boot.img"

def test_protected_partitions_flagged():
    for n in ["preloader", "nvram", "nvdata", "protect1", "protect2", "nvcfg", "proinfo", "seccfg"]:
        assert is_protected(n) is True
    assert is_protected("boot") is False

def test_validate_images_reports_missing(tmp_path, sample_scatter_text):
    parts = [p for p in parse_scatter(sample_scatter_text) if p.is_download]
    problems = validate_images(parts, str(tmp_path))  # dir empty → all missing
    assert problems  # non-empty: every referenced image is missing
```

Fixture `sample_scatter.txt`: a minimal MTK scatter (YAML-style `partition_index/partition_name/is_download/linear_start_addr/partition_size/file_name` blocks) containing at least `preloader`, `boot`, `system`, `nvram`.

- [ ] **Step 2: Run tests to verify they fail** — `pytest tests/test_scatter_parser.py -v` — Expected: FAIL

- [ ] **Step 3: Implement the parser.** Parse the scatter's YAML-like blocks (use `yaml.safe_load` if the scatter is valid YAML, else a tolerant line parser) into `Partition` objects; hex fields (`0x...`) → int. `PROTECTED_PARTITIONS` holds the Global-Constraints set; `is_protected` is case-insensitive. `validate_images` checks each download partition's `file_name` exists under `firmware_dir` and is non-empty.

- [ ] **Step 4: Run tests to verify they pass** — `pytest tests/test_scatter_parser.py -v` — Expected: PASS

- [ ] **Step 5: Commit** — `git add -A && git commit -m "add scatter parser with protected-partition guard and image validation"`

---

### Task 3: ADB engine — read device info in ADB mode

**Files:**
- Create: `src/sryatool/engines/adb_engine.py`
- Test: `tests/test_adb_engine.py`

**Interfaces:**
- Consumes: `DeviceInfo`, `DeviceMode` from Task 1.
- Produces: `AdbEngine(adb_path: str, run=subprocess.run)` with `state() -> str` (`"device" | "unauthorized" | "offline" | "none"`) and `read_info() -> DeviceInfo`. The `run` callable is injectable for tests.

- [ ] **Step 1: Write failing tests** in `tests/test_adb_engine.py`

```python
from sryatool.engines.adb_engine import AdbEngine
from sryatool.core.types import DeviceMode

def test_read_info_parses_getprop(fake_run_device):   # getprop + dumpsys battery canned output
    eng = AdbEngine("adb", run=fake_run_device)
    info = eng.read_info()
    assert info.mode == DeviceMode.ADB
    assert info.model == "SM-A145F" and info.android_version == "13"
    assert info.battery == 84

def test_unauthorized_device_reported(fake_run_unauthorized):
    eng = AdbEngine("adb", run=fake_run_unauthorized)
    assert eng.state() == "unauthorized"
    info = eng.read_info()
    assert info.extra.get("status") == "unauthorized"  # not blanks, not a crash
```

Fixtures return canned stdout for `adb get-state`, `adb shell getprop`, `adb shell dumpsys battery`.

- [ ] **Step 2: Run tests to verify they fail** — Expected: FAIL

- [ ] **Step 3: Implement `AdbEngine`.** `state()` parses `adb get-state`/`adb devices`. `read_info()` runs `getprop` (map `ro.product.brand/model`, `ro.build.version.release`, `ro.build.display.id`, `ro.build.version.security_patch`) and `dumpsys battery` (`level`), fills `DeviceInfo(mode=ADB, ...)`. On `unauthorized`/`offline`, return a `DeviceInfo` whose `extra["status"]` says so and leave unknown fields `None`.

- [ ] **Step 4: Run tests to verify they pass** — Expected: PASS

- [ ] **Step 5: Commit** — `git add -A && git commit -m "add ADB engine with mode-aware info read"`

---

### Task 4: MTK engine — info + guarded flash-from-scatter (over mtkclient)

**Files:**
- Create: `src/sryatool/engines/mtk_engine.py`
- Test: `tests/test_mtk_engine.py`

**Interfaces:**
- Consumes: `Partition`, `DeviceInfo`, `DeviceMode` (Task 1); `is_protected`, `validate_images` (Task 2).
- Produces: `MtkEngine(backend)` where `backend` is a thin adapter around mtkclient (injectable; tests pass a fake). Methods: `read_info() -> DeviceInfo`; `plan_flash(partitions, selected_names, allow_protected=False) -> list[Partition]` (pure: returns the partitions that will actually be written, dropping protected ones unless `allow_protected`); `backup(partitions, selected_names, out_dir, progress_cb) -> BackupResult` (reads the to-be-written partitions off the device into `out_dir` before any write); `flash(partitions, selected_names, firmware_dir, progress_cb, allow_protected=False) -> FlashResult`. `FlashResult(ok: bool, written: list[str], error: str|None)`; `BackupResult(ok: bool, saved: list[str], error: str|None)`. `progress_cb(partition_name: str, pct: int)`.

- [ ] **Step 1: Write failing tests** in `tests/test_mtk_engine.py`

```python
from sryatool.engines.mtk_engine import MtkEngine, FlashResult

def test_plan_flash_drops_protected(mtk_parts):          # includes 'preloader','nvram','boot','system'
    eng = MtkEngine(backend=FakeBackend())
    plan = eng.plan_flash(mtk_parts, selected_names=["preloader","nvram","boot","system"])
    names = [p.name for p in plan]
    assert "boot" in names and "system" in names
    assert "preloader" not in names and "nvram" not in names   # guarded by default

def test_plan_flash_allows_protected_when_optin(mtk_parts):
    eng = MtkEngine(backend=FakeBackend())
    plan = eng.plan_flash(mtk_parts, ["preloader"], allow_protected=True)
    assert [p.name for p in plan] == ["preloader"]

def test_flash_aborts_on_missing_image(mtk_parts, tmp_path):
    eng = MtkEngine(backend=FakeBackend())
    res = eng.flash(mtk_parts, ["boot"], str(tmp_path), progress_cb=lambda *a: None)
    assert res.ok is False and "boot.img" in res.error      # validated before any write
    assert FakeBackend.writes == []                          # nothing written

def test_flash_reports_backend_failure(mtk_parts, firmware_dir):
    eng = MtkEngine(backend=FailingBackend())               # raises mid-write
    res = eng.flash(mtk_parts, ["boot"], firmware_dir, progress_cb=lambda *a: None)
    assert res.ok is False and res.error                     # surfaced, not swallowed

def test_backup_reads_selected_before_write(mtk_parts, tmp_path):
    eng = MtkEngine(backend=FakeBackend())
    res = eng.backup(mtk_parts, ["boot"], str(tmp_path), progress_cb=lambda *a: None)
    assert res.ok is True and any("boot" in s for s in res.saved)  # dumped boot to disk
```

- [ ] **Step 2: Run tests to verify they fail** — Expected: FAIL

- [ ] **Step 3: Implement `MtkEngine`.** `plan_flash` filters by `selected_names` then removes `is_protected` partitions unless `allow_protected`. `backup` reads each planned partition via `backend.read_partition(name, out_path, progress_cb)` into `out_dir/<brand>_<model>_<ts>/`. `flash` calls `validate_images` first (abort with error if any problem), then for each planned partition calls `backend.write_partition(name, path, size, progress_cb)`; wrap the loop in try/except → `FlashResult(ok=False, error=...)` on any exception, `ok=True` only if every write completed. `read_info` asks the backend for chip id/storage and returns `DeviceInfo(mode=MTK_BROM, chipset=..., storage=..., extra={...})` with ADB-only fields left `None`. The real backend adapter wraps mtkclient's API; the plan does not pin mtkclient internals — the executor writes the adapter against the installed mtkclient version (use Context7/mtkclient docs).

- [ ] **Step 4: Run tests to verify they pass** — Expected: PASS

- [ ] **Step 5: Commit** — `git add -A && git commit -m "add MTK engine with guarded scatter flashing"`

---

### Task 5: USB monitor — enumerate and emit mode events

**Files:**
- Create: `src/sryatool/detect/monitor.py`
- Test: `tests/test_monitor.py`

**Interfaces:**
- Consumes: `identify_mode` (Task 1), `DeviceMode`.
- Produces: `UsbMonitor(enumerate_fn, identify=identify_mode)` where `enumerate_fn() -> list[tuple[int,int,int|None]]` (vid, pid, usb_class) is injectable. `poll() -> list[Event]` where `Event` is `Connected(mode, vid, pid)` / `Disconnected(vid, pid)`, computed by diffing against the previous snapshot (debounced: a device must appear in one poll to count).

- [ ] **Step 1: Write failing tests** in `tests/test_monitor.py`

```python
from sryatool.detect.monitor import UsbMonitor, Connected, Disconnected
from sryatool.core.types import DeviceMode

def test_connect_then_disconnect():
    snaps = [[], [(0x0E8D,0x0003,None)], [(0x0E8D,0x0003,None)], []]
    it = iter(snaps)
    mon = UsbMonitor(enumerate_fn=lambda: next(it))
    assert mon.poll() == []                                    # empty → empty
    ev = mon.poll(); assert ev == [Connected(DeviceMode.MTK_BROM, 0x0E8D, 0x0003)]
    assert mon.poll() == []                                    # unchanged → no event
    assert mon.poll() == [Disconnected(0x0E8D, 0x0003)]

def test_unknown_mode_still_reported_as_unknown():
    it = iter([[(0x1111,0x2222,None)]])
    mon = UsbMonitor(enumerate_fn=lambda: next(it))
    assert mon.poll() == [Connected(DeviceMode.UNKNOWN, 0x1111, 0x2222)]
```

- [ ] **Step 2: Run tests to verify they fail** — Expected: FAIL

- [ ] **Step 3: Implement `UsbMonitor`.** Keep a set of current `(vid,pid)`; on each `poll`, diff against the new snapshot, emit `Connected`/`Disconnected`, run `identify` for the mode. The real `enumerate_fn` (pyusb/libusb on Windows) is provided at app wiring time, not here.

- [ ] **Step 4: Run tests to verify they pass** — Expected: PASS

- [ ] **Step 5: Commit** — `git add -A && git commit -m "add USB monitor with mode-diff events"`

---

### Task 6: UI shell — main window, RTL sidebar, pages, live log

**Files:**
- Create: `src/sryatool/ui/main_window.py`
- Create: `src/sryatool/ui/pages/connect.py`, `device_info.py`, `mtk_flash.py`, `logs.py`
- Create: `src/sryatool/core/logbus.py`
- Create: `src/sryatool/app.py` (entry point)
- Test: `tests/test_ui_smoke.py`

**Interfaces:**
- Produces: `LogBus` (Qt `Signal(str)` emitter with `log(msg)`); `MainWindow(engines, monitor, logbus)` with `goto(page_name: str)` and a `QStackedWidget` of the four pages. Pages are constructed with injected engines/logbus (no global state).

- [ ] **Step 1: Write failing smoke test** in `tests/test_ui_smoke.py` (runs under `QT_QPA_PLATFORM=offscreen`)

```python
import os; os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from sryatool.ui.main_window import MainWindow

def test_window_builds_and_switches(qapp, fake_engines, fake_monitor, logbus):
    w = MainWindow(engines=fake_engines, monitor=fake_monitor, logbus=logbus)
    for page in ["connect", "device_info", "mtk_flash", "logs"]:
        w.goto(page)
        assert w.current_page_name() == page
    assert w.layoutDirection().name == "RightToLeft"   # Arabic-first
```

- [ ] **Step 2: Run test to verify it fails** — Expected: FAIL

- [ ] **Step 3: Implement the UI shell.** `MainWindow`: RTL layout, right-side sidebar with the four buttons, `QStackedWidget`; `goto`/`current_page_name`. `LogBus` relays strings to the Logs page and a status strip. Pages are thin: they call injected engines and render results; keep all parsing/guarding in the Task 1–5 modules. `app.py` builds the real engines/monitor and starts a `QTimer` that calls `monitor.poll()` periodically.

- [ ] **Step 4: Run test to verify it passes** — Expected: PASS

- [ ] **Step 5: Commit** — `git add -A && git commit -m "add Arabic RTL UI shell with pages and live log"`

---

### Task 7: Integration — detection → info → guarded flash with progress, off the UI thread

**Files:**
- Modify: `src/sryatool/ui/pages/connect.py`, `device_info.py`, `mtk_flash.py`, `src/sryatool/app.py`
- Create: `src/sryatool/core/flash_worker.py`
- Test: `tests/test_flash_worker.py`

**Interfaces:**
- Consumes: `MtkEngine` (Task 4), `UsbMonitor` events (Task 5), `LogBus` (Task 6).
- Produces: `FlashWorker(engine, params)` a `QThread`/`QObject` that runs `engine.flash(...)` and emits `progress(name, pct)`, `line(msg)`, `finished(FlashResult)` — so the UI never blocks and a mid-flash failure lands in the log and a safe idle state.

- [ ] **Step 1: Write failing test** in `tests/test_flash_worker.py` (logic-level, engine mocked)

```python
from sryatool.core.flash_worker import run_flash   # synchronous core the QThread wraps

def test_run_flash_streams_progress_and_result(firmware_dir, mtk_parts):
    events = []
    res = run_flash(FakeEngine(), mtk_parts, ["boot"], firmware_dir,
                    on_progress=lambda n,p: events.append((n,p)),
                    on_line=lambda m: events.append(m))
    assert res.ok is True
    assert ("boot", 100) in events          # progress reached 100
```

- [ ] **Step 2: Run test to verify it fails** — Expected: FAIL

- [ ] **Step 3: Implement `run_flash` + `FlashWorker` and wire pages.** Connect page subscribes to monitor events and shows the detected mode (or "unrecognized mode" for `UNKNOWN`). Device Info page calls the engine matching the current mode (ADB→`AdbEngine`, MTK→`MtkEngine`) and renders mode-aware fields. MTK Flash page: pick scatter → show partition list with checkboxes (protected ones unchecked and visibly marked, behind a separate "dead-boot" toggle) → a "backup selected before flashing" checkbox (default on) that runs `engine.backup(...)` first → "Flash selected" starts a `FlashWorker` → progress bar + live log → final success/failure banner, then return to idle.

- [ ] **Step 4: Run test to verify it passes** — Expected: PASS

- [ ] **Step 5: Commit** — `git add -A && git commit -m "wire detection, info, and guarded flashing with background worker"`

---

### Task 8: Packaging — bundle adb, PyInstaller exe, driver guidance

**Files:**
- Create: `packaging/sryatool.spec` (PyInstaller)
- Create: `packaging/README-drivers.md` (UsbDk / MTK VCOM / adb driver steps)
- Create: `requirements.txt`, `pyproject.toml`
- Create: `vendor/adb/` (bundled Google platform-tools, Windows)
- Test: manual build checklist in `packaging/README-drivers.md`

**Interfaces:** none (produces the distributable).

- [ ] **Step 1: Pin dependencies** in `requirements.txt`/`pyproject.toml` (PySide6, mtkclient, pyusb, pyyaml, pytest) and point the app at `vendor/adb/adb.exe`.
- [ ] **Step 2: Write `sryatool.spec`** bundling `src/sryatool`, `vendor/adb`, and any mtkclient data files; one-folder build for easier driver/debug.
- [ ] **Step 3: Build on Windows 11** — `pyinstaller packaging/sryatool.spec` — Expected: `dist/Syriatool/Syriatool.exe` launches and shows the UI.
- [ ] **Step 4: Driver + hardware validation (technician).** Install UsbDk/MTK VCOM per `README-drivers.md`; confirm detection of the A145 in BROM/Preloader and info read; **test flashing an official scatter on the A145** end to end. Record results.
- [ ] **Step 5: Commit** — `git add -A && git commit -m "add packaging spec, bundled adb, and driver/validation guide"`

---

## Notes for the executor
- This sandbox may block `pip install`; the executor runs unit tests where deps are present and defers USB/flash integration (Tasks 4 real backend, 8 steps 3–4) to the Windows machine.
- For the mtkclient backend adapter (Task 4) and any PySide6 API questions, pull current docs via Context7 rather than relying on memory.
