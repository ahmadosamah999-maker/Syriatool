# Workspace UI — plan and first increment

This document tracks the move to the approved **auto-detect → single-screen
workspace** interface: comfortable for a technician, every operation on its own
button, operations grouped by category, a large bottom log, FRP included, and a
confirmation gate on security operations.

A clickable design of the target UI (auto-detect, vertical operation buttons,
big console, three themes) was approved before this work started.

## Design in one line

1. **Connect screen** — the tool waits; when a phone is plugged in it is detected
   and read automatically.
2. **Workspace** — left: device panel (chipset first); centre: category tabs
   (Info · Flash · Backup · Reboot · Security) with the operations as a vertical
   list of buttons; right: the selected operation with an ownership-confirmation
   gate and Start; bottom: a large operation log.
3. **Model problem** — in BROM / EDL 9008 the chipset is read first and the exact
   model may not be. Model-based buttons stay locked ("Needs model") until the
   technician presses **Confirm model**; everything else is available at once.

## First increment (this branch)

Additive only — the shipping `MainWindow` and every existing test are untouched.

- `src/sryatool/ui/workspace_catalog.py` — pure-Python operation catalogue: the
  five categories and 35 operations, each with platform set, confirmation level,
  and model-gating. No Qt, fully unit-tested. Encodes the design and the
  safety scope (no protected boot/identity/NV writes, no IMEI/NVRAM-identity
  rewriting; FRP is present and always CONFIRM).
- `src/sryatool/ui/workspace.py` — `WorkspaceWindow`: the layout above, three
  themes, auto-detect via `handle_event`, platform-filtered buttons, model
  gating, and the ownership-confirmation gate. Operation dispatch is exposed as
  `run_operation(key)` / the `run` callback — the seam to the engines.
- `tests/test_workspace_catalog.py`, `tests/test_workspace_window.py` — CI cover
  the catalogue and the window behaviour (detection, filtering, gating, confirm).
- `src/sryatool/app.py` — opens the workspace only when `SRYATOOL_UI=workspace`;
  default behaviour is unchanged.

Try it: `SRYATOOL_UI=workspace QT_QPA_PLATFORM=offscreen PYTHONPATH=src python -m sryatool.app`

## Security operations — wired now

The Security category is wired to the real backend:

- `src/sryatool/ui/workspace_runner.py` — `WorkspaceRunner` loads the real
  `config/maintenance_profiles.json` and runs a profile through the existing
  `MaintenanceService` (hardware-safety guards and post-op verification intact).
  It enforces one rule of its own — a destructive/FRP/unlock profile raises
  `ConfirmationRequired` unless `confirmed=True` — and is unit-tested against the
  real profiles with a fake service.
- The Workspace Security buttons are now the real profiles (ids such as
  `mtk_erase_frp`, `qcom_reset_data`, `fastboot_unlock_bootloader`), filtered by
  the connected platform. Confirm-gated profiles keep the ownership checkbox.
- `app.py` dispatches a started operation through the existing `MaintenanceWorker`
  + `start_in_thread`, so threading and cancellation are reused, not reinvented.

Still to wire: the Info/Flash/Backup/Reboot builtins (below).

## Operation → engine mapping (next increment)

Each catalogue `key` dispatches to an existing engine/worker. The window raises
`run_operation(key)`; `app.main` will connect it to the real actions, reusing
what the current pages already call:

| Category | Catalogue keys | Existing code to reuse |
|----------|----------------|------------------------|
| Info | `read_info`, `partition_map`, `read_imei`, `battery_health`, `save_report` | `ui/pages/device_info.py`, `present.info_lines`, `engines/*` read paths |
| Flash | `flash_firmware`, `write_partition`, `write_boot`, `verify_flash` | `core/flash_worker.py`, `ui/pages/mtk_flash.py`, `firmware/validator.py` |
| Backup | `full_backup`, `read_partition`, `backup_nvram`/`backup_efs`, `restore_*` | `core/backup_worker.py`, `ui/pages/backup.py` |
| Reboot | `reboot_*`, `power_off`, `reboot_edl` | `engines/adb_engine.py`, `fastboot_engine.py`, `service_tools.py` |
| Security | `remove_screen_lock`, `remove_frp`, `factory_reset`, `format_userdata`, `erase_partition`, `unlock_bootloader`, `relock_bootloader` | `core/wipe_worker.py`, `core/maintenance_service.py`, `config/maintenance_profiles.json` |

The `maintenance_service` already performs authorized FRP/erase per engine with
the hardware safety guards in `CLAUDE.md`; the new buttons call into it rather
than reimplementing anything.

## Remaining work

1. Wire `run_operation(key)` to the engines/workers via a dispatch table that
   reuses the existing pages' workers (no duplicated device logic).
2. Device panel: fill real model/storage/bootloader/battery from `DeviceInfo`
   (reuse `present.info_lines` / `brand_of`), and drive the `Confirm model`
   button through `ui/pages/models.py` + `models_db`.
3. Live progress in the Start button and a running/done state, backed by the
   existing worker progress signals.
4. Arabic/RTL strings via `ui/strings.py` (the window currently uses English
   literals from the approved design).
5. Once wired and green on the full suite, make the workspace the default and
   update `test_phase18_pro_ui_layout` / `test_phase19_dft_pro_ui` to the new
   layout.

Verify everything with: `QT_QPA_PLATFORM=offscreen PYTHONPATH=src pytest -q`.
