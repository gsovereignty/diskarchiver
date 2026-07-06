---
phase: 01-walking-skeleton
reviewed: 2026-07-06T14:03:39Z
depth: standard
files_reviewed: 12
files_reviewed_list:
  - src/diskarchiver/catalog/writer.py
  - src/diskarchiver/commands/attach.py
  - src/diskarchiver/commands/scan.py
  - src/diskarchiver/platform/base.py
  - src/diskarchiver/platform/macos.py
  - src/diskarchiver/scan/pipeline.py
  - src/diskarchiver/scan/walk.py
  - tests/conftest.py
  - tests/integration/test_health_faultinject.py
  - tests/integration/test_read_errors.py
  - tests/integration/test_smart_gate.py
  - tests/integration/test_writer_failure.py
findings:
  critical: 0
  warning: 5
  info: 2
  total: 7
status: issues_found
---

# Phase 01: Code Review Report

**Reviewed:** 2026-07-06T14:03:39Z
**Depth:** standard
**Files Reviewed:** 12
**Status:** issues_found

## Summary

Reviewed the Phase 01 gap-closure changes for plans 01-08 (walk-time `stat()` error
guard), 01-09 (fail-fast `CatalogWriter` on destination-write failure), and 01-10
(SMART device-node resolution). The three fixes are individually well-targeted: the
walk stat-guard, writer liveness (`_dead` event + bounded `put`), and the macOS
`resolve_device_node` injection-guarded resolver are correct and covered by focused
integration tests.

No BLOCKER-level correctness or security defect was proven in the changed lines. The
`subprocess.run([...])` list-argv calls carry no shell-injection risk, and the added
`_DEV_NODE_RE` validation is sound defense-in-depth. However, several defects
undermine the project's **core value G1 (completeness with proof)** and produce
misleading operator diagnostics — these are surfaced below as WARNINGs because they
degrade the machine-checkable-completeness guarantee that the whole tool exists to
provide, and two of them are the *same* class of resume-undercount bug that plan 01-09
explicitly fixed for `bytes_hashed` but left unfixed elsewhere.

## Warnings

### WR-01: `scan` mislabels every escaping error as a destination-catalog-write failure

**File:** `src/diskarchiver/commands/scan.py:161-200`
**Issue:** The recovery handler is `except Exception as exc:` — it catches *any*
exception escaping `pipeline.scan_drive`/`writer.close()`, not only the writer-death
`SQLITE_FULL`/`SQLITE_IOERR` case it was written for. It then unconditionally raises:
`"scan of '{slug}' failed writing to the destination catalog ({reason}); the
generation is left resumable..."`. Any unrelated bug (an exiftool/`ExifBatch` crash,
a `puremagic` sniff error, a `signals`/`hasher` edge case, a logic error in the
pipeline) is reported to the operator as a *destination catalog write* failure. For a
tool whose value proposition is trustworthy, auditable completeness, a diagnostic that
systematically points at the wrong subsystem will send the operator debugging disk
space / filesystem health when the real fault is elsewhere. The docstring even asserts
"a raise here is a genuine escaping failure" — but then conflates all such failures
with the catalog-write path.
**Fix:** Either narrow the catch to the writer's failure type, or make the message
neutral about the cause and derive it from `exc`:
```python
except Exception as exc:
    reason = str(exc) or exc.__class__.__name__
    ...
    raise click.ClickException(
        f"scan of '{slug}' failed ({exc.__class__.__name__}: {reason}); the "
        f"generation is left resumable with its already-hashed rows intact — "
        f"re-run 'scan {slug}'."
    ) from exc
```

### WR-02: `scans.errors` (and `files_seen`) undercount on a resumed generation — the exact resume bug that `bytes_hashed` was fixed for

