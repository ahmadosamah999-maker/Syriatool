"""Unit tests for the Workspace operation catalogue (no Qt needed)."""

from sryatool.ui import workspace_catalog as w


def test_categories_are_the_five_tabs():
    assert w.CATEGORIES == (w.INFO, w.FLASH, w.BACKUP, w.REBOOT, w.SECURITY)
    assert set(w.CATEGORY_LABELS) == set(w.CATEGORIES)


def test_every_operation_is_well_formed():
    for op in w.OPERATIONS:
        assert op.category in w.CATEGORIES, op.key
        assert op.platforms, op.key
        assert op.platforms <= set(w.ALL_PLATFORMS), op.key
        assert op.level in (w.SAFE, w.CAUTION, w.CONFIRM), op.key
        assert op.tag() == w.LEVEL_TAGS[op.level]


def test_keys_are_unique_and_indexed():
    keys = [op.key for op in w.OPERATIONS]
    assert len(keys) == len(set(keys))
    assert set(w.BY_KEY) == set(keys)


def test_platform_filtering_hides_unrelated_buttons():
    mtk = {op.key for op in w.operations_for(w.MTK)}
    adb = {op.key for op in w.operations_for(w.ADB)}
    # MTK (BROM) shows flashing and FRP, not ADB-only battery health.
    assert {"flash_firmware", "remove_frp", "partition_map"} <= mtk
    assert "battery_health" not in mtk
    # ADB shows diagnostics and FRP, not low-level flashing.
    assert {"battery_health", "remove_frp", "read_info"} <= adb
    assert "flash_firmware" not in adb


def test_categories_for_keeps_tab_order_and_drops_empty():
    assert w.categories_for(w.MTK) == w.CATEGORIES
    for platform in w.PLATFORMS:
        cats = w.categories_for(platform)
        assert list(cats) == [c for c in w.CATEGORIES if c in cats]
        for cat in cats:
            assert w.by_category(platform, cat), (platform, cat)


def test_every_security_operation_requires_confirmation():
    for op in w.OPERATIONS:
        if op.category == w.SECURITY:
            assert w.requires_confirmation(op), op.key
        else:
            assert not w.requires_confirmation(op), op.key


def test_model_gating():
    flash = w.BY_KEY["flash_firmware"]
    assert w.is_locked(flash, model_known=False)
    assert not w.is_locked(flash, model_known=True)
    assert not w.is_locked(w.BY_KEY["read_info"], model_known=False)


def test_frp_is_present_and_gated():
    frp = w.BY_KEY["remove_frp"]
    assert frp.category == w.SECURITY
    assert w.requires_confirmation(frp)
    # FRP works across the engines the approved scope lists.
    assert {w.MTK, w.QCOM, w.SPD, w.SAMSUNG, w.ADB} <= frp.platforms


def test_catalogue_excludes_forbidden_identity_operations():
    blob = " ".join(f"{op.key} {op.label.lower()}" for op in w.OPERATIONS)
    for forbidden in ("write_imei", "imei_write", "repair_imei",
                      "write_nvram", "nvram_write", "preloader", "proinfo"):
        assert forbidden not in blob, forbidden


def test_mtp_reads_and_opens_a_browser_but_cannot_reboot_or_flash():
    mtp = {op.key for op in w.operations_for(w.MTP)}
    assert {"read_info", "save_report", "open_youtube", "open_chrome"} <= mtp
    # A running phone with no debugging cannot be rebooted or flashed over MTP.
    assert not ({"reboot_system", "factory_reset", "flash_firmware", "remove_frp"} & mtp)
    assert w.categories_for(w.MTP) == (w.INFO,)
