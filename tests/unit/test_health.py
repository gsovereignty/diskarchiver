"""Unit tests for the two-profile drive-health monitor + SMART tri-state (FR-D5).

Covers B1/Q-1 and CONTEXT D-09/D-10/D-11:
  * the ``default`` (rotational/flash) profile trips on the consecutive-error run,
    the 300 s catastrophic single-read timeout, and the ≥5 consecutive >30 s
    slow-read retry-storm, but NOT on an isolated below-threshold error or a
    single marginal slow read;
  * the ``optical`` profile is latency/timeout-dominated — the ≥3 consecutive
    >30 s retry-storm signature (and the 60 s single-sector timeout) trip, while a
    uniformly slow-but-healthy DVD read does not;
  * SMART ``unavailable`` is NEVER interpreted as healthy (G-13); only ``passed`` is;
  * a session-scoped waiver (``accept_risk``) suppresses the halt, and a freshly
    constructed monitor (a fresh attach) re-arms full monitoring (D-10).
"""

from __future__ import annotations

from diskarchiver.scan import health


# ── profile selection by media_kind (D-09) ─────────────────────────────────────
def test_profile_selected_by_media_kind():
    assert health.HealthMonitor("rotational").profile_name == "default"
    assert health.HealthMonitor("flash").profile_name == "default"
    assert health.HealthMonitor("optical").profile_name == "optical"
    # an unknown/virtual media kind falls back to the safe default profile.
    assert health.HealthMonitor("virtual").profile_name == "default"


# ── default profile: consecutive-error run threshold ───────────────────────────
def test_default_below_threshold_isolated_errors_do_not_trip():
    mon = health.HealthMonitor("flash")
    # Four consecutive read errors (below the baked halt=5) must NOT trip suspect;
    # these are FR-S4 isolated read errors, not a health fault.
    for _ in range(4):
        mon.observe(0.01, errno=5)
    assert not mon.should_halt()
    assert mon.verdict() == "ok"


def test_default_at_threshold_consecutive_errors_trip():
    mon = health.HealthMonitor("flash")
    for _ in range(5):
        mon.observe(0.01, errno=5)
    assert mon.should_halt()
    assert mon.verdict() == "suspect"
    assert mon.trip_reason is not None


def test_default_consecutive_run_resets_on_clean_read():
    mon = health.HealthMonitor("flash")
    for _ in range(4):
        mon.observe(0.01, errno=5)
    mon.observe(0.01, errno=None)  # a clean read breaks the run
    for _ in range(4):
        mon.observe(0.01, errno=5)
    assert not mon.should_halt()


def test_default_single_read_timeout_trips():
    mon = health.HealthMonitor("flash")
    # A catastrophic single hang past the 300 s ceiling still trips immediately.
    mon.observe(301.0, errno=None)
    assert mon.should_halt()
    assert mon.verdict() == "suspect"
    assert mon.trip_reason == "single-read-timeout>300s"


# ── default profile: graduated retry-storm (slow-read run) ──────────────────────
def test_default_isolated_slow_read_does_not_trip():
    mon = health.HealthMonitor("flash")
    # One marginal read between the 30 s slow threshold and the 300 s hang ceiling
    # is NOT a fault on aging-but-recoverable media — it must not trip.
    mon.observe(31.0, errno=None)
    assert not mon.should_halt()
    assert mon.verdict() == "ok"


def test_default_fast_read_resets_slow_run():
    mon = health.HealthMonitor("flash")
    for _ in range(4):
        mon.observe(31.0, errno=None)  # four slow reads, still below halt=5
    mon.observe(1.0, errno=None)  # a fast read breaks the consecutive-slow run
    for _ in range(4):
        mon.observe(31.0, errno=None)
    assert not mon.should_halt()
    assert mon.verdict() == "ok"


def test_default_consecutive_slow_run_trips_retry_storm():
    mon = health.HealthMonitor("flash")
    for _ in range(5):
        mon.observe(31.0, errno=None)  # 5 slow reads in a row = retry storm
    assert mon.should_halt()
    assert mon.verdict() == "suspect"
    assert mon.trip_reason == "retry-storm>=5x>30s"


# ── optical profile: latency/timeout dominated (Pitfall 6, G-24) ────────────────
def test_optical_retry_storm_signature_trips():
    mon = health.HealthMonitor("optical")
    for _ in range(3):
        mon.observe(31.0)  # ≥3 consecutive reads each >30 s = retry storm
    assert mon.should_halt()
    assert mon.verdict() == "suspect"


def test_optical_uniformly_slow_but_healthy_does_not_trip():
    mon = health.HealthMonitor("optical")
    # A slow (but non-storming) DVD: every read is slow-ish yet under the 30 s
    # slow-read threshold — must NOT be mistaken for a failing disc.
    for _ in range(50):
        mon.observe(10.0)
    assert not mon.should_halt()
    assert mon.verdict() == "ok"


def test_optical_single_sector_timeout_trips():
    mon = health.HealthMonitor("optical")
    mon.observe(61.0)  # one sector past the 60 s ceiling
    assert mon.should_halt()


def test_optical_consecutive_slow_run_resets_on_fast_read():
    mon = health.HealthMonitor("optical")
    mon.observe(31.0)
    mon.observe(31.0)
    mon.observe(1.0)  # a fast read breaks the consecutive-slow run
    mon.observe(31.0)
    mon.observe(31.0)
    assert not mon.should_halt()


# ── SMART tri-state: 'unavailable' is NEVER healthy (D-11 / G-13) ───────────────
def test_smart_unavailable_is_never_healthy():
    assert health.smart_is_healthy(health.SMART_PASSED) is True
    assert health.smart_is_healthy(health.SMART_UNAVAILABLE) is False
    assert health.smart_is_healthy(health.SMART_PREFAIL) is False


def test_smart_prefail_gates_scan_but_unavailable_does_not():
    assert health.smart_blocks_scan(health.SMART_PREFAIL) is True
    assert health.smart_blocks_scan(health.SMART_UNAVAILABLE) is False
    assert health.smart_blocks_scan(health.SMART_PASSED) is False


# ── session-scoped waiver (D-10): suppress halt; fresh monitor re-arms ──────────
def test_waiver_suppresses_halt_and_fresh_monitor_rearms():
    waived = health.HealthMonitor("flash", accept_risk=True)
    for _ in range(10):
        waived.observe(0.01, errno=5)
    waived.observe(120.0)  # even a blatant timeout is suppressed this session
    assert not waived.should_halt()

    # A freshly constructed monitor (a fresh attach) re-arms full monitoring.
    rearmed = health.HealthMonitor("flash")
    for _ in range(5):
        rearmed.observe(0.01, errno=5)
    assert rearmed.should_halt()
