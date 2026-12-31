# Device-Free Conformance Gate Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox syntax.

**Goal:** no processor or operation can be added unless it passes on a simulated phone.

**Architecture:** a disk-backed `VirtualPhone`, fake command-line tools that act on it, and one parametrized
test module that reads the app's own registries. The real backends, engines and `MaintenanceService` run unchanged.

**Tech Stack:** Python stdlib, pytest. **Spec:** `docs/superpowers/specs/2026-12-31-device-free-conformance-gate-design.md`

## Global Constraints
- No change under `src/`; no new dependency; no simulation inside the app.
- Run with `QT_QPA_PLATFORM=offscreen PYTHONPATH=src pytest -q`; the gate itself must not need PySide6.
- No skip/xfail inside the gate or its support code.

## Review Focus
- SPD preset with a malformed address: the app's loader drops it silently -> compare with the raw JSON (Task 2).
- SPD wipe with `run=` injected takes a different path from the app -> run a real child process (Task 1).
- An erase that clears only part of the partition -> `partial` fault (Task 3).
- An operation button wired in the Workspace but in no other registry -> Workspace axis (Task 3).
- A repeated hwcode in `chips._PLATFORMS` silently replaces a chip -> AST check for duplicates (Task 2).

### Task 1: Simulated phone and tools
**Files:** create `tests/support/{__init__,virtual_phone,fake_tools,fake_spd_dump,bench}.py`
**Produces:** `VirtualPhone.create(folder, platform, identity, sizes, fault)`, `.read/.erase/.write/.record`, `.changes`;
`make_bench(tmp_path, platform, identity, writing=True, fault=None) -> Bench(phone, backend, engine, service)`, `Bench.run(profile)`
- [ ] Faults: `tool_error`, `ignored`, `partial`, `short_read`. A command the fake does not know exits non-zero.

### Task 2: Processor axis
**Files:** create `tests/test_conformance_gate.py`
- [ ] One case per MTK hwcode, Qualcomm HWID and SPD preset: identity, loader choice, protected partitions refused, one verified erase, one verified write (MTK, Qualcomm).

### Task 3: Operation axis
- [ ] Table must equal `VALID_OPERATIONS` plus profile ids, and declare each operation's exact targets or commands.
- [ ] Success, write lock, protected refusal, tool failure, silent failure. Every wired Workspace button is declared.

### Task 4: No way out
**Files:** create `.github/workflows/tests.yml`
- [ ] AST guard, pytest-config guard, and a pull-request workflow that names the gate file.

### Task 5: Prove the gate bites
- [ ] Mutate the app and the registries; each mutation must turn the gate red. Then run the full suite.
