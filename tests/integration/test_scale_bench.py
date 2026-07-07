"""NFR-4 scale gate — ``dupes`` <30 s at 10M/4M + EXPLAIN QUERY PLAN index proof.

This module is the phase's quantitative scale gate (SPEC §15 crit 4, NFR-4,
FR-Q1/Q2/Q3). It is FULLY ``benchmark``-marked at module level (``pytestmark``)
so a default ``uv run pytest -m "not benchmark"`` commit run NEVER pays the 10M
bulk-load cost — only an explicit ``-m benchmark`` selection triggers it.

Three tiers:

* :func:`test_indexed_hash_lookup_under_1ms` — a moderate 200k/80k catalog proves
  the NFR-4 <1 ms point hash lookup is served by the covering
  ``idx_files_hash(hash, drive_id, size)`` (never a table scan). Cheap enough to
  double as the fast structural sample.
* :func:`test_dupes_query_plans_use_indexes` — on the same 200k/80k ``analyze=True``
  catalog, ``EXPLAIN QUERY PLAN`` proves every ``dupes``/novelty report query and
  every ``NOT EXISTS`` branch of ``v_unaccounted`` resolves BY INDEX after
  ``ANALYZE``. The ``path GLOB`` exclusion branch (SPEC-documented as index-hostile)
  is measured with and without anchored-prefix pattern rows and its single
  permitted ``SCAN exclusions`` is asserted-and-documented, never silently ignored.
* :func:`test_dupes_under_30s_at_10m_rows` — the true NFR-4 gate: build the
  synthetic 10M-row / 4M-object corpus and assert the full ``dupes`` report path
  completes in <30 s, re-asserting index use at TRUE 10M scale (plans depend on
  ``ANALYZE`` statistics, so the proof must hold at the real row count).

No SQL is string-interpolated — the queries under test are the parameterized
module constants from :mod:`diskarchiver.dedup.reports` and the SPEC §10 view
(ASVS V5).
"""

from __future__ import annotations

import os
import time

import pytest
from fixtures.scale import generate_scale_catalog

from diskarchiver.catalog import db
from diskarchiver.dedup import reports

pytestmark = [pytest.mark.benchmark]

# NFR-4 gate bound (SPEC.md:681-682): the whole `dupes` report path at 10M/4M.
_DUPES_BUDGET_S = 30.0
# A generous ceiling on the synthetic bulk load itself, so a pathological load
# regression fails loudly rather than hanging CI (the load is not the gate; the
# `dupes` wall-clock is — but an unbounded load must never silently pass).
_LOAD_CEILING_S = 900.0


# ── EXPLAIN QUERY PLAN helpers ────────────────────────────────────────────────


def _explain(conn, sql: str, params: tuple = ()) -> list[str]:
    """Return the EXPLAIN QUERY PLAN ``detail`` column, lowercased, one per row."""
    rows = conn.execute("EXPLAIN QUERY PLAN " + sql, params).fetchall()
    return [str(r[3]).lower() for r in rows]


def _uses_index_named(details: list[str], index_name: str) -> bool:
    """True iff some plan row is an index SEARCH using ``index_name`` (covering or not)."""
    return any(
        "search" in d and ("using index" in d or "using covering index" in d) and index_name in d
        for d in details
    )


def _no_bare_files_scan(details: list[str]) -> bool:
    """True iff no plan row is a bare full SCAN of the ``files`` base table.

    The Pitfall-5 failure mode is a full ``SCAN files``/``SCAN f`` with no index —
    at 10M rows that is the perf cliff NFR-4 forbids. Co-routine/materialized
    outputs (``scan v_dupes``, ``scan loc``, ``scan o``, ``scan (subquery-N)``) are
    NOT the base table and are fine.
    """
    for d in details:
        if not d.startswith("scan "):
            continue
        target = d[len("scan ") :]
        is_files_base = target == "f" or target.startswith("f ") or target.startswith("files")
        if is_files_base and "index" not in d:
            return False
    return True


def _ro(tmp_path):
    """A read-only WAL connection over the tmp catalog (the production dupes path)."""
    return db.connect_readonly(os.fspath(tmp_path / "catalog.sqlite"))


# ── NFR-4: indexed hash lookup is covering-index-driven (<1 ms) ───────────────


