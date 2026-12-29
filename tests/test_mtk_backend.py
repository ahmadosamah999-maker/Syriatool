"""MtkBackend against a fake ``mtk`` command; real mtkclient is never run here."""

import json
import struct
import subprocess
import sys
import threading
import time
import zlib
from pathlib import Path

import pytest

from sryatool.core.types import Partition
from sryatool.engines.mtk_backend import MtkBackend, MtkError, parse_gpt
from sryatool.engines.mtk_engine import MtkEngine as RealMtkEngine
from sryatool.engines.mtk_engine import ReadCancelled
from sryatool.ui.strings import tr

SS = 512
SIZE = 8 * SS


class MtkEngine(RealMtkEngine):
    """Flashes firmware made for the fake phone's own chip, unless told otherwise."""

    def flash(self, *args, platform="MT6768", **kwargs):
        return super().flash(*args, platform=platform, **kwargs)


def make_gpt(names=("boot", "system"), sectors=8, count=16):
    entries = bytearray(128 * count)
    for i, name in enumerate(names):
        struct.pack_into("<16s16sQQQ72s", entries, i * 128, b"t" * 16, b"u" * 16,
                         100 + i * sectors, 99 + (i + 1) * sectors, 0,
                         name.encode("utf-16-le"))
    header = bytearray(92)
    struct.pack_into("<8sII", header, 0, b"EFI PART", 0x10000, 92)
    struct.pack_into("<QQ", header, 24, 1, 2047)
    struct.pack_into("<QIII", header, 72, 2, count, 128, zlib.crc32(entries))
    struct.pack_into("<I", header, 16, zlib.crc32(header))
    return bytes(SS) + bytes(header).ljust(SS, b"\0") + bytes(entries)


class FakeMtk:
    def __init__(self):
        self.flash = {"boot": bytes(SIZE), "system": bytes(SIZE)}
        self.calls = []
        self.fail = None  # "exit", "timeout", "short" or "ignore_write"

    def __call__(self, argv, **kwargs):
        cmd, args = argv[1], argv[2:]
        self.calls.append(cmd)
        if self.fail == "timeout":
            raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
        if cmd == "gpt":
            Path(args[0], "gpt_main.bin").write_bytes(make_gpt())
        elif self.fail == "exit":
            return subprocess.CompletedProcess(argv, 1, "DA error")
        elif cmd == "r":
            data = self.flash[args[0]]
            Path(args[1]).write_bytes(data[:-1] if self.fail == "short" else data)
        elif cmd == "w" and self.fail != "ignore_write":
            image = Path(args[1]).read_bytes()
            self.flash[args[0]] = image + self.flash[args[0]][len(image):]
        return subprocess.CompletedProcess(argv, 0, "CPU: MT6769(Helio)\nHW code: 0x707\n")


@pytest.fixture
def fake():
    return FakeMtk()


def backend(fake, tmp_path, allow_write=True):
    return MtkBackend(["mtk"], str(tmp_path / "work"), allow_write=allow_write, run=fake)


def image(tmp_path, data=b"new image", name="boot.img"):
    path = tmp_path / name
    path.write_bytes(data)
    return str(path)


def part(name, size=SIZE):
    return Partition(name, 0, size, 0, "EMMC_USER", True, f"{name}.img")


def ignore(*args):
    pass


def test_read_info(fake, tmp_path):
    info = backend(fake, tmp_path).read_info()
    assert info == {"chipset": "MT6769", "storage": "eMMC (inferred) 0.0 GiB", "hwcode": "0x707"}
    assert fake.calls == ["gpt"]


def test_parse_gpt_rejects_damage():
    good = make_gpt()
    assert parse_gpt(good).partitions == {"boot": SIZE, "system": SIZE}
    for bad in (b"", good[:-1], good[:-1] + b"x", good.replace(b"EFI PART", b"EFI PARX")):
        with pytest.raises(MtkError):
            parse_gpt(bad)


