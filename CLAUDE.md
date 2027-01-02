# Syriatool — Project Architecture & Engineering Rules

Syriatool is a Windows 11 (64-bit) desktop phone-servicing application (PySide6 Arabic-first RTL UI)
built for repair technicians across MediaTek (MTK), Unisoc/SPD, Qualcomm EDL 9008, ADB, Fastboot, and MTP workflows.

## Approved Scope (Pro Engine)
- Automatic USB mode detection, model catalog (`config/models_db.json`), and live security inspection.
- Guarded official firmware flashing (Scatter + Android Sparse `super.img` verification).
- Partition backups (including NV/identity read-only backups).
- Authorized maintenance and FRP reset operations across supported engines:
  - **MTK:** erasing `frp` / `persistent`, cache/userdata format, `da seccfg unlock/lock`.
  - **SPD / Unisoc:** single-session `spd_dump` erasing `persist` / `frp`, cache/userdata/misc reset.
  - **Qualcomm EDL 9008:** Sahara HWID/PK_HASH Firehose matching, EFS/NV backups, `frp`/`config`/cache/userdata reset with blank verification.
  - **ADB:** whitelisted diagnostics, reboots, and authorized setup-wizard/FRP reset commands.
  - **Fastboot:** whitelisted `getvar`, reboots, `flashing unlock/lock`, and `erase frp` / `erase config`.
- Cloud OTA updates (`config/ota_manifest.json`) verified by SHA-256.

## Non-Negotiable Hardware Safety Guards (Never Weaken)
- NEVER write or erase protected boot/identity/NV partitions:
  - MTK: `preloader`, `nvram`, `nvdata`, `protect1`, `protect2`, `nvcfg`, `proinfo`, `seccfg`.
  - SPD: `splloader`, `uboot`, `fixnv1`, `fixnv2`, `runtimenv1`, `runtimenv2`, `prodnv`.
  - Qualcomm: `modemst1`, `modemst2`, `fsg`, `fsc`, `persist`, `efs1-3`, `xbl`, `xbl_config`, `sbl1`, `tz`, `rpm`, `hyp`, `devinfo`.
- NEVER implement IMEI modification or NVRAM identity rewriting.
- Every erase/write must remain verified by post-operation read-back (blank check or SHA-256).
- Keep all unit and UI tests passing (`QT_QPA_PLATFORM=offscreen PYTHONPATH=src pytest -q`).

## Engineering Delivery Rules (Owner Directives)
- Full transparency: report every modified file, root cause, and side effect clearly.
- Finish every task 100% before starting the next: run the full pytest suite (never partial) and verify green GitHub Actions (`build-windows`) before closing a task.
- Always use the cleanest, highest-reliability engineering solution without weakening hardware safety guards.
