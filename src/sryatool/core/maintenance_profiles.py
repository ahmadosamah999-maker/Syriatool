"""A task that a button of quick_tools.json runs."""

from dataclasses import dataclass

from sryatool.engines import adb_engine, fastboot_engine

PLATFORMS = ("mtk", "spd", "adb", "fastboot")

COMMAND_RULES = {"adb": adb_engine.is_allowed, "fastboot": fastboot_engine.is_allowed}


@dataclass(frozen=True)
class Profile:
    id: str
    label: str
    description: str
    platform: str  # one of PLATFORMS
    action_type: str  # "erase" or "backup" (mtk, spd), or "commands" (adb, fastboot)
    target_partitions: tuple[str, ...] = ()
    commands: tuple[tuple[str, ...], ...] = ()  # arguments, one tuple per step
    requires_input: bool = False  # ask for the value of fastboot_engine.INPUT
    timeout: float = adb_engine.DEFAULT_TASK_TIMEOUT  # seconds for each command