def test_write_is_verified_by_read_back(fake, tmp_path):
    progress = []
    assert backend(fake, tmp_path).write_partition(
        "boot", image(tmp_path), SIZE, lambda *a: progress.append(a)) is True
    assert fake.calls[-2:] == ["w", "r"]
    assert progress[-1] == ("boot", 100)


@pytest.mark.parametrize("fail", ["exit", "timeout", "short", "ignore_write"])
def test_write_failures_raise(fake, tmp_path, fail):
    fake.fail = fail
    with pytest.raises(MtkError):
        backend(fake, tmp_path).write_partition("boot", image(tmp_path), SIZE, ignore)


@pytest.mark.parametrize("fail", ["exit", "timeout", "short"])
def test_read_failures_raise(fake, tmp_path, fail):
    fake.fail = fail
    with pytest.raises(MtkError):
        backend(fake, tmp_path).read_partition("boot", str(tmp_path / "d"), ignore)


@pytest.mark.parametrize("name, data, size", [
    ("vendor", b"x", SIZE),                    # not on the device
    ("preloader", b"x", SIZE),                 # boot region
    ("boot,system", b"x", SIZE),               # would be read as a list
    ("boot", b"x", 2 * SIZE),                  # scatter for another layout
    ("boot", bytes(SIZE + 1), SIZE),           # mtk would truncate it
    ("boot", b"\x3a\xff\x26\xed" + b"x", SIZE),  # sparse
])
def test_unsafe_write_is_refused(fake, tmp_path, name, data, size):
    with pytest.raises(MtkError):
        backend(fake, tmp_path).write_partition(name, image(tmp_path, data), size, ignore)
    assert "w" not in fake.calls


def test_writing_is_disabled_by_default(fake, tmp_path):
    with pytest.raises(MtkError, match="disabled"):
        backend(fake, tmp_path, allow_write=False).write_partition(
            "boot", image(tmp_path), SIZE, ignore)
    assert fake.calls == []


def test_engine_checks_every_partition_before_the_first_write(fake, tmp_path):
    image(tmp_path)
    image(tmp_path, b"\x3a\xff\x26\xed", "system.img")
    result = MtkEngine(backend(fake, tmp_path)).flash(
        [part("boot"), part("system")], ["boot", "system"], str(tmp_path), ignore)
    assert not result.ok and "sparse" in result.error
    assert result.written == [] and "w" not in fake.calls


def test_engine_flash_and_backup_through_backend(fake, tmp_path):
    image(tmp_path)
    engine = MtkEngine(backend(fake, tmp_path))
    saved = engine.backup([part("boot")], ["boot"], str(tmp_path / "bk"), ignore)
    assert saved.ok, saved.error
    result = engine.flash([part("boot")], ["boot"], str(tmp_path), ignore)
    assert result.ok and result.written == ["boot"]


@pytest.mark.parametrize("fail", [None, "exit"])
def test_full_command_output_is_traced(fake, tmp_path, fail):
    fake.fail = fail
    lines = []
    mtk = MtkBackend(["mtk"], str(tmp_path / "work"), run=fake, trace=lines.append)
    try:
        mtk.read_partition("boot", str(tmp_path / "out.img"), ignore)
    except MtkError:
        pass
    text = "\n".join(lines)
    assert "mtk gpt" in text and "HW code: 0x707" in text
    assert ("DA error" in text) == (fail == "exit")
    assert ("exit code 1" in text) == (fail == "exit")


def test_output_before_a_timeout_is_traced(tmp_path):
    def hang(argv, **kwargs):  # subprocess gives bytes here, even in text mode
        raise subprocess.TimeoutExpired(argv, 1, output=b"Waiting for device\n")

    lines = []
    mtk = MtkBackend(["mtk"], str(tmp_path), run=hang, trace=lines.append)
    with pytest.raises(MtkError):
        mtk.read_info()
    assert "Waiting for device" in "\n".join(lines)


def test_files_can_be_changed_while_running(fake, tmp_path):
    da = tmp_path / "da.bin"
    da.write_bytes(b"x")
    seen = []

    def run(argv, **kwargs):
        seen.append(argv)
        return fake(argv, **kwargs)

    mtk = MtkBackend(["mtk"], str(tmp_path / "work"), run=run)
    mtk.set_files(loader=str(da))
    mtk.read_info()
    assert seen[0][-2:] == ["--loader", str(da)]
    mtk.set_files()
    mtk.read_info()
    assert "--loader" not in seen[1]