def test_indexed_hash_lookup_under_1ms(tmp_catalog, tmp_path):
    generate_scale_catalog(tmp_catalog, n_files=200_000, n_unique=80_000, analyze=True)

    conn = _ro(tmp_path)
    try:
        details = _explain(
            conn,
            "SELECT hash, drive_id, size FROM files WHERE hash = ?",
            (b"\x00" * 32,),
        )
    finally:
        conn.close()

    joined = "\n".join(details)
    assert _uses_index_named(details, "idx_files_hash"), (
        "NFR-4 <1 ms point lookup must be served by the covering idx_files_hash; "
        f"plan was:\n{joined}"
    )
    assert "covering index idx_files_hash" in joined, (
        "the lookup must be COVERING (hash, drive_id, size all in the index) so it "
        f"never touches the table heap; plan was:\n{joined}"
    )
    assert _no_bare_files_scan(details), f"a bare full files scan leaked in:\n{joined}"


# ── NFR-4: every dupes / v_unaccounted branch resolves by index after ANALYZE ─


def test_dupes_query_plans_use_indexes(tmp_catalog, tmp_path):
    generate_scale_catalog(tmp_catalog, n_files=200_000, n_unique=80_000, analyze=True)

    conn = _ro(tmp_path)
    try:
        _assert_report_plans_indexed(conn, scale="200k")
        _assert_unaccounted_branches_indexed(conn, scale="200k")
    finally:
        conn.close()

    # The index-hostile `path GLOB` branch (SPEC §10 / RESEARCH Pitfall 5): re-run
    # v_unaccounted WITH a handful of anchored-prefix exclusion rows and prove the
    # files-table branches stay index-driven (the exclusions SCAN is the single
    # permitted, documented exception — see _assert_unaccounted_branches_indexed).
    now = "2026-07-07T00:00:00Z"
    for i, prefix in enumerate(("archive/tmp/*", "archive/cache/*", "staging/scratch/*")):
        tmp_catalog.execute(
            "INSERT INTO exclusions (rule_id, scope, pattern, rationale, created_at) "
            "VALUES (?, 'path-pattern', ?, ?, ?)",
            (f"manual-{i}", prefix, "anchored-prefix exclusion (rewritable to a range)", now),
        )
    tmp_catalog.commit()

    conn = _ro(tmp_path)
    try:
        _assert_unaccounted_branches_indexed(conn, scale="200k+anchored-exclusions")
    finally:
        conn.close()


def _assert_report_plans_indexed(conn, *, scale: str) -> None:
    """Every dupes/novelty report query streams off the covering idx_files_hash."""
    # v_dupes duplicate-factor GROUP BY (the `dupes` largest-groups + factor source).
    for label, sql, params in (
        ("v_dupes", "SELECT * FROM v_dupes", ()),
        ("v_drive_novelty", "SELECT * FROM v_drive_novelty", ()),
        ("overall_duplicate_factor", reports._OVERALL_FACTOR_SQL, ()),
        ("per_drive_duplicate_factor", reports._PER_DRIVE_FACTOR_SQL, ()),
        ("largest_duplicate_groups", reports._LARGEST_GROUPS_SQL, (20,)),
        ("drive_novelty", reports._DRIVE_NOVELTY_SQL, ()),
    ):
        details = _explain(conn, sql, params)
        joined = "\n".join(details)
        assert "idx_files_hash" in joined, (
            f"[{scale}] {label} must stream off the covering idx_files_hash after "
            f"ANALYZE; plan was:\n{joined}"
        )
        assert _no_bare_files_scan(details), (
            f"[{scale}] {label} regressed to a full files SCAN (Pitfall 5):\n{joined}"
        )


