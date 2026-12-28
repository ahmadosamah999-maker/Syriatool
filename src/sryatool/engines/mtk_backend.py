"""Placeholder for the real mtkclient adapter. Contains no code yet.

TODO: on the Windows build machine, implement ``MtkBackend`` (see
``mtk_engine``) here, against the installed mtkclient version:

* ``read_info`` returns "chipset" and "storage", optionally "brand"/"model".
* ``read_partition`` and ``write_partition`` raise on any failure, including
  the cases where mtkclient only returns False or logs an error.
* ``preloader`` lives in a boot region, not the user area: check how the
  installed version addresses it before enabling dead-boot writes.

Verify on real hardware; the engine tests use fake backends only.
"""