**File:** `src/diskarchiver/commands/scan.py:202-218`
**Issue:** Plan 01-09 correctly stopped trusting the in-memory `stats.bytes_hashed`
counter on completion because it "only counts NEW bytes hashed in THIS generation, so
on a resumed scan it under-counts the pre-kill committed bytes" — and now recomputes
`bytes_hashed` from committed DB truth. `stats.errors` has the identical defect but was
left unfixed. On resume, a prior-run error file (hash NULL, `error` set) is a member of
`skip_paths` (predicate `hash IS NOT NULL OR error IS NOT NULL`, scan.py:96-100) and is
skipped in `pipeline._handle` *before* `stats.errors` is incremented (pipeline.py:147,
160-165). So the final `UPDATE scans SET ... errors=?` overwrites the row with only the
final run's error count, discarding prior-run errors — while the actual `files.error`
rows persist in the `files` table. The `scans.errors` column and the summary line then
disagree with the true count of error rows for the generation, weakening the G1
machine-checkable proof. (`files_seen` is closer to correct only because resume
re-walks every entry, but it too is a this-run tally by the same comment's own logic.)
**Fix:** Derive the completeness tallies from committed truth for the whole
generation, mirroring the `bytes_hashed` fix:
```python
(err_count,) = conn.execute(
    "SELECT COUNT(*) FROM files WHERE drive_id=? AND scan_id=? AND error IS NOT NULL",
    (drive_id, scan_id),
).fetchone()
# use err_count for scans.errors and the emitted event / summary line
```

### WR-03: Unreadable directories vanish with no durable record — inconsistent with the T-08-01 completeness guarantee the walk-guard change serves

**File:** `src/diskarchiver/scan/walk.py:108-114, 131-135`
**Issue:** Plan 01-08 hardened `_make_entry` so a *file*-level `stat()` failure yields a
durable `files.error` row instead of aborting the scan (T-08-01/G1). But the two
directory-level failure paths in the same module remain silent: an `os.scandir` failure
(EACCES on the directory, line 111 `except OSError: return`) and a directory `stat`
failure (line 134 `except OSError: continue`) are dropped with **no** error entry
yielded. Consequently every file beneath an unreadable directory is neither hashed nor
recorded as an error — it leaves no machine-checkable trace at all, and the health
monitor never sees it (the monitor is fed only by per-file hash reads in the pipeline).
This directly contradicts core value G1 ("no source drive retired without proof that
every file is hash-verified or covered by a reviewed exclusion"): a permission-denied
subtree produces a silently *incomplete* scan that still reports `status='complete'`.
It is documented as intentional (walk.py:112-113), but the plan 01-08 change makes the
file-vs-directory asymmetry a latent completeness hole rather than a considered design.
**Fix:** Emit a durable error entry for an unreadable directory (so the gap is
provable and becomes a resume/reconciliation member) rather than silently returning:
```python
try:
    with os.scandir(abs_dir) as it:
        entries = list(it)
except OSError as exc:
    yield WalkEntry(
        abs_path=abs_dir, path=..., path_raw=..., size=0, mtime=None,
        birthtime=None, flags=0, is_regular=False,
        error=f"errno={exc.errno}: {exc.strerror} (directory unreadable)",
    )
    return
```
(Apply the analogous treatment to the directory-`stat` failure at line 134.)

### WR-04: `query_smart` type signature is `str` but `None` is now a valid argument

**File:** `src/diskarchiver/platform/base.py:74-76`, `src/diskarchiver/platform/macos.py:174-179`, `src/diskarchiver/commands/attach.py:153-154`
**Issue:** `resolve_device_node` is typed `-> str | None` and `attach.run` passes its
result straight into `query_smart(device_node)`, yet the abstract method and the macOS
override are both declared `def query_smart(self, device: str)`. `None` is now a
first-class, intended input (handled by the `if not device:` guard at macos.py:178),
so the annotation is wrong and static analysis / type-checkers will not catch a real
misuse at the boundary. This is exactly the kind of API-contract drift a Platform
interface exists to prevent (DD-11).
**Fix:** Update the contract to reflect reality:
```python
def query_smart(self, device: str | None) -> SmartResult: ...
```
in both `base.Platform` and `MacOSPlatform`.

### WR-05: `attach` runs `diskutil info -plist` twice against the same mount

**File:** `src/diskarchiver/commands/attach.py:111, 153`
**Issue:** `platform.volume_identity(path)` already executes
`diskutil info -plist <mount>` (macos.py:104-111), and the new
`platform.resolve_device_node(mount_point)` executes the *same* command again
(macos.py:130-137) to read `ParentWholeDisk`/`DeviceNode` out of the same plist. The
identity call and the node resolution parse identical plist bytes. Beyond the redundant
subprocess spawn, the two calls can observe *different* plists if the volume changes
between them (a race on a flaky USB bridge), so the identity gate and the SMART target
could disagree about what device is attached. Not a correctness blocker today, but it
duplicates an external-binary call the Platform layer is meant to minimize.
**Fix:** Resolve the device node from the plist already fetched for identity (e.g. have
`volume_identity` also return, or expose, the backing node), or add a private helper
that fetches the plist once and derives both `VolumeIdentity` and the `/dev` node.

## Info

### IN-01: `_DEV_NODE_RE` accepts physically-impossible repeated slice suffixes

**File:** `src/diskarchiver/platform/macos.py:41`
**Issue:** `\A/dev/disk\d+(s\d+)*\Z` permits values like `/dev/disk4s1s2s3`. Real macOS
nodes are `/dev/diskN` or `/dev/diskNsM` (a single slice suffix). This is harmless for
the injection guard (still constrained to digits and `s`, no shell metacharacters and
subprocess is invoked with a list argv), but the pattern is looser than its own
docstring claims (`/dev/disk<N>[s<N>]`).
**Fix:** Tighten to a single optional slice: `\A/dev/disk\d+(s\d+)?\Z`.

### IN-02: Writer re-raises the same captured exception instance from multiple call sites

**File:** `src/diskarchiver/catalog/writer.py:77-84, 104-105`
**Issue:** `_raise_if_dead()` (from `submit`) and `close()` both `raise self._error`,
re-raising the *same* `BaseException` object captured in `_run` (writer.py:133-134).
Re-raising a shared exception instance across threads works but can produce confusing
chained/duplicated tracebacks (the object accumulates `__traceback__` frames), which
complicates post-mortem diagnosis of a multi-TB campaign failure. Minor.
**Fix:** Optionally wrap on re-raise to preserve a clean cause chain, e.g.
`raise RuntimeError("catalog writer failed") from self._error`, or document that the
same instance is intentionally propagated.

---

_Reviewed: 2026-07-06T14:03:39Z_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_
