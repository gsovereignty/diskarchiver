"""Tier-1 disposition rules — FR-C9 vocabulary, directory verdicts, keep-dominance.

This module is the G1-critical decision surface. A wrong skip permanently loses
user data at drive retirement, so the design errs toward keep everywhere:

  * the FR-C9 v1 reason vocabulary is closed — :func:`skip` refuses any string
    outside :data:`SKIP_REASONS`, so no un-vocabularied category can ever reach
    ``classifications.category`` (T-02-04-05);
  * :func:`classify_directory` is the pure directory-granularity classifier
    (D2-01): backup-tree OS/cache patterns (only inside a confirmed tree),
    else skip:empty for empty dirs, else keep (D2-03 default-keep);
  * :func:`compose_object_dispositions` composes directory/sighting verdicts up
    to one disposition per unique object by **keep-dominance** (D2-02) — one
    keep sighting keeps the object; a skip must hold for every sighting — with
    the two absolute file-level rescue overrides applied in SQL: sensitive
    objects (``objects.sensitive=1``, FR-S11) and Time Machine members
    (``tree_instances.kind='backup:time-machine'``, FR-C10) are always kept.

Everything is pure / catalog-only: no OS calls, no source reads. The only
DB-touching code (:func:`compose_object_dispositions`) writes exclusively through
the single :class:`~diskarchiver.catalog.writer.CatalogWriter` with parameterized
SQL (ASVS V5); the keep-dominance query is a static module constant.
"""

from __future__ import annotations

from dataclasses import dataclass

from diskarchiver.disposition import junk

#: The keep disposition category (FR-C9).
KEEP = "keep"

#: FR-C9 v1 skip-reason vocabulary (SPEC §8.5). application/installer exist in the
#: vocabulary but are NOT auto-assigned in M1 (no Tier-1 backing) — Tier-2 (M2).
SKIP_REASONS = frozenset({"os", "application", "cache", "installer", "junk", "empty"})

#: Deterministic precedence used to pick ONE reason when several skip families
#: could apply to a single object across its sightings. Fixed severity/visibility
#: order (most-structural first); the only hard requirement is determinism.
_REASON_ORDER = ("os", "application", "installer", "cache", "junk", "empty")


def skip(reason: str) -> str:
    """Return the ``skip:<reason>`` category, guarding the closed vocabulary.

    Raises :class:`ValueError` for any ``reason`` not in :data:`SKIP_REASONS` so
    an invented reason can never reach ``classifications.category`` (T-02-04-05).
    """
    if reason not in SKIP_REASONS:
        raise ValueError("unknown disposition skip reason: " + repr(reason))
    return "skip:" + reason


def reason_precedence(reasons: set[str]) -> str:
    """Pick ONE reason from ``reasons`` by the fixed :data:`_REASON_ORDER`.

    Deterministic: independent of set iteration order. Raises :class:`ValueError`
    on an empty set (caller must only call this when at least one skip exists).
    """
    for candidate in _REASON_ORDER:
        if candidate in reasons:
            return candidate
    raise ValueError("reason_precedence called with no known reasons")


@dataclass(frozen=True)
class DirVerdict:
    """A directory-granularity Tier-1 verdict (D2-01)."""

    verdict: str  # KEEP or a "skip:<reason>" string
    reason: str | None  # bare reason for a skip, else None
    rule_id: str | None  # firing rule id, or None for default-keep


@dataclass(frozen=True)
class SightingVerdict:
    """A per-sighting verdict (file-level junk layered over the dir verdict)."""

    verdict: str
    rule_id: str


def _parent_and_name(path: str) -> tuple[str, str]:
    """Split a drive-relative path into (parent-dir, basename)."""
    normalized = path.replace("\\", "/")
    parent, _, name = normalized.rpartition("/")
    return parent, name


def _join(dir_rel_path: str, name: str) -> str:
    if dir_rel_path:
        return dir_rel_path.rstrip("/") + "/" + name
    return name


def classify_directory(
    dir_rel_path: str,
    dir_file_names: list[str],
    is_in_backup_tree: bool,
    rulepack: dict,
) -> DirVerdict:
    """Pure Tier-1 directory decision (D2-01).

    Order:
      (a) inside a confirmed backup tree, a backup-tree OS/cache pattern → skip
          that reason;
      (b) else an empty directory (no file names left after excluding
          junk_always members) → skip:empty;
      (c) else KEEP (D2-03 default-keep on ambiguity).

    ``is_in_backup_tree`` is computed by the caller via
    :func:`junk.is_backup_tree_root`; this function stays pure and parameterized.
    It NEVER returns skip:junk — junk is a file-level verdict applied per-sighting
    in :func:`sighting_verdict` (D2-05), so junk stays invisible and file-level.
    """
    if is_in_backup_tree:
        reason = junk.match_backup_tree_pattern(dir_rel_path, rulepack)
        if reason is not None:
            rule_id = "rule:" + reason + ":backup-tree"
            return DirVerdict(skip(reason), reason, rule_id)

    non_junk = [
        n
        for n in dir_file_names
        if junk.match_junk_always(n, _join(dir_rel_path, n), rulepack) is None
    ]
    if not non_junk:
        return DirVerdict(skip("empty"), "empty", "rule:empty")

    return DirVerdict(KEEP, None, None)
