"""Tier-1 junk-pattern engine (FR-S6, D2-05) + the G-11 backup-tree gate.

Pure, side-effect-free classifiers driven entirely by the injected rule pack
(the ``sections`` dict of a :class:`diskarchiver.config.RulePack`). No OS calls,
no database, no source reads — every input is supplied by the caller from
already-catalogued ``files`` rows. Mirrors the pure-classifier idiom of
``scan/signals.py`` (module constants + small functions).

Three concerns:

  * :func:`match_junk_always` — FR-S6 junk families (macOS/Windows/Linux/
    developer caches) that are junk *anywhere*, matched against basenames and
    path segments with ``fnmatch`` globbing. Everything here is auto-``skip:junk``
    invisibly (D2-05) regardless of the enclosing directory verdict.
  * :func:`appledouble_verdict` — the ``._X`` AppleDouble ``junk-if-sibling``
    rule: junk only when the paired ``X`` exists in the same directory; an orphan
    ``._*`` is never auto-skipped (it may hold resource-fork-only data, G1).
  * :func:`is_backup_tree_root` + :func:`match_backup_tree_pattern` — the G-11
    gate (T-02-04-01). OS/cache tree patterns fire ONLY inside a directory
    confirmed as a full-machine-backup root by **>=2** ``backup_root_markers``,
    so a user's ``Documents/`` buried in an ad-hoc machine backup is never
    blanket-skipped. Anything a rule does not confidently skip is left to the
    caller's default (keep, D2-03).

Defensive posture: an unmatched / unknown config shape returns ``None`` (graceful
degrade), never a false-positive skip — a wrong skip permanently loses user data
at drive retirement (G1).
"""

from __future__ import annotations

from collections.abc import Iterable
from fnmatch import fnmatch

#: The single junk disposition reason this engine emits (file-level, D2-05).
JUNK = "junk"


def _segments(path: str) -> list[str]:
    """Split a '/'-or-'\\'-separated path into non-empty segments."""
    return [s for s in path.replace("\\", "/").split("/") if s]


def _contains_segment_run(marker_segments: list[str], segments: list[str]) -> bool:
    """True if ``marker_segments`` appears as a contiguous run inside ``segments``.

    Each marker segment is matched with ``fnmatch`` so glob markers like
    ``.Trash-*`` work. Handles both single-segment markers (``node_modules``) and
    multi-segment markers (``.m2/repository``) anywhere in the path.
    """
    n = len(marker_segments)
    if n == 0 or n > len(segments):
        return False
    for i in range(len(segments) - n + 1):
        if all(fnmatch(segments[i + j], marker_segments[j]) for j in range(n)):
            return True
    return False


def _matches_family_entry(pattern: str, name: str, segments: list[str]) -> bool:
    """Match one ``junk_always`` entry against a basename / path segments.

    A trailing ``/`` marks a directory marker matched anywhere in the path (as a
    contiguous segment run); otherwise the entry is a file glob matched on the
    basename (and, defensively, on any single segment).
    """
    if pattern.endswith("/"):
        marker_segments = _segments(pattern[:-1])
        return _contains_segment_run(marker_segments, segments)
    if fnmatch(name, pattern):
        return True
    return any(fnmatch(seg, pattern) for seg in segments)


def match_junk_always(name: str, path: str, rulepack: dict) -> str | None:
    """Return ``"junk"`` if ``name``/``path`` matches any ``junk_always`` family.

    Covers macos/windows/linux/developer_caches families (FR-S6). The nested
    ``[junk_always.appledouble]`` table is skipped here — the sibling rule lives
    in :func:`appledouble_verdict`. Returns ``None`` when nothing matches.
    """
    families = rulepack.get("junk_always", {})
    if not isinstance(families, dict):
        return None
    segments = _segments(path) or [name]
    for _family, patterns in families.items():
        if not isinstance(patterns, list):
            continue  # the [junk_always.appledouble] table is a dict, not a list
        for pattern in patterns:
            if isinstance(pattern, str) and _matches_family_entry(pattern, name, segments):
                return JUNK
    return None


