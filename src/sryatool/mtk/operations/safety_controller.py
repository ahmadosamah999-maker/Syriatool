"""OperationSafetyController (Section 13) & Independent VerificationEngine (Section 14).

Enforces all 15 pre-write/pre-flash conditions before any write touches a device,
and evaluates independent post-operation verification into the 5 constitutional
outcomes (`SUCCESS_VERIFIED` .. `NOT_VERIFIED`).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sryatool.mtk.errors import MtkErrorCode, MtkErrorDetail, VerificationOutcome, make_error


@dataclass(frozen=True)
class PreWriteContext:
    """All 15 mandatory pre-write safety conditions (Section 13)."""

    device_identity_confirmed: bool = False
    chip_and_board_compatible: bool = False
    connection_mode_valid: bool = False
    da_compatible_and_trusted: bool = False
    authorization_succeeded: bool = False
    firmware_compatible: bool = False
    partition_map_compatible: bool = False
    file_sizes_valid: bool = False
    file_hashes_valid: bool = False
    signatures_valid: bool = False
    bootloader_and_arb_understood: bool = False
    user_warned_data_loss: bool = False
    connection_and_power_stable: bool = False
    backup_required: bool = True
    backup_present: bool = False
    safe_abort_plan_ready: bool = True


@dataclass(frozen=True)
class SafetyDecision:
    allowed: bool
    passed_checks: tuple[str, ...] = ()
    failed_checks: tuple[str, ...] = ()
    blocking_errors: tuple[MtkErrorDetail, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "passed_count": len(self.passed_checks),
            "failed_checks": list(self.failed_checks),
            "blocking_errors": [e.code.value for e in self.blocking_errors],
        }


class OperationSafetyController:
    """Evaluates all 15 pre-write conditions and blocks writes if any required check fails."""

    @staticmethod
    def evaluate(ctx: PreWriteContext) -> SafetyDecision:
        rules: list[tuple[str, bool, MtkErrorCode]] = [
            ("device_identity_confirmed", ctx.device_identity_confirmed, MtkErrorCode.UNSUPPORTED_CHIP),
            ("chip_and_board_compatible", ctx.chip_and_board_compatible, MtkErrorCode.UNSUPPORTED_CHIP),
            ("connection_mode_valid", ctx.connection_mode_valid, MtkErrorCode.UNKNOWN_BOOT_MODE),
            ("da_compatible_and_trusted", ctx.da_compatible_and_trusted, MtkErrorCode.DA_NOT_COMPATIBLE),
            ("authorization_succeeded", ctx.authorization_succeeded, MtkErrorCode.AUTHENTICATION_REQUIRED),
            ("firmware_compatible", ctx.firmware_compatible, MtkErrorCode.FIRMWARE_COMPATIBILITY_FAILED),
            ("partition_map_compatible", ctx.partition_map_compatible, MtkErrorCode.PARTITION_MAP_MISMATCH),
            ("file_sizes_valid", ctx.file_sizes_valid, MtkErrorCode.FIRMWARE_COMPATIBILITY_FAILED),
            ("file_hashes_valid", ctx.file_hashes_valid, MtkErrorCode.IMAGE_HASH_MISMATCH),
            ("signatures_valid", ctx.signatures_valid, MtkErrorCode.FIRMWARE_SIGNATURE_INVALID),
            ("bootloader_and_arb_understood", ctx.bootloader_and_arb_understood, MtkErrorCode.FIRMWARE_COMPATIBILITY_FAILED),
            ("user_warned_data_loss", ctx.user_warned_data_loss, MtkErrorCode.OPERATION_CANCELLED),
            ("connection_and_power_stable", ctx.connection_and_power_stable, MtkErrorCode.USB_DISCONNECTED),
            ("safe_abort_plan_ready", ctx.safe_abort_plan_ready, MtkErrorCode.OPERATION_CANCELLED),
        ]
        if ctx.backup_required:
            rules.append(("backup_present", ctx.backup_present, MtkErrorCode.BACKUP_INCOMPLETE))

        passed: list[str] = []
        failed: list[str] = []
        errors: list[MtkErrorDetail] = []
        seen_codes: set[MtkErrorCode] = set()

        for name, ok, err_code in rules:
            if ok:
                passed.append(name)
            else:
                failed.append(name)
                if err_code not in seen_codes:
                    seen_codes.add(err_code)
                    errors.append(make_error(err_code, "pre_write_safety", raw_detail=f"Failed check: {name}"))

        return SafetyDecision(
            allowed=not failed,
            passed_checks=tuple(passed),
            failed_checks=tuple(failed),
            blocking_errors=tuple(errors),
        )


@dataclass(frozen=True)
class VerificationReport:
    outcome: VerificationOutcome
    summary: str
    warnings: tuple[str, ...] = ()
    errors: tuple[MtkErrorDetail, ...] = ()


class VerificationEngine:
    """Independent post-operation verification (Section 14). Progress=100% is never enough."""

    @staticmethod
    def verify_operation(
        *,
        transfer_completed: bool,
        expected_bytes: int | None = None,
        actual_bytes: int | None = None,
        expected_sha256: str | None = None,
        actual_sha256: str | None = None,
        readback_supported: bool = True,
        readback_ok: bool | None = None,
        boot_target: bool = False,
        device_booted: bool | None = None,
        partial_items: int = 0,
        warnings: tuple[str, ...] = (),
    ) -> VerificationReport:
        if not transfer_completed:
            return VerificationReport(
                outcome=VerificationOutcome.FAILED,
                summary="Transfer did not complete.",
                warnings=warnings,
                errors=(make_error(MtkErrorCode.WRITE_VERIFICATION_FAILED, "verify"),),
            )

        if expected_bytes is not None and actual_bytes is not None and actual_bytes != expected_bytes:
            return VerificationReport(
                outcome=VerificationOutcome.FAILED,
                summary=f"Byte size mismatch ({actual_bytes} != {expected_bytes}).",
                warnings=warnings,
                errors=(make_error(MtkErrorCode.WRITE_VERIFICATION_FAILED, "verify"),),
            )

        if expected_sha256 and actual_sha256 and expected_sha256.lower() != actual_sha256.lower():
            return VerificationReport(
                outcome=VerificationOutcome.FAILED,
                summary="SHA-256 verification mismatch.",
                warnings=warnings,
                errors=(make_error(MtkErrorCode.IMAGE_HASH_MISMATCH, "verify"),),
            )

        if readback_supported and readback_ok is False:
            return VerificationReport(
                outcome=VerificationOutcome.FAILED,
                summary="Independent readback verification failed.",
                warnings=warnings,
                errors=(make_error(MtkErrorCode.WRITE_VERIFICATION_FAILED, "verify"),),
            )

        if boot_target and device_booted is False:
            return VerificationReport(
                outcome=VerificationOutcome.FAILED,
                summary="Device failed to boot after operation.",
                warnings=warnings,
                errors=(make_error(MtkErrorCode.DEVICE_NOT_BOOTING, "verify"),),
            )

        if partial_items > 0:
            return VerificationReport(
                outcome=VerificationOutcome.PARTIAL,
                summary=f"Operation completed partially ({partial_items} item(s) skipped or protected).",
                warnings=warnings,
            )

        if (readback_supported and readback_ok is None) or (expected_sha256 and not actual_sha256):
            return VerificationReport(
                outcome=VerificationOutcome.NOT_VERIFIED,
                summary="Transfer finished, but independent verification was not performed.",
                warnings=warnings,
            )

        if warnings:
            return VerificationReport(
                outcome=VerificationOutcome.SUCCESS_WITH_WARNINGS,
                summary="Operation verified with warnings.",
                warnings=warnings,
            )

        return VerificationReport(
            outcome=VerificationOutcome.SUCCESS_VERIFIED,
            summary="Operation completed and independently verified.",
        )
