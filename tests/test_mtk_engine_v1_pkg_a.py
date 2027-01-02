"""Package A acceptance tests for SYRIATOOL — MTK ENGINE V1.0 (Sections 3, 4, 5, 17, 18, 23)."""

from __future__ import annotations

import json
from pathlib import Path

from sryatool.mtk import (
    CapabilityState,
    DaGeneration,
    FieldSource,
    MtkBootMode,
    MtkChipIdentifier,
    MtkConnectionStatus,
    MtkErrorCode,
    MtkUsbDetector,
    ProvenanceField,
    VerificationOutcome,
    build_connection_report,
    build_usb_record,
    classify_mtk_log_error,
    make_error,
    save_connection_report,
)


def test_all_18_error_codes_have_structured_arabic_english_and_recovery() -> None:
    assert len(MtkErrorCode) == 18
    for code in MtkErrorCode:
        detail = make_error(code, failed_stage="unit_test", log_ref="log#1")
        d = detail.to_dict()
        assert d["error_code"] == code.value
        assert d["message_ar"] and d["message_en"]
        assert d["safe_recovery_suggestion_ar"] and d["safe_recovery_suggestion_en"]
        assert d["failed_stage"] == "unit_test" and d["log_ref"] == "log#1"

    assert len(VerificationOutcome) == 5
    assert len(CapabilityState) == 7


def test_log_classifier_strips_ansi_and_identifies_sla_secure_boot_emi_and_usb() -> None:
    sla = classify_mtk_log_error("\x1b[31mSTATUS_SLA_REQUIRED (0x1D18)\x1b[0m", "da_auth")
    assert sla.code is MtkErrorCode.AUTHENTICATION_REQUIRED
    assert "\x1b" not in sla.raw_detail

    sec = classify_mtk_log_error("DAA_SIG_VERIFY_FAILED PK_HASH mismatch", "da_load")
    assert sec.code is MtkErrorCode.SECURE_BOOT_REJECTED

    emi = classify_mtk_log_error("EXT_RAM DRAM EMI initialization error", "storage_init")
    assert emi.code is MtkErrorCode.STORAGE_INITIALIZATION_FAILED

    drv = classify_mtk_log_error("No backend available (UsbDk missing)", "usb_open")
    assert drv.code is MtkErrorCode.DRIVER_NOT_FOUND


def test_usb_detector_groups_composite_device_and_tracks_mode_transitions() -> None:
    container = "{11111111-2222-3333-4444-555555555555}"
    parent = r"USB\VID_0E8D&PID_201D\0123456789"

    brom_missing = build_usb_record(
        r"USB\VID_0E8D&PID_0003\5&1A2B3C&0&2",
        parent_device_id=parent,
        container_id=container,
        hardware_ids=(r"USB\VID_0E8D&PID_0003&REV_0100",),
        friendly_name="MediaTek USB Port (COM44)",
        manufacturer="MediaTek Inc.",
        driver_name="",
        started=False,
        problem_code=28,
    )
    assert brom_missing.vid == 0x0E8D and brom_missing.pid == 0x0003
    assert brom_missing.revision == "0100" and brom_missing.com_port == "COM44"
    assert brom_missing.detected_mode is MtkBootMode.BROM
    assert brom_missing.connection_status is MtkConnectionStatus.DRIVER_MISSING

    preloader_ok = build_usb_record(
        r"USB\VID_0E8D&PID_2000\5&1A2B3C&0&2",
        parent_device_id=parent,
        container_id=container,
        hardware_ids=(r"USB\VID_0E8D&PID_2000&REV_0100",),
        friendly_name="MediaTek Preloader USB VCOM (COM45)",
        manufacturer="MediaTek Inc.",
        driver_name="usb2ser.inf",
        driver_provider="MediaTek Inc.",
        driver_version="3.0.1504.0",
        started=True,
        problem_code=0,
    )
    assert preloader_ok.detected_mode is MtkBootMode.PRELOADER
    assert preloader_ok.connection_status is MtkConnectionStatus.CONNECTED

    mtp_iface = build_usb_record(
        r"USB\VID_0E8D&PID_201D&MI_00\6&998877&0&0000",
        parent_device_id=parent,
        container_id=container,
        hardware_ids=(r"USB\VID_0E8D&PID_201D&REV_0223&MI_00",),
        compatible_ids=(r"USB\Class_06&SubClass_01&Prot_01",),
        friendly_name="Infinix NOTE 30",
        started=True,
    )
    adb_iface = build_usb_record(
        r"USB\VID_0E8D&PID_201D&MI_01\6&998877&0&0001",
        parent_device_id=parent,
        container_id=container,
        hardware_ids=(r"USB\VID_0E8D&PID_201D&REV_0223&MI_01",),
        compatible_ids=(r"USB\Class_FF&SubClass_42&Prot_01",),
        friendly_name="Android Composite ADB Interface",
        driver_name="android_winusb.inf",
        driver_provider="Google",
        driver_version="11.0.0.0",
        started=True,
    )

    snaps = iter([[brom_missing], [preloader_ok], [mtp_iface, adb_iface], []])
    detector = MtkUsbDetector(enum_fn=lambda: next(snaps))

    ev1 = detector.poll()
    assert len(ev1) == 1 and ev1[0].kind == "Connected"
    assert ev1[0].session.detected_mode is MtkBootMode.BROM
    assert ev1[0].session.connection_status is MtkConnectionStatus.DRIVER_MISSING

    ev2 = detector.poll()
    assert len(ev2) == 1 and ev2[0].kind == "InterfaceChanged"
    assert ev2[0].previous_mode is MtkBootMode.BROM
    assert ev2[0].session.detected_mode is MtkBootMode.PRELOADER
    assert ev2[0].session.com_ports == ("COM45",)

    ev3 = detector.poll()
    assert len(ev3) == 1 and ev3[0].kind == "InterfaceChanged"
    assert ev3[0].session.detected_mode is MtkBootMode.ANDROID_ADB
    assert len(ev3[0].session.interfaces) == 2

    ev4 = detector.poll()
    assert len(ev4) == 1 and ev4[0].kind == "Disconnected"