def test_a_missing_file_is_named_before_the_phone_is_touched(fake, tmp_path):
    mtk = MtkBackend(["mtk"], str(tmp_path), loader=str(tmp_path / "gone.bin"), run=fake)
    with pytest.raises(MtkError, match="gone.bin"):
        mtk.read_info()
    assert fake.calls == []


def test_waiting_for_a_phone_can_be_cancelled(tmp_path):
    # A real child process that waits forever, like mtk with no phone.
    code = "import time; print('Waiting for device', flush=True); time.sleep(60)"
    lines = []
    mtk = MtkBackend([sys.executable, "-c", code], str(tmp_path), trace=lines.append)
    timer = threading.Timer(1.0, mtk.cancel_read)
    timer.start()
    started = time.monotonic()
    with pytest.raises(ReadCancelled):
        mtk.read_info()
    assert time.monotonic() - started < 20
    assert "Waiting for device" in "\n".join(lines)


def test_cancel_does_not_touch_the_next_read_or_a_flash(fake, tmp_path):
    mtk = backend(fake, tmp_path)
    mtk.cancel_read()  # nothing is being read
    assert mtk.read_info()["chipset"] == "MT6769"


def test_cancelled_read_has_its_own_status(tmp_path):
    class Backend:
        def read_info(self):
            raise ReadCancelled("cancelled")

        def cancel_read(self):
            self.cancelled = True

    raw = Backend()
    engine = MtkEngine(raw)
    engine.cancel_read()
    assert raw.cancelled
    assert engine.read_info().extra == {"status": "cancelled"}


def gpt_only(names):
    """An mtk whose phone has these partitions."""
    def run(argv, **kwargs):
        Path(argv[2], "gpt_main.bin").write_bytes(make_gpt(names))
        return subprocess.CompletedProcess(argv, 0, "")
    return run


def test_list_partitions_only_reads_the_gpt(fake, tmp_path):
    assert backend(fake, tmp_path, allow_write=False).list_partitions() == {
        "boot": (100 * SS, SIZE), "system": (108 * SS, SIZE)}
    assert fake.calls == ["gpt"]


def test_list_partitions_leaves_out_what_cannot_be_read_and_traces_it(tmp_path):
    traced = []
    device = MtkBackend(["mtk"], str(tmp_path / "work"),
                        run=gpt_only(("preloader_a", "boot", "a,b")), trace=traced.append)
    assert device.list_partitions() == {"boot": (108 * SS, SIZE)}
    assert any("preloader_a" in text and "a,b" in text for text in traced)


def test_list_partitions_can_be_cancelled(tmp_path):
    device = MtkBackend([sys.executable, "-c", "import time; time.sleep(30)"],
                        str(tmp_path / "work"))
    timer = threading.Timer(0.5, device.cancel_read)
    timer.start()
    started = time.monotonic()
    with pytest.raises(ReadCancelled):
        device.list_partitions()
    assert time.monotonic() - started < 10


