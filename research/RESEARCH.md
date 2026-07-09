# Disk Archiver — Tool Research & Architecture Options

*Research date: 2026-07-04. Ten parallel research passes over existing tools, one per tool/family.*

## The problem, decomposed

Consolidating ~50 USB sticks and hard drives (attached one at a time to a Mac, most offline
at any moment) into a single organized archive on a RAID breaks into four stages:

1. **Index** — walk and content-hash every drive into a persistent catalog that survives the
   drive being unplugged, with drive identity (label/UUID) attached to every path.
2. **Deduplicate** — group identical content *across* drives via the catalog; one canonical
   copy per unique file, all locations recorded.
3. **Classify** — decide what each unique file is and where it belongs in a human-sensible
   archive (photos by time/place, documents by topic…). This is the LLM stage.
4. **Consolidate** — copy (never move) canonical files to the RAID, verify hashes, record
   provenance, and only then consider a source drive "done".

**Headline finding: no maintained off-the-shelf tool does stages 1–3 together.** The
duplicate-finder tools all assume every path is mounted at scan time; the offline-catalog
tools mostly don't dedup; the LLM-organizer niche is immature demos. Two tools come close on
stages 1–2 (git-annex, NeoFinder); nothing does stage 3.

---

## Tool-by-tool findings

### Duplicate finders (require all data mounted simultaneously — wrong model, but useful engines)

