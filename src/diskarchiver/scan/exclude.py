"""Scan-time path exclusion matcher (G1 — completeness with proof).

A ``--exclude PATTERN`` scan option (repeatable) plus a ``[scan] exclude = [...]``
config list let large/irrelevant subtrees be skipped from BYTE reading/hashing.
Exclusion is NEVER a silent drop: an excluded regular file is still enumerated by
the walk and gets a durable ``files`` row marked with an explicit, reason-tagged
disposition (``hash`` stays NULL, ``excluded_reason`` is set). Retiring a drive
requires machine-checkable proof that every file is hash-verified OR explicitly
excluded — so exclusion is a first-class audited disposition.

Matching semantics (LOCKED) — patterns match the NFC, ``/``-separated,
volume-relative ``entry.path`` produced by :mod:`diskarchiver.scan.walk`:

* A pattern with NO glob metacharacter (``* ? [``) is a SUBTREE / PREFIX match:
  it matches iff ``path == pattern`` OR ``path.startswith(pattern + "/")``. So
  ``.bitcoin`` matches ``.bitcoin`` and ``.bitcoin/wallet.dat`` but NOT
  ``.bitcoinX`` (no false partial-name match).
* A pattern WITH a glob metacharacter is a FILENAME GLOB: ``fnmatch.fnmatchcase``
  of the path's basename (final ``/``-segment). So ``*.dmg`` matches
  ``foo/bar.dmg`` but not ``x.dmgx``.
* Matching is CASE-SENSITIVE (``fnmatchcase`` + exact prefix) for determinism over
  recorded paths, independent of the host filesystem's case-folding.

CLI patterns EXTEND (never replace) config patterns and take PRECEDENCE: when a
path matches both a CLI and a config pattern, the CLI reason (``user-requested``)
wins because CLI patterns are checked first.
"""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass

#: Reason recorded for a path matched by a CLI ``--exclude`` pattern.
REASON_USER_REQUESTED = "user-requested"
#: Reason recorded for a path matched by a ``[scan].exclude`` config pattern.
REASON_CONFIG = "config"

#: Glob metacharacters that switch a pattern from subtree/prefix to filename-glob.
_GLOB_METACHARS = "*?["


def _is_glob(pattern: str) -> bool:
    """True if ``pattern`` carries a glob metacharacter (filename-glob form)."""
    return any(c in pattern for c in _GLOB_METACHARS)


@dataclass(frozen=True)
class ExcludeMatcher:
    """Immutable ordered list of ``(pattern, reason)`` exclusion rules.

    Build via :func:`compile_excludes`. ``match`` returns the reason of the FIRST
    matching pattern (CLI patterns are ordered before config patterns so a CLI
    match takes precedence), or ``None`` when nothing matches.
    """

    #: Ordered ``(pattern, reason)`` pairs; CLI patterns precede config patterns.
    rules: tuple[tuple[str, str], ...]

    def match(self, path: str) -> str | None:
        """Return the reason of the first pattern matching ``path``, else ``None``.

        ``path`` is the NFC, ``/``-separated, volume-relative walk path. A pattern
        with no glob metacharacter is a subtree/prefix match (``path == pattern``
        or ``path.startswith(pattern + "/")``); a pattern with a metacharacter is a
        case-sensitive basename glob (``fnmatch.fnmatchcase``).
        """
        basename = path.rsplit("/", 1)[-1]
        for pattern, reason in self.rules:
            if _is_glob(pattern):
                if fnmatch.fnmatchcase(basename, pattern):
                    return reason
            elif path == pattern or path.startswith(pattern + "/"):
                return reason
        return None


def compile_excludes(
    cli_patterns: list[str] | tuple[str, ...] = (),
    config_patterns: list[str] | tuple[str, ...] = (),
) -> ExcludeMatcher | None:
    """Build an :class:`ExcludeMatcher` from CLI + config patterns, or ``None``.

    CLI patterns EXTEND config patterns and take PRECEDENCE: they are placed first
    in the rule order so a path matched by both sources reports ``user-requested``
    rather than ``config``. Returns ``None`` when both sources are empty (the
    caller then passes ``exclude=None`` — no exclusion, fully backward compatible).
    """
    rules: list[tuple[str, str]] = []
    rules.extend((p, REASON_USER_REQUESTED) for p in cli_patterns)
    rules.extend((p, REASON_CONFIG) for p in config_patterns)
    if not rules:
        return None
    return ExcludeMatcher(rules=tuple(rules))
