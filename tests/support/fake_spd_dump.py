"""A stand-in ``spd_dump`` program: ``python fake_spd_dump.py <phone folder> <spd_dump args>``.

It is a real child process because the app erases SPD phones by talking to a running
``spd_dump`` over stdin, a path that is not used when a ``run=`` function is injected.
"""

import sys
from pathlib import Path

from virtual_phone import MIB, VirtualPhone

_ARGUMENTS = {"partition_list": 1, "r": 2, "erase_part": 1, "read_part": 4, "reset": 0, "exit": 0}


def fail(message: str):
    print(message, flush=True)
    sys.exit(1)


def execute(phone: VirtualPhone, words: list[str]) -> None:
    command, args = words[0], words[1:]
    if command not in _ARGUMENTS or len(args) != _ARGUMENTS[command]:
        fail(f"unknown command: {' '.join(words)}")
    if command == "exit":
        sys.exit(0)
    if command == "partition_list":
        rows = "".join(f'<Partition id="{name}" size="{size // MIB}"/>'
                       for name, size in phone.sizes.items())
        Path(args[0]).write_text(f"<Partitions>{rows}</Partitions>", encoding="utf-8")
    elif command == "r":
        Path(args[1]).write_bytes(phone.dump(args[0]))
    elif command == "read_part":
        name, offset, length, target = args
        Path(target).write_bytes(phone.dump(name, int(offset, 0), int(length, 0)))
    elif command == "erase_part" and not phone.erase(args[0]):
        fail(f"erase {args[0]} failed")


def main() -> None:
    phone = VirtualPhone(Path(sys.argv[1]))
    args = sys.argv[2:]
    start = args.index("exec")
    fdl = [args[i + 2] for i, word in enumerate(args[:start]) if word == "fdl"]
    if fdl != phone.identity["fdl"]:
        fail(f"no answer: FDL sent to {fdl}, this chip needs {phone.identity['fdl']}")
    print(f"Chip: {phone.identity['chip']}", flush=True)
    actions = args[start + 1:]
    if not actions:
        for line in sys.stdin:
            words = line.split(maxsplit=1)
            if words:
                count = _ARGUMENTS.get(words[0], 0)
                # The last argument may be a path with spaces.
                execute(phone, line.strip().split(maxsplit=count))
        return
    while actions:
        size = 1 + _ARGUMENTS.get(actions[0], 0)
        execute(phone, actions[:size])
        actions = actions[size:]


if __name__ == "__main__":
    main()