def appledouble_verdict(name: str, sibling_names: Iterable[str]) -> str | None:
    """Implement the ``._X`` AppleDouble ``junk-if-sibling`` rule.

    For a ``._X`` name, return ``"junk"`` iff ``X`` is present among
    ``sibling_names`` (the basenames in the same directory). An orphaned ``._*``
    returns ``None`` — it may hold resource-fork-only data and must never be
    auto-skipped (low-confidence, defaults to keep per the junk.toml comment / G1).
    """
    if not name.startswith("._"):
        return None
    paired = name[2:]
    if not paired:
        return None
    # Membership only — no need to materialize a fresh set when the caller already
    # passes one (the per-directory sibling set, hoisted in compose): O(1) then,
    # O(n) for a bare list, identical result either way.
    siblings = (
        sibling_names
        if isinstance(sibling_names, (set, frozenset, dict))
        else set(sibling_names)
    )
    return JUNK if paired in siblings else None


def _marker_present(marker: str, observed: set[str]) -> bool:
    """True if a (possibly multi-segment) marker path is present among ``observed``.

    A marker like ``Windows/System32`` is present when any observed relative path
    equals it or descends from it (prefix match on a path boundary).
    """
    m = marker.strip("/")
    if not m:
        return False
    for raw in observed:
        p = str(raw).strip("/")
        if p == m or p.startswith(m + "/"):
            return True
    return False


def is_backup_tree_root(
    root_child_segments: Iterable[str], platform_markers: dict
) -> bool:
    """The G-11 gate: is a candidate root a full-machine-backup tree?

    Returns ``True`` only when **>=2** entries from ``platform_markers[<os>]`` are
    present among the root's observed descendant paths (``root_child_segments``).
    Both the windows and macos marker lists are checked; a tree qualifies if
    either OS reaches the 2-marker threshold. A single marker can NEVER trip the
    gate — that is the whole point of D2-03 / G-11 (T-02-04-01).
    """
    if not isinstance(platform_markers, dict):
        return False
    observed = {str(s) for s in root_child_segments}
    for markers in platform_markers.values():
        if not isinstance(markers, list):
            continue
        count = 0
        for marker in markers:
            if isinstance(marker, str) and _marker_present(marker, observed):
                count += 1
                if count >= 2:
                    return True
    return False


def _dir_glob_match(pattern: str, rel_path: str) -> bool:
    """Match a trailing-slash directory-prefix glob against a tree-relative path.

    The pattern (minus its trailing ``/``) is a shell glob in which ``*`` may span
    ``/`` (``fnmatch`` semantics). It matches when ``rel_path`` equals the prefix
    or descends from it. Patterns without a leading ``*`` are therefore anchored at
    the tree root; ``*/...`` forms may match at any depth.
    """
    prefix = pattern.rstrip("/")
    if not prefix:
        return False
    return fnmatch(rel_path, prefix) or fnmatch(rel_path, prefix + "/*")


def _is_cache_lineage(pattern: str) -> bool:
    """A macos_tree entry is cache lineage (reason ``cache``) if it names a cache/log."""
    low = pattern.lower()
    return "cache" in low or "logs" in low


def match_backup_tree_pattern(rel_path_within_tree: str, rulepack: dict) -> str | None:
    """Map a backup-tree-relative path to an OS/cache skip reason, or ``None``.

    Only meaningful once the caller has confirmed the enclosing tree via
    :func:`is_backup_tree_root`; this function does NOT re-check the marker gate,
    so a document-bearing subtree can never be blanket-skipped as long as the
    caller gates on a real backup tree first.

    ``windows_tree`` / ``macos_tree`` system entries → ``"os"``; cache-lineage
    entries (``Library/Caches``, ``Library/Logs``, ``app_caches`` globs) →
    ``"cache"``. Anything unmatched → ``None`` (defaults to keep, D2-03). Never
    maps to ``application`` / ``installer`` (M1-deferred to Tier-2).
    """
    section = rulepack.get("junk_in_os_backup_tree_only", {})
    if not isinstance(section, dict):
        return None
    rel = rel_path_within_tree.replace("\\", "/").strip("/")
    if not rel:
        return None
    for pattern in section.get("app_caches", []) or []:
        if isinstance(pattern, str) and _dir_glob_match(pattern, rel):
            return "cache"
    for key in ("windows_tree", "macos_tree"):
        for pattern in section.get(key, []) or []:
            if isinstance(pattern, str) and _dir_glob_match(pattern, rel):
                return "cache" if _is_cache_lineage(pattern) else "os"
    return None
