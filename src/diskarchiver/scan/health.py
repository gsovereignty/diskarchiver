"""Two-profile drive-health monitor + SMART tri-state interpretation (FR-D5).

The always-available primary health signal is the read-error/latency monitor
(G-13): SMART is best-effort and often absent, so a drive is watched during scan
by feeding the reader stage's per-read ``(latency, errno)`` samples to a
:class:`HealthMonitor`. The monitor selects a *profile* by ``media_kind`` and
trips ``suspect`` on the B1/Q-1 researched thresholds (baked in as config
defaults, D-15):

* ``default`` (rotational / flash) — error-count + graduated latency: a
  consecutive read-error run, a single read hung past the 300 s catastrophic
  timeout, or ≥5 consecutive reads each past the 30 s slow threshold (the
  retry-storm signature) trips a halt. Isolated below-threshold errors and a
  single marginal slow read do NOT trip (they are FR-S4 read errors).
* ``optical`` — latency/timeout dominated (Pitfall 6, G-24): a single sector
  past ~60 s, or ≥3 consecutive reads each past ~30 s (the retry-storm
  signature), trips a halt; correctable-retry error *counts* are excluded so a
  slow-but-healthy DVD does not read as failing.

A session-scoped waiver (``accept_risk``, D-10) suppresses the halt for this
monitor instance only; constructing a fresh monitor (a fresh attach) re-arms
full monitoring — the waiver is never a permanent per-drive disable.

SMART is interpreted as the tri-state ``passed`` | ``prefail`` | ``unavailable``.
``unavailable`` is NEVER mapped to healthy (D-11 / G-13): it means "no positive
signal, rely on the read-error monitor". ``prefail`` gates scanning behind
``--accept-risk``.
"""

from __future__ import annotations

from typing import Any

from ..config import Config

# SMART tri-state values — re-exported from the platform boundary (the single
# source of truth) so callers can use `health.SMART_*` without importing the
# adapter layer. 'unavailable' is NEVER healthy (D-11 / G-13).
from ..platform.base import SMART_PASSED, SMART_PREFAIL, SMART_UNAVAILABLE

__all__ = [
    "SMART_PASSED",
    "SMART_PREFAIL",
    "SMART_UNAVAILABLE",
    "HealthMonitor",
    "smart_is_healthy",
    "smart_blocks_scan",
]

# media_kind → profile fallback when no profile explicitly claims the kind.
_FALLBACK_PROFILE = "default"


def smart_is_healthy(status: str) -> bool:
    """Only an explicit SMART ``passed`` is healthy; ``unavailable`` never is (G-13)."""
    return status == SMART_PASSED


def smart_blocks_scan(status: str) -> bool:
    """True when SMART ``prefail`` must gate scanning behind ``--accept-risk`` (FR-D5)."""
    return status == SMART_PREFAIL


def _select_profile_name(media_kind: str, profiles: dict[str, dict[str, Any]]) -> str:
    """Return the profile whose ``media_kinds`` claim ``media_kind`` (else default)."""
    for name, prof in profiles.items():
        if media_kind in prof.get("media_kinds", []):
            return name
    return _FALLBACK_PROFILE if _FALLBACK_PROFILE in profiles else next(iter(profiles))


class HealthMonitor:
    """Per-drive read-error/latency monitor (one instance = one attach session).

    Fed per-read ``(latency_s, errno)`` samples from the reader stage via
    :meth:`observe`; :meth:`should_halt` becomes true once the selected profile's
    thresholds trip, at which point the caller halts THAT drive's pipeline and
    flags it ``suspect`` (D-12 — other concurrent drives are unaffected).
    """

    def __init__(
        self,
        media_kind: str,
        profiles: dict[str, dict[str, Any]] | None = None,
        *,
        accept_risk: bool = False,
    ) -> None:
        if profiles is None:
            profiles = Config().health_profiles
        self.media_kind = media_kind
        self.profile_name = _select_profile_name(media_kind, profiles)
        self._profile = profiles[self.profile_name]
        self._accept_risk = accept_risk
        self._consecutive_errors = 0
        self._consecutive_slow = 0
        self._tripped = False
        self._trip_reason: str | None = None

    # ── public API ─────────────────────────────────────────────────────────────
    @property
    def trip_reason(self) -> str | None:
        """The reason the monitor halted, or None if it has not tripped."""
        return self._trip_reason

    def should_halt(self) -> bool:
        """True once a fault has tripped (always False while waived, D-10)."""
        return self._tripped

    def verdict(self) -> str:
        """``'suspect'`` once tripped, else ``'ok'`` (feeds ``devices.health``)."""
        return "suspect" if self._tripped else "ok"

    def observe(self, latency_s: float, errno: int | None = None) -> None:
        """Record one read's latency (seconds) and errno (None = clean read).

        A session waiver (``accept_risk``) suppresses all trips for this monitor
        instance; a fresh monitor re-arms (D-10).
        """
        if self._accept_risk or self._tripped:
            return
        if self.profile_name == "optical":
            self._observe_optical(latency_s, errno)
        else:
            self._observe_default(latency_s, errno)

    # ── profile state machines ─────────────────────────────────────────────────
    def _observe_default(self, latency_s: float, errno: int | None) -> None:
        # Graduated latency model mirroring _observe_optical: a catastrophic
        # single hang trips immediately, while a slow-read retry-storm needs a
        # consecutive run before halting — one marginal sector is not a fault.
        timeout = self._profile.get("single_read_timeout_s", 300)
        if latency_s > timeout:
            self._trip(f"single-read-timeout>{timeout}s")
            return
        slow = self._profile.get("slow_read_threshold_s", 30)
        if latency_s > slow:
            self._consecutive_slow += 1
            slow_halt = self._profile.get("consecutive_slow_reads_halt", 5)
            if self._consecutive_slow >= slow_halt:
                self._trip(f"retry-storm>={slow_halt}x>{slow}s")
                return
        else:
            self._consecutive_slow = 0
        # Errno path (unchanged): a consecutive read-error run trips; any clean
        # read (errno None, which is also a fast read) resets both streaks.
        if errno is not None:
            self._consecutive_errors += 1
            halt = self._profile.get("consecutive_error_halt", 5)
            if self._consecutive_errors >= halt:
                self._trip(f"consecutive-read-errors>={halt}")
        else:
            self._consecutive_errors = 0

    def _observe_optical(self, latency_s: float, errno: int | None) -> None:
        # Optical is latency/timeout dominated; correctable-retry error counts are
        # excluded (exclude_correctable_retries), so errno does not drive the trip.
        sector_timeout = self._profile.get("single_sector_timeout_s", 60)
        if latency_s > sector_timeout:
            self._trip(f"optical-sector-timeout>{sector_timeout}s")
            return
        slow = self._profile.get("slow_read_threshold_s", 30)
        if latency_s > slow:
            self._consecutive_slow += 1
            halt = self._profile.get("consecutive_slow_reads_halt", 3)
            if self._consecutive_slow >= halt:
                self._trip(f"optical-retry-storm>={halt}x>{slow}s")
        else:
            self._consecutive_slow = 0

    def _trip(self, reason: str) -> None:
        self._tripped = True
        self._trip_reason = reason