def test_chip_identifier_enforces_strict_provenance_and_never_fakes_direct_reads() -> None:
    ident = MtkChipIdentifier()

    empty_pf = ProvenanceField("", FieldSource.DIRECT_CHIP_READ)
    assert empty_pf.source is FieldSource.UNKNOWN and not empty_pf.is_direct_read

    log = (
        "HW code: 0x0707\n"
        "HW subcode: 0x8a00\n"
        "HW ver: 0xca00\n"
        "SW ver: 0x0000\n"
        "MEID: 0x1122334455667788\n"
        "SBC: True SLA: True DAA: True\n"
    )
    chip = ident.identify(boot_mode=MtkBootMode.BROM, log_text=log)

    assert chip.hardware_code.value == "0x0707"
    assert chip.hardware_code.source is FieldSource.DIRECT_CHIP_READ
    assert chip.hardware_subcode.source is FieldSource.DIRECT_CHIP_READ
    assert chip.chip_id.value == "0x1122334455667788"

    assert "MT6768" in (chip.soc_model.value or "")
    assert chip.soc_model.source is FieldSource.LOCAL_DATABASE_MATCH
    assert chip.soc_model.is_direct_read is False
    assert chip.da_generation.value == DaGeneration.XFLASH_V5.value
    assert chip.da_generation.source is FieldSource.LOCAL_DATABASE_MATCH

    assert chip.storage_type.value == "eMMC"
    assert chip.storage_type.source is FieldSource.INFERRED

    assert chip.security_state.source is FieldSource.DIRECT_CHIP_READ
    assert "SLA=ON" in (chip.security_state.value or "")
    assert "Authorization Required" in (chip.authorization_state.value or "")

    assert chip.device_model.source is FieldSource.UNKNOWN
    assert chip.model_verification_status == "Pending Verification"


def test_connection_report_saves_json_and_txt_non_destructively(tmp_path: Path) -> None:
    rec = build_usb_record(
        r"USB\VID_0E8D&PID_2001\5&1A2B3C&0&2",
        parent_device_id=r"USB\ROOT_HUB30\4&1234",
        container_id="{AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE}",
        hardware_ids=(r"USB\VID_0E8D&PID_2001&REV_0100",),
        friendly_name="MediaTek DA USB VCOM (COM44)",
        manufacturer="MediaTek Inc.",
        driver_name="usb2ser.inf",
        driver_provider="MediaTek Inc.",
        driver_version="3.0.1504.0",
        started=True,
    )
    detector = MtkUsbDetector(enum_fn=lambda: [rec])
    session = detector.poll()[0].session
    chip = MtkChipIdentifier().identify(
        boot_mode=session.detected_mode,
        hw_code=0x1208,
        storage_type_direct="UFS",
        da_generation_direct=DaGeneration.XML_V6.value,
        security_flags={"SBC": True, "SLA": False, "DAA": True},
    )
    err = make_error(MtkErrorCode.AUTHENTICATION_REQUIRED, "da_handshake")
    report = build_connection_report(
        session,
        chip,
        da_compatibility="Verified V6 Signed",
        partition_map_status="GPT Ready (52 partitions)",
        available_operations=("read_info", "partition_map", "backup_nv"),
        warnings=("Verify official Infinix DA V6 signature.",),
        errors=(err,),
        authorized=True,
        readable=True,
    )

    p_json1, p_txt1 = save_connection_report(report, str(tmp_path))
    p_json2, p_txt2 = save_connection_report(report, str(tmp_path))
    assert p_json1 != p_json2 and Path(p_json1).is_file() and Path(p_json2).is_file()

    loaded = json.loads(Path(p_json1).read_text(encoding="utf-8"))
    assert loaded["VID_PID"] == "0E8D:2001"
    assert loaded["DetectedBootMode"] == "DA Session"
    assert loaded["DAGeneration"] == "XML V6"
    assert "UFS [DA Read]" in loaded["StorageType"]
    assert loaded["Errors"][0]["error_code"] == "AUTHENTICATION_REQUIRED"
    assert "Identified" in loaded["CapabilityStates"] and "Readable" in loaded["CapabilityStates"]

    txt = Path(p_txt1).read_text(encoding="utf-8")
    assert "SYRIATOOL MTK CONNECTION REPORT" in txt
    assert "Direct Read Fields" in txt and "Database / Inferred" in txt
