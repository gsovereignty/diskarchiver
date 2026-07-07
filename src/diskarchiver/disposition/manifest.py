"""Gate-1 skip-manifest renderer + complete per-drive manifest file (D2-16/17).

The skip manifest is how the human reviews Tier-1 proposed skips before approving
them (§8.6.1, Gate 1). Two surfaces, both terminal-first (no ``rich``/TUI, D2-17):

  * a collapsible DIRECTORY TREE (D2-16) — the user walks the folder hierarchy the
    way they know their drives; the skip *reason* is a per-directory annotation, a
    fully-uniform skip subtree collapses to ONE line, and siblings sort by impact
    (bytes descending). This render MAY summarize/collapse — but it always prints
    the path of the complete file so nothing is hidden;
  * the COMPLETE manifest file (D2-17) — a plain, greppable/diffable UTF-8 file
    written beside the catalog listing EVERY skip-containing directory, one line
    each, NEVER truncated to a top-N (T-02-10-01: block-on-completeness).

Two absolute exclusions (D2-04, T-02-10-03): a sighting whose object is sensitive
(``objects.sensitive=1``) or whose ``tree_instances.kind='backup:time-machine'`` is
NEVER placed in the tree, NEVER written to the file, and NEVER rendered. The SQL
query filters them out; :func:`build_tree` raises :class:`SensitiveInManifestError`
if one nonetheless reaches it (defense-in-depth — force-keep is upstream).

Purity: :func:`build_tree` / :func:`render_tree` are pure (injected rows, no DB),
so collapse/sort/impact logic is unit-testable in isolation. All SQL is
parameterized (ASVS V5); the file is written destination-side only (NFR-1).
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple


class SensitiveInManifestError(RuntimeError):
    """A sensitive object or Time Machine member reached the manifest builder.

    Force-keep is guaranteed upstream (02-04/02-06/02-07) and the manifest query
    filters these out in SQL; if one still arrives this is a defense-in-depth
    tripwire (T-02-10-03) — sensitive/TM material must NEVER be skippable (D2-04).
    """


class Sighting(NamedTuple):
    """One proposed-skip file sighting feeding the manifest."""

    drive_id: int
    path: str
    size: int
    skip_reason: str  # bare reason (e.g. 'os'), NOT the 'skip:' prefixed form
    sensitive: int  # objects.sensitive (0/1)
    tm_kind: str | None  # tree_instances.kind or None


@dataclass
class TreeNode:
    """A directory node in the skip tree (aggregates the skips beneath it)."""

    name: str
    path: str
    children: dict[str, TreeNode] = field(default_factory=dict)
    file_bytes: int = 0  # bytes of skip files directly in this directory
    file_count: int = 0  # count of skip files directly in this directory
    reasons: set[str] = field(default_factory=set)  # reasons directly in this dir


# ── path helpers ────────────────────────────────────────────────────────────────
def _components(path: str) -> list[str]:
    return [p for p in path.replace("\\", "/").split("/") if p]


def _parent(path: str) -> str:
    norm = path.replace("\\", "/")
    parent, _, _name = norm.rpartition("/")
    return parent


# ── human-readable formatting (terminal render only — the file carries exact ints) ─
_UNITS = ("B", "KB", "MB", "GB", "TB", "PB")


def _human_bytes(n: int) -> str:
    size = float(n)
    for unit in _UNITS:
        if size < 1024 or unit == _UNITS[-1]:
            if unit == "B":
                return f"{int(size)} {unit}"
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{n} B"


def _abbrev_count(n: int) -> str:
    if n < 1000:
        return str(n)
    if n < 1_000_000:
        return f"{n / 1000:.0f}k"
    return f"{n / 1_000_000:.1f}M"


# ── pure tree build + render ─────────────────────────────────────────────────────
def _ensure(root: TreeNode, dir_path: str) -> TreeNode:
    """Return (creating as needed) the node for ``dir_path`` under ``root``."""
    node = root
    accum: list[str] = []
    for comp in _components(dir_path):
        accum.append(comp)
        child = node.children.get(comp)
        if child is None:
            child = TreeNode(name=comp, path="/".join(accum))
            node.children[comp] = child
        node = child
    return node


def build_tree(rows) -> TreeNode:
    """Build a directory tree from proposed-skip sightings (pure, D2-16).

    Each ``row`` is a :class:`Sighting` (or a matching tuple). Raises
    :class:`SensitiveInManifestError` on any sensitive object or Time Machine
    member (D2-04 defense-in-depth).
    """
    root = TreeNode(name="", path="")
    for row in rows:
        s = row if isinstance(row, Sighting) else Sighting(*row)
        if s.sensitive == 1 or s.tm_kind == "backup:time-machine":
            raise SensitiveInManifestError(
                f"sensitive/TM sighting reached the skip manifest: {s.path!r}"
            )
        node = _ensure(root, _parent(s.path))
        node.file_bytes += s.size
        node.file_count += 1
        node.reasons.add(s.skip_reason)
    return root


def _subtree_bytes(node: TreeNode) -> int:
    return node.file_bytes + sum(_subtree_bytes(c) for c in node.children.values())


def _subtree_count(node: TreeNode) -> int:
    return node.file_count + sum(_subtree_count(c) for c in node.children.values())


def _subtree_reasons(node: TreeNode) -> set[str]:
    out = set(node.reasons)
    for c in node.children.values():
        out |= _subtree_reasons(c)
    return out


def _sorted_children(node: TreeNode) -> list[TreeNode]:
    """Siblings ordered by impact: bytes desc, count desc, path asc (deterministic)."""
    return sorted(
        node.children.values(),
        key=lambda c: (-_subtree_bytes(c), -_subtree_count(c), c.path),
    )


def _render_node(node: TreeNode, depth: int, out: list[str]) -> None:
    reasons = _subtree_reasons(node)
    indent = "  " * depth
    label = (node.path or node.name) + "/"
    count = _abbrev_count(_subtree_count(node))
    size = _human_bytes(_subtree_bytes(node))
    if len(reasons) == 1:
        (reason,) = tuple(reasons)
        out.append(f"{indent}{label} -> skip:{reason} · {count} files · {size}")
        return
    # Mixed reasons (or kept siblings) → keep the node expanded and recurse.
    out.append(f"{indent}{label} · {count} files · {size} · mixed")
    for child in _sorted_children(node):
        _render_node(child, depth + 1, out)


def render_tree(root: TreeNode) -> list[str]:
    """Render the skip tree as collapsible, impact-sorted terminal lines (D2-16)."""
    out: list[str] = []
    for child in _sorted_children(root):
        _render_node(child, 0, out)
    # Skip files sitting directly at the drive root (no directory) render as a
    # synthetic './' line so nothing is dropped from the terminal summary.
    if root.file_count:
        rset = root.reasons
        count = _abbrev_count(root.file_count)
        size = _human_bytes(root.file_bytes)
        if len(rset) == 1:
            (reason,) = tuple(rset)
            out.append(f"./ -> skip:{reason} · {count} files · {size}")
        else:
            out.append(f"./ · {count} files · {size} · mixed")
    return out


# ── catalog query + complete manifest file ──────────────────────────────────────
# Proposed Tier-1 skip sightings on the drive's latest COMPLETE scan, with the
# sensitive/TM exclusion applied IN SQL (T-02-10-03). Parameterized (ASVS V5).
_PROPOSED_SKIP_SQL = """
SELECT f.drive_id, f.path, f.size, c.category, COALESCE(o.sensitive, 0), ti.kind
FROM files f
JOIN classifications c
  ON c.hash = f.hash
  AND c.stage = 'disposition'
  AND c.tier = 'rule'
  AND c.category LIKE 'skip:%'
