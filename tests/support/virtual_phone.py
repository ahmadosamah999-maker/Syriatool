"""The state of one simulated phone, kept on disk so that a child process can share it."""

from __future__ import annotations

import json
from pathlib import Path

KIB = 1024
MIB = 1024 * KIB

FAULTS = (
    "tool_error",  # the tool exits non-zero when asked to change the phone
    "ignored",     # the tool says it worked, but nothing changed
    "partial",     # the tool says it worked, but only the first half changed
    "short_read",  # dumps are cut short
)


class VirtualPhone:
    """Partitions with contents, an identity, and a record of what tools did to them."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        meta = json.loads((self.folder / "phone.json").read_text(encoding="utf-8"))
        self.identity: dict = meta["identity"]
        self.sizes: dict[str, int] = meta["sizes"]
        self.fault: str | None = meta["fault"]

    @classmethod
    def create(cls, folder: Path, identity: dict, sizes: dict[str, int],
               fault: str | None = None) -> VirtualPhone:
        if fault is not None and fault not in FAULTS:
            raise ValueError(f"unknown fault: {fault}")
        folder.mkdir(parents=True)
        (folder / "phone.json").write_text(json.dumps(
            {"identity": identity, "sizes": sizes, "fault": fault}), encoding="utf-8")
        (folder / "events.jsonl").touch()
        for name, size in sizes.items():
            # Never blank, and different in every partition.
            pattern = f"<{name}>".encode()
            data = (pattern * (size // len(pattern) + 1))[:size]
            (folder / f"{name}.part").write_bytes(data)
        return cls(folder)

    def read(self, name: str) -> bytes:
        return (self.folder / f"{name}.part").read_bytes()

    def dump(self, name: str, offset: int = 0, length: int | None = None) -> bytes:
        """What a tool gets when it reads."""
        end = None if length is None else offset + length
        data = self.read(name)[offset:end]
        return data[:-1] if self.fault == "short_read" else data

    def is_blank(self, name: str) -> bool:
        return not any(self.read(name))

    def erase(self, name: str) -> bool:
        """False if the tool must report an error."""
        return self._change("erase", name, bytes(self.sizes[name]))

    def write(self, name: str, image: bytes) -> bool:
        return self._change("write", name, image)

    def _change(self, action: str, name: str, new: bytes) -> bool:
        self.record(action, name)
        if self.fault == "tool_error":
            return False
        if self.fault != "ignored":
            if self.fault == "partial":
                new = new[:len(new) // 2]
            old = self.read(name)
            (self.folder / f"{name}.part").write_bytes(new + old[len(new):])
        return True

    def command(self, *words: str) -> bool:
        """A state-changing command that is not a partition access."""
        self.record("command", *words)
        return self.fault != "tool_error"

    def record(self, *event: str) -> None:
        with open(self.folder / "events.jsonl", "a", encoding="utf-8") as handle:
            handle.write(json.dumps(event) + "\n")

    @property
    def changes(self) -> list[tuple[str, ...]]:
        """Every attempt to change the phone, in order, including failed ones."""
        lines = (self.folder / "events.jsonl").read_text(encoding="utf-8").splitlines()
        return [tuple(json.loads(line)) for line in lines]
