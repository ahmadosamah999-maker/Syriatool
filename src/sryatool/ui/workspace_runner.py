"""Dispatch layer that runs the Workspace's maintenance operations.

The Security category of the Workspace is driven by the real maintenance
profiles (``config/maintenance_profiles.json``) and executed through the
existing ``MaintenanceService``, with its hardware-safety guards and
post-operation verification. This module is the thin, Qt-free seam between the
UI and that service, so the dispatch rules — which profiles a platform shows and
when customer-ownership confirmation is mandatory — are unit-testable on their
own.

It never reimplements any device logic: ``run_profile`` only enforces the
confirmation gate and then calls ``MaintenanceService.run`` unchanged.
"""

from __future__ import annotations

from collections.abc import Callable

# Words in a profile id (or an "erase" action) that make customer-ownership
# confirmation mandatory. Read-only/exit profiles (getvar, reboot) are exempt.
_CONFIRM_WORDS = ("frp", "unlock", "lock", "reset", "erase", "format", "wipe")


class ConfirmationRequired(Exception):
    """Raised when a confirm-gated profile is run without confirmed=True."""


def needs_confirmation(profile) -> bool:
    """True when the technician must confirm customer ownership before running.

    Every erase, and every command profile whose id names a destructive or
    security action (FRP, unlock/lock, reset, erase...), is gated. A pure
    read-info or exit/reboot profile is not.
    """
    if getattr(profile, "action_type", None) == "erase":
        return True
    pid = getattr(profile, "id", "")
    return any(word in pid for word in _CONFIRM_WORDS)


class WorkspaceRunner:
    """Runs maintenance profiles for the Workspace, reusing MaintenanceService."""

    def __init__(self, service, profiles, gate=None):
        self._service = service
        self._profiles = list(profiles)
        self._gate = gate          # LicenseClient (or any object with .authorize)

    def profiles_for(self, platform: str) -> list:
        """The maintenance profiles supported on this platform, in file order."""
        return [p for p in self._profiles if getattr(p, "platform", None) == platform]

    def by_id(self, profile_id: str):
        """The profile with this id, or None."""
        for profile in self._profiles:
            if getattr(profile, "id", None) == profile_id:
                return profile
        return None

    @staticmethod
    def needs_confirmation(profile) -> bool:
        return needs_confirmation(profile)

    def requires_license(self, profile) -> bool:
        """A paid/gated operation: the same set that needs ownership confirmation."""
        return needs_confirmation(profile)

    def run_profile(
        self,
        profile,
        *,
        confirmed: bool,
        token,
        device: str | None = None,
        gate=None,
        on_line: Callable[[str], None] = lambda _s: None,
        on_progress: Callable[[int], None] = lambda _p: None,
        on_phase: Callable[[str], None] = lambda _s: None,
        value: str = "",
    ):
        """Enforce confirmation + license authorization, then run via MaintenanceService.

        Order: (1) a confirm-gated profile run without ``confirmed`` raises
        ``ConfirmationRequired``; (2) a gated profile, when a license gate is
        configured, must be authorized by the server — ``gate.authorize`` raises
        ``LicenseError`` (no credits, expired, unreachable, ...) and nothing runs;
        (3) only then does the operation reach the device. Free profiles
        (getvar, reboot) skip both gates.
        """
        if needs_confirmation(profile) and not confirmed:
            raise ConfirmationRequired(getattr(profile, "id", "operation"))
        active_gate = gate if gate is not None else self._gate
        if self.requires_license(profile) and active_gate is not None:
            active_gate.authorize(getattr(profile, "id", ""), device)  # raises on refusal
        return self._service.run(
            profile, value, token, on_line, on_progress, on_phase)