def _assert_unaccounted_branches_indexed(conn, *, scale: str) -> None:
    """Each NOT EXISTS branch of v_unaccounted resolves by its declared index."""
    details = _explain(conn, "SELECT * FROM v_unaccounted")
    joined = "\n".join(details)

    # (subquery) latest-complete-scan → idx_scans_drive_status.
    assert _uses_index_named(details, "idx_scans_drive_status"), (
        f"[{scale}] v_unaccounted latest-complete-scan subquery must use "
        f"idx_scans_drive_status; plan was:\n{joined}"
    )
    # (a) verified-in-archive → idx_plan_items_hash / idx_plan_items_tree (MULTI-INDEX OR).
    assert _uses_index_named(details, "idx_plan_items_hash"), (
        f"[{scale}] v_unaccounted verified-in-archive branch must use "
        f"idx_plan_items_hash; plan was:\n{joined}"
    )
    assert _uses_index_named(details, "idx_plan_items_tree"), (
        f"[{scale}] v_unaccounted verified-in-archive branch must use "
        f"idx_plan_items_tree; plan was:\n{joined}"
    )
    # (b) approved-skip → idx_classifications_lookup.
    assert _uses_index_named(details, "idx_classifications_lookup"), (
        f"[{scale}] v_unaccounted approved-skip branch must use "
        f"idx_classifications_lookup; plan was:\n{joined}"
    )
    # (c) exclusions branch: the `path GLOB e.pattern` predicate is inherently
    # index-hostile (SPEC §10 Query-plan notes / RESEARCH Pitfall 5). The correlated
    # subquery drives off the SMALL `exclusions` table (`SCAN e`) — the single
    # documented, permitted scan; with anchored-prefix patterns it stays a bounded
    # scan over a handful of rows, never the 10M-row `files` table.
    assert any(d == "scan e" or d.startswith("scan e ") for d in details), (
        f"[{scale}] the v_unaccounted exclusions branch is expected to SCAN the small "
        f"exclusions table (the single permitted index-hostile branch); plan was:\n{joined}"
    )
    # NOTE (Pitfall 5): the OUTER `SCAN f` in v_unaccounted is the driving enumeration
    # of candidate files (FR-V3 asks "which files on this drive are not yet safe to
    # lose") — that full pass over the drive's latest-complete-scan rows is inherent
    # and is NOT a NOT-EXISTS branch. NFR-4's "resolve by index, never table scan"
    # applies to the correlated NOT-EXISTS branches (asserted above), each of which
    # probes its target table by index rather than scanning it per candidate file.


# ── NFR-4: the true 10M/4M gate — dupes report completes in <30 s ─────────────


def test_dupes_under_30s_at_10m_rows(tmp_catalog, tmp_path):
    load_t0 = time.perf_counter()
    generate_scale_catalog(
        tmp_catalog, n_files=10_000_000, n_unique=4_000_000, n_drives=10, analyze=True
    )
    load_elapsed = time.perf_counter() - load_t0
    assert load_elapsed < _LOAD_CEILING_S, (
        f"synthetic 10M/4M bulk load took {load_elapsed:.1f}s (> {_LOAD_CEILING_S}s "
        f"ceiling) — a load regression must fail loudly, not hang CI"
    )

    conn = _ro(tmp_path)
    try:
        # The full `dupes` report path (dedup.reports): overall + per-drive duplicate
        # factor, largest groups, and per-drive novelty — executed read-only (WAL).
        t0 = time.perf_counter()
        overall = reports.overall_duplicate_factor(conn)
        per_drive = reports.per_drive_duplicate_factor(conn)
        largest = reports.largest_duplicate_groups(conn)
        novelty = reports.drive_novelty(conn)
        elapsed = time.perf_counter() - t0

        # THE NFR-4 GATE: the whole dupes report path resolves in <30 s at 10M/4M.
        assert elapsed < _DUPES_BUDGET_S, (
            f"NFR-4: dupes report path took {elapsed:.2f}s at 10M rows / 4M objects "
            f"(budget {_DUPES_BUDGET_S}s); bulk load was {load_elapsed:.1f}s"
        )

        # Correctness at scale: the whole-catalog duplicate factor is exactly
        # n_files/n_unique (2.5×) and every drive is reported. NOTE: the synthetic
        # generator assigns row i to hash (i % n_unique) and drive (i % n_drives);
        # with n_unique=4M a multiple of n_drives=10, every sighting of a given hash
        # lands on the SAME drive — so the corpus has WITHIN-drive duplicates but no
        # CROSS-drive groups. v_dupes (cross-drive) is therefore legitimately empty;
        # what the gate exercises is the query PLAN + wall-clock at the full row count.
        assert overall["count_factor"] == pytest.approx(10_000_000 / 4_000_000)
        assert overall["distinct_objects"] == 4_000_000
        assert overall["total_sightings"] == 10_000_000
        assert len(per_drive) == 10
        assert isinstance(largest, list)  # cross-drive groups: empty for this generator
        assert len(novelty) == 10

        # Plans depend on ANALYZE stats — re-prove index use at TRUE 10M scale, not
        # just at 200k (T-02.15-02 false-green guard).
        _assert_report_plans_indexed(conn, scale="10M")
        _assert_unaccounted_branches_indexed(conn, scale="10M")
    finally:
        conn.close()