| Tool | Verdict |
|---|---|
| **fclones** (Rust) | Fastest engine tested (1.46M files/316GB in ~35s NVMe, 266MB RAM). JSON/CSV out, hash cache. But: no offline cross-drive mode; cache keyed on `dev_t`+inode (unstable across USB replugs on macOS); only emits *duplicate groups*, not singletons, so it can't produce a complete inventory alone. Maintenance-mode (last release Mar 2025). |
| **czkawka** (Rust) | Rich features (exact dupes via Blake3, similar images/videos/music), JSON export, very active (v12, Jun 2026). Cross-drive-offline dedup is an **open unimplemented feature request** (issue #1637). |
| **rmlint** | Closest workaround in this family: per-drive JSON scans merged later via `--replay drive1.json drive2.json` (no disk I/O). Must use `--hash-uniques` or per-drive-unique files lack checksums. Semi-dormant (no release since ~2023). |
| **jdupes** | Fastest re-scans via experimental `-y --hash-db`, but paths stored verbatim (fragile with `/Volumes/<name>`), files must exist at match time. Moved to Codeberg; active. |
| **fdupes / rdfind** | Fine classic tools, no persistence. Nothing needed here. |
| **dupeGuru** | Effectively unmaintained (last release 2022, macOS builds troublesome). Skip. |

### Offline-drive catalog tools (right model, weak or missing dedup)

- **git-annex** — *the* native fit for stages 1–2. Content-addressed keys (SHA-256), per-drive
  UUIDs, location logs in a `git-annex` branch that knows what every **offline** drive holds
  (`git annex whereis`). Dedup is automatic (same content = same key, many paths → one key).
  Crucially, `git annex import --no-content --from=<drive-remote>` indexes a drive **in place
  without copying or modifying it**. JSON output, arbitrary per-key metadata, DataLad proves
  programmatic consumption. Actively maintained (releases through 2026), Homebrew install.
  Costs: substantial learning curve and footguns (legacy `import` is destructive by default;
  trust levels; unlocked-mode complexity); git gets sluggish in the multi-million-file range;
  no classification layer.
- **NeoFinder** (commercial macOS, ~$40 private license) — purpose-built offline media
  cataloger with **MD5 FileCheck and Find-Duplicates across offline catalogs** — the only
  turnkey GUI answer to stages 1–2. Very active (v9.2.1 Mar 2026). Weakness: proprietary
  catalogs; bulk XML export gated behind the Business license; scripting via AppleScript only.
  Good as a *human browsing* layer, clunky as an LLM pipeline substrate.
- **DiskCatalogMaker** — active, but duplicate matching is name+size+dates only (no content
  hashes). Fails the requirement.
- **gocatcli** (successor to archived catcli) — active (v1.2.1 Dec 2025); per-drive catalogs
  with optional checksums stored as **plain JSON**, TUI/FUSE browsing. No built-in dedup, but
  hashes-in-JSON make cross-drive dedup a small external script.
- **Librer** — open-source GUI cataloger built exactly for removable media with CRC hashing and
  cross-record duplicate search; actively developed, but GUI-centric with custom binary records.
- **VVV / GWhere / Basenji** — dead or non-macOS. **Katalog** (Qt, SQLite, SHA-256, cross-device
  dupe search) proves the concept but is GUI-bound and untested on macOS. **dupd** persists to
  SQLite but scans live paths only. **hashdeep/md5deep** — rock-solid recursive hash manifests
  + audit mode, dormant since 2014 but stable and in Homebrew; a fine manifest generator.
  **multi-machine-dedup** (Rust, ~13 commits) validates the label-per-drive SQLite design.

### Index platforms

- **diskover** (Community Edition) — Python crawler → Elasticsearch → web UI. Point-in-time
  per-drive indices survive unmounting, and raw ES queries are great for LLM integration. But
  the **dupes-finder/hashing plugin is paid-tier only** — CE has no content hashing — and the
  ES stack is heavy for a single Mac (~4GB). Active (v2.3.5 Feb 2026). Overkill here.

### LLM/AI file organizers (stage 3) — niche is real but immature

- **llama-fs** — hackathon demo, effectively unmaintained, no undo/dry-run. No.
- **Local File Organizer** — local models via Nexa SDK, dry-run + copy-not-move, stalled at
  v0.0.2 prototype. No.
- **AI File Sorter** (v1.8.0, 2026) — the one production-like option: local GGUF or cloud
  models, reads content/EXIF/tags, preview + dry-run + **persistent undo**, native macOS.
  But interactive folder-at-a-time, not a bulk archival pipeline. Mine its UX patterns.
- **FileWizardAI** — small, but notable for caching per-file summaries in SQLite.
- Cross-cutting: **none operate from a pre-built index** (all walk live filesystems), none are
  demonstrated at 100k+ files, none have resumable batch pipelines. Custom tooling driving the
  Claude API against your own catalog is the realistic path.

### Photo endpoint (the family-photos slice of stage 3–4)

- **Immich** — best fit: SHA-1 exact-dup rejection at import, ML similar-photo review UI
  (CLIP), face recognition, fully-offline reverse geocoding, timeline/map, **Storage Template**
  writes human-readable `YYYY/MM/name` trees, first-class OpenAPI (MCP servers already exist).
  Very active (v2.0 stable Oct 2025). Docker on the NAS.
- **PhotoPrism** — files-first `originals/YYYY/MM` layout + XMP sidecars; solid alternative;
  some dedup UI paid-gated; perceptual hashes explicitly not reliable for dedup per its docs.
- **digiKam** — strongest desktop *perceptual* duplicate UI, native macOS app, metadata written
  to files/sidecars; no server/API. Good audit tool, not the endpoint.
- **phockup** — maintained CLI for deterministic EXIF-date `Y/M/D` sorting with dry-run; good
  as a pre-Immich deterministic sort stage. (Elodie is unmaintained; avoid.)

### Archive destination (stage 4)

Community consensus and tool analysis agree:

- **Primary archive = plain, organized folders in open formats on ZFS** (RAIDZ/mirror,
  compression on, snapshots + scrubs). Human-readable and tool-independent for decades.
- **Do not enable ZFS dedup** — even post-2.3 "fast dedup" rarely pays; dedup happens once at
  ingest in your pipeline, so ongoing FS dedup buys nothing.
- **restic or borg as the backup *of* the archive** (encrypted, content-addressed, offsite),
  not as the primary store — repo formats aren't browsable without the tool + password.
- **Perkeep** — beautiful model, but one release in five years; too dormant to bet decades on.

---

## Build recommendation

Custom glue is unavoidable (nothing does stage 3, and stages 1–2 need either git-annex
adoption or ~a few hundred lines of code), so the question is how much to build vs assemble.

### Option A — thin custom indexer + LLM planner (recommended)

A small CLI (Python or Rust) with a **single SQLite database** as the source of truth:

```
drives(id, volume_uuid, label, fs_type, capacity, first_seen, last_scanned, status)
files(id, drive_id, path, size, mtime, blake3, mime, exif_json?, scan_id)
scans(id, drive_id, started, finished, file_count, error_count)
-- unique content = SELECT blake3 ... GROUP BY blake3; locations = all matching rows
classifications(blake3, category, dest_path, confidence, rationale, model, reviewed)
copies(blake3, dest_path, copied_at, verify_hash, verified)
```

Commands: `scan` (attach drive → identify by volume UUID via `diskutil info`, walk, BLAKE3
hash with resumable checkpointing, extract EXIF/light metadata) → `stats`/`dupes` (pure SQL)
→ `classify` (batch Claude API calls over unique files: original paths from *all* copies —
folder names like `wedding-2014/` are strong signals — plus EXIF, MIME, size, and sampled
content/thumbnails for ambiguous cases; emit a **reviewable move-plan**, never auto-execute)
→ `apply` (copy canonical files to RAID, re-hash to verify, record provenance) → `verify-drive`
(prove every file on a drive exists in the archive before the drive is retired).

Design rules learned from the research: copy-never-move; two-tier classification (cheap
heuristics/EXIF/extension rules first, LLM only for the ambiguous remainder); resumable
everything (50 drives × old hardware = interrupted scans and dying disks); route photos to
Immich (external library or upload with storage template) rather than reinventing perceptual
dedup and face/place organization; restic/borg the finished archive.

Why build: ~100 lines gets the hash→SQLite ingestion (per the DIY research), SQL makes
cross-drive dedup trivial, SQLite is the ideal LLM-queryable substrate, and every existing
tool would need this same glue written around it anyway.

### Option B — git-annex as the engine

Register each drive as a directory special remote, `git annex import --no-content` per drive,
get dedup + offline location tracking + verified `copy --to` consolidation for free; store LLM
classifications in `git annex metadata`; use views/branches for the human layout. Proven,
actively maintained plumbing with 15 years of edge cases handled. Costs: learning curve,
git-scale ceiling around a few million files, and you still write the classification stage —
now against a less convenient query surface than SQL.

### Option C — assemble off-the-shelf

NeoFinder (or Librer/gocatcli) for cataloging + its offline duplicate finder, export/AppleScript
into scripts for the LLM stage, Immich for photos. Least code, fastest human-browsable results;
but the machine-readable path out of NeoFinder is clunky (AppleScript / tab-text; XML needs the
Business license), and you end up writing Option A's classification layer regardless.

### Option D — diskover + Elasticsearch

Only worth it if you want dashboards/web UI over the corpus; CE lacks hashing (paid feature),
ES is heavy on a single Mac, and you'd still bolt on your own hasher + classifier.

**Bottom line:** Option A, borrowing components — hashdeep or fclones internals as hashing
reference (or just the `blake3` library), rmlint `--replay` semantics as prior art, AI File
Sorter's preview/undo UX for the plan-review loop, Immich as the photo endpoint, plain folders
on ZFS + restic offsite as the destination. Option B is the serious alternative if you'd rather
adopt battle-tested plumbing and accept its learning curve.
