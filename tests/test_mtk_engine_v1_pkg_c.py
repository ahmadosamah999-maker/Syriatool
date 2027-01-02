"""Package C acceptance tests: SYRIATOOL_MTK_BACKUP, encrypted NV restore guard & authorized MTK/Infinix FRP."""

from __future__ import annotations

from pathlib import Path

import pytest

from sryatool.mtk.errors import MtkEngineError, MtkErrorCode, VerificationOutcome
from sryatool.mtk.nv.service import (
    DeviceBinding,
    create_structured_backup,
    decrypt_sensitive_bytes,
    diagnose_nv_partitions,
    validate_nv_restore,
    verify_backup,
)
from sryatool.mtk.operations.frp_service import execute_authorized_mtk_frp, is_transsion_brand


def _binding(fp: str = "dev-fp-001", hw: str = "0x0707", model: str = "Infinix X6833B") -> DeviceBinding:
    return DeviceBinding(
        device_fingerprint=fp,
        hw_code=hw,
        soc_model="MT6789",
        device_model=model,
        storage_type="UFS",
        partition_map_hash="a" * 64,
    )


def test_structured_backup_separates_firmware_and_encrypts_nv_data(tmp_path: Path) -> None:
    bind = _binding()
    key = b"K" * 32
    boot_raw = b"ANDROID!" + b"\x11" * 2048
    nvram_raw = b"NVRAM_CALIBRATION_ORIGINAL" * 32

    root = Path(
        create_structured_backup(
            str(tmp_path),
            bind,
            chip_info={"hw_code": "0x0707"},
            device_info={"model": "Infinix X6833B"},
            connection_report={"mode": "DA Session"},
            partition_map=[
                {"PartitionName": "boot", "StartAddress": "0x100000", "PartitionSize": "0x808"},
                {"PartitionName": "nvram", "StartAddress": "0x200000", "PartitionSize": "0x340"},
            ],
            partition_blobs={"boot": boot_raw, "nvram": nvram_raw},
            encryption_key=key,
        )
    )

    assert (root / "DEVICE_INFO" / "chip_info.json").is_file()
    assert (root / "PARTITION_MAP" / "partition_map.json").is_file()
    assert (root / "FIRMWARE" / "boot.bin").read_bytes() == boot_raw

    enc_path = root / "DEVICE_DATA" / "nvram.bin.enc"
    enc_blob = enc_path.read_bytes()
    assert b"NVRAM_CALIBRATION_ORIGINAL" not in enc_blob
    assert decrypt_sensitive_bytes(enc_blob, key) == nvram_raw

    ver = verify_backup(str(root))
    assert ver.outcome is VerificationOutcome.SUCCESS_VERIFIED
    assert len(ver.verified_files) == 2

    tampered = bytearray(enc_blob)
    tampered[-1] ^= 0xFF
    enc_path.write_bytes(bytes(tampered))
    ver_bad = verify_backup(str(root))
    assert ver_bad.outcome is VerificationOutcome.FAILED
    assert ver_bad.errors[0].code is MtkErrorCode.IMAGE_HASH_MISMATCH
    with pytest.raises(MtkEngineError) as exc:
        decrypt_sensitive_bytes(bytes(tampered), key)
    assert exc.value.detail.code is MtkErrorCode.IMAGE_HASH_MISMATCH


def test_nv_restore_blocks_different_device_and_requires_explicit_consent(tmp_path: Path) -> None:
    orig = _binding(fp="phone-A", hw="0x1208", model="Infinix NOTE 30")
    other = _binding(fp="phone-B", hw="0x1208", model="Infinix NOTE 30")

    root = create_structured_backup(
        str(tmp_path),
        orig,
        chip_info={},
        device_info={},
        connection_report={},
        partition_map=[],
        partition_blobs={"nvram": b"NV" * 64},
    )

    cross = validate_nv_restore(root, other, user_confirmed_risk=True)
    assert not cross.allowed
    assert cross.errors[0].code is MtkErrorCode.FIRMWARE_COMPATIBILITY_FAILED

    no_consent = validate_nv_restore(root, orig, user_confirmed_risk=False)
    assert not no_consent.allowed
    assert no_consent.errors[0].code is MtkErrorCode.OPERATION_CANCELLED

    ok = validate_nv_restore(root, orig, user_confirmed_risk=True)
    assert ok.allowed and not ok.errors


def test_nv_diagnostics_reports_present_missing_and_protected() -> None:
    diag = diagnose_nv_partitions(["boot", "nvram", "nvdata", "proinfo"], unreadable_partitions=["proinfo"])
    assert set(diag.present_nv_partitions) == {"nvram", "nvdata", "proinfo"}
    assert diag.missing_common_nv == ("persist",)
    assert diag.protected_or_unreadable == ("proinfo",)
    assert diag.healthy is False


def test_authorized_mtk_and_infinix_frp_workflow_with_blank_check_and_auth_honesty() -> None:
    assert is_transsion_brand("Infinix") and is_transsion_brand("Tecno") and not is_transsion_brand("Samsung")

    r_no_own = execute_authorized_mtk_frp(
        available_partitions=["boot", "frp"],
        customer_ownership_confirmed=False,
        brand="Infinix",
        erase_fn=lambda _p: True,
        blank_check_fn=lambda _p: True,
    )
    assert r_no_own.outcome is VerificationOutcome.FAILED

    r_cloud = execute_authorized_mtk_frp(
        available_partitions=["boot", "frp"],
        customer_ownership_confirmed=True,
        brand="Infinix",
        cloud_anti_theft_locked=True,
        erase_fn=lambda _p: True,
        blank_check_fn=lambda _p: True,
    )
    assert r_cloud.errors[0].code is MtkErrorCode.AUTHENTICATION_REQUIRED

    r_sla = execute_authorized_mtk_frp(
        available_partitions=["boot", "frp"],
        customer_ownership_confirmed=True,
        brand="Infinix",
        sla_required=True,
        erase_fn=lambda _p: True,
        blank_check_fn=lambda _p: True,
    )
    assert r_sla.errors[0].code is MtkErrorCode.AUTHENTICATION_REQUIRED

    erased = []
    r_ok = execute_authorized_mtk_frp(
        available_partitions=["boot", "frp", "userdata"],
        customer_ownership_confirmed=True,
        brand="Infinix",
        erase_fn=lambda p: erased.append(p) or True,
        blank_check_fn=lambda p: p == "frp",
    )
    assert r_ok.outcome is VerificationOutcome.SUCCESS_VERIFIED
    assert r_ok.target_partition == "frp" and erased == ["frp"]
    assert r_ok.brand_scope == "Infinix/Transsion"

    r_bad_verify = execute_authorized_mtk_frp(
        available_partitions=["boot", "frp"],
        customer_ownership_confirmed=True,
        brand="Infinix",
        erase_fn=lambda _p: True,
        blank_check_fn=lambda _p: False,
    )
    assert r_bad_verify.outcome is VerificationOutcome.FAILED
    assert r_bad_verify.errors[0].code is MtkErrorCode.WRITE_VERIFICATION_FAILED