JOIN objects o ON o.hash = f.hash
LEFT JOIN tree_instances ti ON ti.id = f.tree_instance_id
WHERE f.drive_id = ?
  AND f.hash IS NOT NULL
  AND f.missing_since_scan_id IS NULL
  AND f.scan_id = (
      SELECT MAX(s.id) FROM scans s
      WHERE s.drive_id = f.drive_id AND s.status = 'complete'
  )
  AND COALESCE(o.sensitive, 0) = 0
  AND (ti.kind IS NULL OR ti.kind <> 'backup:time-machine')
"""


def proposed_skips(conn: sqlite3.Connection, drive_id: int) -> list[Sighting]:
    """Return proposed-skip sightings for a drive (sensitive/TM excluded in SQL)."""
    out: list[Sighting] = []
    for drv, path, size, category, sensitive, kind in conn.execute(
        _PROPOSED_SKIP_SQL, (drive_id,)
    ).fetchall():
        reason = category.split(":", 1)[1] if ":" in category else category
        out.append(Sighting(drv, path, size, reason, int(sensitive), kind))
    return out


def _manifest_path(conn: sqlite3.Connection, slug: str) -> Path | None:
    """Resolve the destination-side manifest path beside the catalog (NFR-1)."""
    for _seq, name, file in conn.execute("PRAGMA database_list").fetchall():
        if name == "main" and file:
            return Path(file).parent / "manifests" / f"{slug}-skip-manifest.txt"
    return None


def write_manifest_file(conn: sqlite3.Connection, drive_id: int, slug: str) -> Path:
    """Write the COMPLETE per-drive skip manifest and return its path (D2-17).

    Lists EVERY skip-containing directory — one line per directory, exact integer
    counts/bytes for grep/diff — and is NEVER truncated to a top-N. Sensitive/TM
    material is already excluded by :func:`proposed_skips` (SQL filter); as
    defense-in-depth the sightings also pass through :func:`build_tree`, which
    raises if any slipped through. Written destination-side only (NFR-1).
    """
    path = _manifest_path(conn, slug)
    if path is None:
        raise SensitiveInManifestError(
            "cannot resolve a destination-side manifest path for an in-memory catalog"
        )

    rows = proposed_skips(conn, drive_id)
    # Defense-in-depth: assert no sensitive/TM material reaches the file.
    build_tree(rows)

    # Aggregate per skip-containing directory: bytes, count, reason set.
    agg: dict[str, dict] = {}
    for s in rows:
        d = _parent(s.path)
        entry = agg.setdefault(d, {"bytes": 0, "count": 0, "reasons": set()})
        entry["bytes"] += s.size
        entry["count"] += 1
        entry["reasons"].add(s.skip_reason)

    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f"# diskarchiver skip manifest — drive '{slug}' (COMPLETE, never truncated; D2-17)",
        f"# {len(agg)} skip-containing directories",
        "# columns: <dir><TAB>skip:<reasons><TAB><file_count><TAB><bytes>",
    ]
    for d in sorted(agg):  # deterministic, diffable ordering
        entry = agg[d]
        reasons = ",".join(sorted(entry["reasons"]))
        lines.append(f"{d}\tskip:{reasons}\t{entry['count']}\t{entry['bytes']}")

    with path.open("w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return path


def render(conn: sqlite3.Connection, drive_id: int, slug: str) -> list[str]:
    """Terminal render of the skip tree, ALWAYS printing the complete-file path.

    The tree render may collapse/summarize (D2-16), but the complete, never-
    truncated manifest file path is always printed so nothing is hidden (D2-17).
    """
    rows = proposed_skips(conn, drive_id)
    tree_lines = render_tree(build_tree(rows))
    manifest_path = write_manifest_file(conn, drive_id, slug)
    out: list[str] = []
    if tree_lines:
        out.append(f"Proposed skips for '{slug}' (collapsible directory tree):")
        out.extend(tree_lines)
    else:
        out.append(f"No proposed skips for '{slug}'.")
    out.append(f"Complete skip manifest (every skip directory): {manifest_path}")
    return out
