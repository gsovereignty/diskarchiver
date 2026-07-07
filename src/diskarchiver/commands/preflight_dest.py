"""``preflight-dest`` verb — destination conformance preflight (FR-I7/I8, D2-20).

Probes a runtime destination mount against the NFR-10 capability set (via
``Platform.probe_destination``), applies the D2-20 fatal-vs-degrade verdict in
core (the Architectural Responsibility Map: probe = Platform, verdict = core),
persists the full capability set + verdict to the ``events`` table (FR-I7), and
HARD-BLOCKS — a non-zero ``ClickException`` — on any FATAL failure. The single
non-negotiable guarantee is FR-I8: ``staging/``, ``INGEST/`` and ``archive/``
share one filesystem (cross-directory atomic rename, no ``EXDEV``), so archive
materialization is a metadata-only rename and never a silent second copy.

``latest_preflight_verdict`` exposes the persisted verdict as the capture/ingest/
apply gate (02-12/02-13): those verbs refuse to run when the latest verdict for a
destination is ``fail`` or absent (FR-I8).

Delegator contract: ``cli.py`` (owned by 02-02) delegates to
``impl.run(config_path, dest, json_output)`` — this module owns only the
delegated ``run()`` and MUST NOT modify ``cli.py``.
"""

from __future__ import annotations

import dataclasses
import json
import os

import click

from .. import events
from . import open_catalog, resolve_platform

#: mtime granularity at or above this (seconds) is "coarse" and warns (D2-20).
_COARSE_MTIME_S = 1.0
#: NFR-10 conformance floors below which a path/component limit warns.
_COMPONENT_FLOOR = 255
_PATH_FLOOR = 4096

#: The D2-20 FATAL capability keys — a failure in ANY of these HARD-BLOCKS.
_FATAL_KEYS = ("same_filesystem", "basic_rw", "free_bytes")


def _verdict(caps) -> tuple[list[str], list[str]]:
    """Return ``(fatal_failures, warnings)`` for a capability set (D2-20).

    FATAL: cross-directory atomic rename / no EXDEV (``same_filesystem``, FR-I8),
    basic create/rename/delete (``basic_rw``), and free-space reporting
    (``free_bytes is not None``). Everything else is a warn-and-degrade signal
    and NEVER changes the verdict.
    """
    fatal: list[str] = []
    if not caps.same_filesystem:
        fatal.append("same_filesystem")
    if not caps.basic_rw:
        fatal.append("basic_rw")
    if caps.free_bytes is None:
        fatal.append("free_bytes")

    warnings: list[str] = []
    if not caps.birthtime_settable:
        warnings.append("birthtime_settable")
    if caps.case_sensitive is False:
        warnings.append("case_sensitive")
    if caps.mtime_granularity_s is not None and caps.mtime_granularity_s >= _COARSE_MTIME_S:
        warnings.append("mtime_granularity_s")
    if caps.max_component_bytes is not None and caps.max_component_bytes < _COMPONENT_FLOOR:
        warnings.append("max_component_bytes")
    if caps.max_path_bytes is not None and caps.max_path_bytes < _PATH_FLOOR:
        warnings.append("max_path_bytes")
    if caps.filename_ok is False:
        warnings.append("filename_ok")
    if caps.small_files_per_s is None:
        warnings.append("small_files_per_s")
    for err in caps.probe_errors:
        warnings.append(f"probe_error: {err}")

    return fatal, warnings


def _status_for(key: str, fatal: list[str], warnings: list[str]) -> str:
    if key in _FATAL_KEYS:
        return "FAIL" if key in fatal else "OK"
    return "WARN" if key in warnings else "OK"


def _render(dest: str, detail: dict, fatal: list[str], warnings: list[str]) -> list[str]:
    """Width-aligned plain report (status ethos, D2-17) — one row per capability."""
    rows = [("CAPABILITY", "CLASS", "OBSERVED", "STATUS")]
    for key in (
        "same_filesystem",
        "basic_rw",
        "free_bytes",
        "birthtime_settable",
        "case_sensitive",
        "mtime_granularity_s",
        "max_component_bytes",
        "max_path_bytes",
        "filename_ok",
        "small_files_per_s",
    ):
        cls = "FATAL" if key in _FATAL_KEYS else "DEGRADE"
        rows.append((key, cls, str(detail[key]), _status_for(key, fatal, warnings)))

    widths = [max(len(r[i]) for r in rows) for i in range(4)]
    lines = [f"preflight-dest: {dest}"]
    lines += ["  ".join(r[i].ljust(widths[i]) for i in range(4)) for r in rows]
    lines.append(f"VERDICT: {detail['verdict'].upper()}")
    if warnings:
        lines.append(f"warnings ({len(warnings)}): " + ", ".join(warnings))
    if fatal:
        lines.append("FATAL: " + ", ".join(fatal))
    return lines


def run(config_path: str | None, dest: str, json_output: bool = False) -> list[str]:
    """Probe ``dest``, persist the FR-I7 verdict, and HARD-BLOCK the fatal set.

    Emits the ``preflight-dest`` event BEFORE deciding the exit so a fail is always
    audited, then raises ``click.ClickException`` (non-zero) when the verdict is
    ``fail`` — gating downstream capture/ingest/apply (FR-I8).
    """
    dest_abs = os.path.abspath(dest)
    _cfg, conn = open_catalog(config_path)
    try:
        platform = resolve_platform()
        caps = platform.probe_destination(dest_abs)

        fatal, warnings = _verdict(caps)
        verdict = "fail" if fatal else "pass"

        detail = dataclasses.asdict(caps)
        # probe_errors is a tuple → make it an explicit JSON list.
        detail["probe_errors"] = list(caps.probe_errors)
        detail["verdict"] = verdict
        detail["fatal_failures"] = fatal
        detail["warnings"] = warnings

        # FR-I7: the persisted event is the authority that gates ingest. Emit
        # BEFORE deciding exit so a fail is always audited (dual-write, then commit).
        events.emit(conn, "preflight-dest", dest_abs, detail)
        conn.commit()

        report = [json.dumps(detail)] if json_output else _render(dest_abs, detail, fatal, warnings)

        if verdict == "fail":
            hint = ""
            if "same_filesystem" in fatal:
                hint = (
                    " — cross-directory rename raised EXDEV: staging/, INGEST/ and "
                    "archive/ are NOT on one filesystem (FR-I8); materialization "
                    "cannot be an atomic rename."
                )
            raise click.ClickException(
                f"preflight-dest FAILED for {dest_abs}: fatal capabilities "
                f"[{', '.join(fatal)}]{hint} Fix the destination before "
                f"capture/ingest/apply."
            )
        return report
    finally:
        conn.close()


def latest_preflight_verdict(conn, dest: str) -> dict:
    """Return the most recent ``preflight-dest`` verdict detail for ``dest``, or ``{}``.

    Mirrors ``scan._latest_attach_session``: the gate helper capture/ingest/apply
    import to refuse a destination whose latest verdict is ``fail`` OR absent
    (an un-probed destination returns ``{}`` — the gate treats absence as refuse,
    FR-I8). The lookup keys on the absolute destination path used at emit time.
    """
    row = conn.execute(
        "SELECT detail FROM events WHERE kind='preflight-dest' AND subject=? "
        "ORDER BY id DESC LIMIT 1",
        (os.path.abspath(dest),),
    ).fetchone()
    if row is None or row[0] is None:
        return {}
    try:
        return json.loads(row[0])
    except (TypeError, ValueError):
        return {}