class ErasablePhone:
    """An mtk over a phone with user data; ``e`` really blanks, ``r`` really reads."""

    def __init__(self, names=("nvram", "boot", "cache", "userdata", "metadata"),
                 size=SIZE, blank=b"\0"):
        self.names, self.size, self.blank = names, size, blank
        self.flash = {name: b"\xa5" * size for name in names}
        self.calls = []
        self.erase = lambda name: self.blank * self.size

    def __call__(self, argv, **kwargs):
        cmd, args = argv[1], argv[2:]
        self.calls.append((cmd, *args[:1]))
        if cmd == "gpt":
            Path(args[0], "gpt.bin").write_bytes(make_gpt(self.names, self.size // SS))
        elif cmd == "e":
            self.flash[args[0]] = self.erase(args[0])
        elif cmd == "r":
            options = dict(zip(args[2::2], args[3::2]))
            start = int(options.get("--offset", "0"), 16)
            length = int(options.get("--length", hex(self.size)), 16)
            Path(args[1]).write_bytes(self.flash[args[0]][start:start + length])
        return subprocess.CompletedProcess(argv, 0, "")  # 0 even when it failed

    def did(self, cmd):
        return [call[1] for call in self.calls if call[0] == cmd]


@pytest.mark.parametrize("blank", [b"\0", b"\xff"])
def test_erase_blanks_the_partition_and_nothing_else(tmp_path, blank):
    phone = ErasablePhone(blank=blank)
    progress = []
    backend(phone, tmp_path).erase_partition("cache", lambda *a: progress.append(a))
    assert phone.did("e") == ["cache"]
    assert progress[0] == ("cache", 0) and progress[-1] == ("cache", 100)


def test_erase_that_mtk_reports_as_done_but_did_nothing_raises(tmp_path):
    phone = ErasablePhone()
    phone.erase = lambda name: phone.flash[name]
    with pytest.raises(MtkError, match="still holds data"):
        backend(phone, tmp_path).erase_partition("cache", ignore)


@pytest.mark.parametrize("kept", ["middle", "end"])
def test_erase_that_stopped_part_way_raises(tmp_path, kept):
    size = 8 * 1024 * 1024
    phone = ErasablePhone(names=("cache",), size=size)
    done = size // 4 if kept == "middle" else size - SS
    phone.erase = lambda name: bytes(done) + b"\xa5" * (size - done)
    with pytest.raises(MtkError, match="still holds data"):
        backend(phone, tmp_path).erase_partition("cache", ignore)


def test_a_large_partition_is_sampled_rather_than_read_whole(tmp_path):
    phone = ErasablePhone(names=("userdata",), size=16 * 1024 * 1024)
    sizes = []

    def run(argv, **kwargs):
        result = phone(argv, **kwargs)
        if argv[1] == "r":
            sizes.append(Path(argv[3]).stat().st_size)
        return result

    backend(run, tmp_path).erase_partition("userdata", ignore)
    assert sizes == [1024 * 1024] * 3


PROTECTED = ["preloader", "nvram", "nvdata", "protect1", "protect2", "nvcfg",
             "proinfo", "seccfg"]


@pytest.mark.parametrize("name", [
    *PROTECTED, "nvram_a", "NVRAM", "frp", "persist", "boot", "super", "vbmeta", "gpt",
    "cache,nvram", "cache ", "", "Cache"])
def test_erase_refuses_everything_off_the_safe_list(tmp_path, name):
    phone = ErasablePhone(names=("cache", *PROTECTED, "frp", "persist", "boot"), size=SS)
    with pytest.raises(MtkError, match="not allowed"):
        backend(phone, tmp_path).erase_partition(name, ignore)
    with pytest.raises(MtkError, match="not allowed"):
        backend(phone, tmp_path).erasable(["cache", name])
    assert phone.calls == []


def test_erase_is_disabled_by_default(tmp_path):
    phone = ErasablePhone()
    device = backend(phone, tmp_path, allow_write=False)
    with pytest.raises(MtkError, match="disabled"):
        device.erase_partition("cache", ignore)
    with pytest.raises(MtkError, match="disabled"):
        device.erasable(["cache"])
    assert phone.calls == []


def test_erasable_tells_what_the_phone_has_without_erasing(tmp_path):
    phone = ErasablePhone(names=("boot", "userdata"))
    assert backend(phone, tmp_path).erasable(["cache", "userdata"]) == ["userdata"]
    assert phone.calls == [("gpt", phone.calls[0][1])]


def test_erasing_a_partition_the_phone_lacks_raises(tmp_path):
    phone = ErasablePhone(names=("boot",))
    with pytest.raises(MtkError, match="no partition"):
        backend(phone, tmp_path).erase_partition("cache", ignore)
    assert phone.did("e") == []


# --- what the pinned mtkclient really does (checked against its source) -------

def test_the_table_mtk_saves_for_emmc_lacks_its_last_sector():
    # mtk saves 33 sectors, but 128 entries end at sector 34. The missing entries
    # are unused, which the table's own checksum proves.
    full = make_gpt(count=128)
    assert len(full) == 34 * SS
    assert parse_gpt(full[:33 * SS]).partitions == {"boot": SIZE, "system": SIZE}


def test_a_missing_sector_that_held_a_partition_is_still_refused():
    names = [f"p{i}" for i in range(126)]  # reaches into the last sector
    with pytest.raises(MtkError, match="checksum"):
        parse_gpt(make_gpt(names, count=128)[:33 * SS])


class SessionMtk(FakeMtk):
    """Keeps its session like mtk: a ``.state`` file in the folder given to ``gpt``,
    else in the current one. Without it, a phone already running the DA is lost."""

    def __init__(self):
        super().__init__()
        self.phone_in_da = False

    def __call__(self, argv, **kwargs):
        folder = Path(argv[2] if argv[1] == "gpt" else kwargs["cwd"])
        if self.phone_in_da and not (folder / ".state").exists():
            return subprocess.CompletedProcess(argv, 1, "Please disconnect and reconnect.")
        (folder / ".state").write_text("{}")
        self.phone_in_da = True
        return super().__call__(argv, **kwargs)


def test_one_connection_serves_a_whole_backup_and_flash(tmp_path):
    image(tmp_path)
    phone = SessionMtk()
    engine = MtkEngine(backend(phone, tmp_path))
    saved = engine.backup([part("boot"), part("system")], ["boot", "system"],
                          str(tmp_path / "bk"), ignore)
    assert saved.ok, saved.error
    result = engine.flash([part("boot")], ["boot"], str(tmp_path), ignore)
    assert result.ok, result.error


def test_a_table_left_from_another_phone_is_never_used(fake, tmp_path):
    device = backend(fake, tmp_path)
    device.read_info()

    def silent(argv, **kwargs):  # exits with 0 but saves nothing
        return subprocess.CompletedProcess(argv, 0, "")

    device._run = silent
    with pytest.raises(MtkError, match="partition table"):
        device.read_info()


def test_a_failed_connection_forgets_the_old_session(tmp_path):
    # Otherwise the next phone is taken for the previous one until it is deleted by hand.
    state = tmp_path / "work" / ".state"
    state.parent.mkdir()
    state.write_text("{}")

    def lost(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 1, "no answer")

    with pytest.raises(MtkError):
        backend(lost, tmp_path).read_info()
    assert not state.exists()


@pytest.mark.parametrize("name", ["nvram", "nvdata", "proinfo", "seccfg", "protect1"])
def test_writing_a_protected_partition_is_refused(tmp_path, name):
    phone = ErasablePhone(names=(name,))
    with pytest.raises(MtkError, match="protected"):
        backend(phone, tmp_path).write_partition(name, image(tmp_path), SIZE, ignore)
    assert phone.calls == []


def with_state(fake, **state):
    """A later command of a session: mtk logs no chip, but its .state file has it."""
    def run(argv, **kwargs):
        Path(kwargs["cwd"], ".state").write_text(json.dumps(state))
        result = fake(argv, **kwargs)
        return subprocess.CompletedProcess(argv, result.returncode, "Handling da commands")
    return run


def test_the_chip_is_known_in_a_continued_session_too(fake, tmp_path):
    info = backend(with_state(fake, hwcode=0x766, flashtype="ufs"), tmp_path).read_info()
    assert info["hwcode"] == "0x766" and info["chipset"].startswith("MT6765")
    assert info["storage"].startswith("UFS") and "inferred" not in info["storage"]


def test_a_continued_session_with_a_damaged_state_has_no_chip(fake, tmp_path):
    info = backend(with_state(fake, hwcode="?"), tmp_path).read_info()
    assert info["chipset"] is None and "hwcode" not in info


def test_the_index_and_the_model_are_passed_to_mtk_once(fake, tmp_path):
    seen = []

    def run(argv, **kwargs):
        seen.append(kwargs["env"])
        return fake(argv, **kwargs)

    mtk = MtkBackend(["mtk"], str(tmp_path / "work"), run=run, loaders="index.json")
    mtk.set_model("SM-A145P")
    mtk.read_info()
    mtk.read_info()  # by now it may be another phone
    assert [env["SRYATOOL_LOADERS"] for env in seen] == ["index.json"] * 2
    assert [env.get("SRYATOOL_MODEL") for env in seen] == ["SM-A145P", None]


def loader_failure(argv, **kwargs):
    return subprocess.CompletedProcess(
        argv, 1, "CPU: MT6765(Helio)\nHW code: 0x766\nSryaTool error: none|0x766 MT6765\n")


def test_the_chip_is_shown_even_without_files_for_it(tmp_path):
    info = backend(loader_failure, tmp_path).read_info()
    assert info["chipset"] == "MT6765" and info["hwcode"] == "0x766"
    assert tr("loader_none").split("\n")[1] in info["loader_error"] and info["storage"] is None


def test_other_operations_fail_with_the_loader_problem(tmp_path):
    with pytest.raises(MtkError, match="0x766 MT6765") as caught:
        backend(loader_failure, tmp_path).list_partitions()
    assert tr("loader_none").split("\n")[1] in str(caught.value)


def test_the_chosen_files_are_reported(fake, tmp_path):
    def run(argv, **kwargs):
        result = fake(argv, **kwargs)
        result.stdout += "SryaTool files: DA.bin, pl.bin\n"
        return result

    assert backend(run, tmp_path).read_info()["loader_files"] == "DA.bin, pl.bin"


def test_waiting_for_the_phone_before_a_wipe_can_be_cancelled(tmp_path):
    mtk = MtkBackend([sys.executable, "-c", "import time; time.sleep(30)"],
                     str(tmp_path), allow_write=True)
    timer = threading.Timer(0.5, mtk.cancel_read)
    timer.start()
    started = time.monotonic()
    result = MtkEngine(mtk).wipe(["cache"], ignore)
    assert not result.ok and tr("status_cancelled") in result.error
    assert time.monotonic() - started < 10


def test_a_backup_read_in_progress_can_be_stopped(tmp_path):
    reading = threading.Event()

    def run(argv, **kwargs):
        if argv[1] == "gpt":
            return gpt_only(("boot",))(argv, **kwargs)
        reading.set()
        code = "import time; time.sleep(60)"
        return device._run_process([sys.executable, "-c", code], **kwargs)

    device = MtkBackend(["mtk"], str(tmp_path / "work"), run=run)
    threading.Thread(target=lambda: reading.wait(20) and (time.sleep(0.5), device.cancel_read()),
                     daemon=True).start()
    started = time.monotonic()
    with pytest.raises(ReadCancelled):
        device.read_partition("boot", str(tmp_path / "boot.bin"), lambda *a: None)
    assert time.monotonic() - started < 20


class ResettingMtk(FakeMtk):
    def __init__(self, output="Reset command was sent. Disconnect usb cable to power off."):
        super().__init__()
        self.output = output

    def __call__(self, argv, **kwargs):
        if argv[1] != "reset":
            return super().__call__(argv, **kwargs)
        self.calls.append("reset")
        return subprocess.CompletedProcess(argv, 0, self.output)


def test_restart_sends_only_a_reset_and_forgets_the_session(tmp_path):
    fake = ResettingMtk()
    phone = backend(fake, tmp_path, allow_write=False)  # it writes nothing
    state = Path(phone._work_dir, ".state")
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text("{}", encoding="utf-8")
    RealMtkEngine(phone).restart()
    assert fake.calls == ["reset"] and not state.exists()


def test_a_restart_that_mtk_does_not_confirm_raises(tmp_path):
    with pytest.raises(MtkError):
        backend(ResettingMtk("DA error"), tmp_path).restart()


def test_waiting_for_a_phone_to_restart_can_be_cancelled(tmp_path):
    phone = MtkBackend([sys.executable, "-c", "import time; time.sleep(30)"], str(tmp_path))
    threading.Timer(0.5, phone.cancel_read).start()
    with pytest.raises(ReadCancelled):
        phone.restart()
