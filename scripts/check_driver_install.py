"""CI check on Windows: install the drivers in a folder as the app does, then audit."""

import sys

from sryatool.core.drivers import audit_windows_drivers, install_all_drivers


def main(folder: str) -> int:
    first = install_all_drivers(folder)
    print(first)
    second = install_all_drivers(folder)  # must be a no-op the second time
    print(second)
    status = {check.spec.id: check.status for check in audit_windows_drivers(folder).checks}
    print("usbdk:", status["usbdk"])
    good = first.ok and first.installed and second.already and not second.installed
    return 0 if good and status["usbdk"] == "installed" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
