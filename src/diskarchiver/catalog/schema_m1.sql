-- diskarchiver catalog schema — M1 extension of SPEC §10 (normative data model).
--
-- Scope notes:
--   * This script is migration 002. It EXTENDS the M0 baseline (schema.sql) rather
--     than migrating it (R-OQ2): it only CREATEs the deferred §10 tables, indexes,
--     and views. It ALTERs/rebuilds NOTHING and populates NO rows.
--   * The M0 `files` table already carries every M1 column created-NULL
--     (tree_instance_id, bundle_root, companion_group, flags) and the covering
--     index idx_files_hash(hash, drive_id, size); this script must not touch it.
--     Note: files.tree_instance_id intentionally lacks the SPEC §10 FK clause —
--     that table did not exist in M0 and rebuilding files to add the FK would be a
--     destructive migration (R-OQ2). The reference stays advisory.
--   * plans / plan_items are created EMPTY here (M3 populates them) purely so that
--     v_unaccounted — which joins plan_items — compiles (RESEARCH Pitfall 7),
--     mirroring the M0 precedent of creating all `files` columns up front.
--   * Every statement is guarded IF NOT EXISTS so re-apply is a safe no-op.
--   * Parent tables precede children so FK references resolve with foreign_keys=ON.

-- ── tree_instances: detected bundles & coherent trees (§10, FR-S7, G-9, §12.4) ──
CREATE TABLE IF NOT EXISTS tree_instances (
  id INTEGER PRIMARY KEY,
  drive_id INTEGER NOT NULL REFERENCES drives(id),
  root_path TEXT NOT NULL,
  kind TEXT NOT NULL,                    -- 'bundle:<ext>' | 'project:<marker>' | 'album'
                                         --   | 'backup:time-machine' (FR-S12/FR-C10)
  tree_hash BLOB NOT NULL,               -- Merkle: BLAKE3 over sorted (member relpath, member hash) pairs
  member_count INTEGER NOT NULL,
  total_bytes INTEGER NOT NULL,
  max_mtime TEXT,
  -- Non-SPEC-literal column (RESEARCH Pattern 4 / Q-29): set to 1 when any member is
  -- an unreadable/sentinel hash, so the planner never treats this tree as a
  -- cross-drive dedup match until the errors resolve or are waived.
  incomplete INTEGER NOT NULL DEFAULT 0,
  UNIQUE (drive_id, root_path)
);
CREATE INDEX IF NOT EXISTS idx_trees_hash ON tree_instances(tree_hash);

-- ── objects: unique content, keyed by BLAKE3-256 hash (§10) ───────────────────
CREATE TABLE IF NOT EXISTS objects (
  hash BLOB PRIMARY KEY,
  size INTEGER NOT NULL,
  state TEXT NOT NULL DEFAULT 'pending'  -- pending → staged (in CAS, FR-I1)
    CHECK (state IN ('pending','staged','archived')),  --   → archived (FR-P3)
  staged_at TEXT,
  archived_at TEXT,
  sensitive INTEGER NOT NULL DEFAULT 0,  -- FR-S11: forces keep + sensitive/ placement
  thumb INTEGER NOT NULL DEFAULT 0       -- thumbnail present in CAS sidecar (FR-S10)
);

-- ── classifications: selection/placement verdicts (§10, FR-C9/FR-C1) ─────────
CREATE TABLE IF NOT EXISTS classifications (
  hash BLOB NOT NULL REFERENCES objects(hash),
  stage TEXT NOT NULL CHECK (stage IN ('disposition','placement')),  -- FR-C9 / FR-C1
  tier TEXT NOT NULL CHECK (tier IN ('rule','llm','manual')),
  source TEXT NOT NULL,                  -- rule_id | model+prompt_version | user
  category TEXT NOT NULL,                -- selection stage (stored token 'disposition'): 'keep' | 'skip:<reason>' (FR-C9);
                                         --   placement: taxonomy node
  dest_suggestion TEXT,                  -- placement stage only
  confidence REAL,
  rationale TEXT,
  input_digest TEXT,                     -- hash of exactly what the model saw (FR-C5)
  status TEXT NOT NULL DEFAULT 'proposed'
    CHECK (status IN ('proposed','approved','modified','rejected','superseded')),
  created_at TEXT NOT NULL,
  PRIMARY KEY (hash, stage, tier, source)  -- cross-tier resolution rule: §8.6.1
);
CREATE INDEX IF NOT EXISTS idx_classifications_lookup
  ON classifications(hash, stage, status);  -- v_unaccounted approved-skip branch (NFR-4)

-- ── plans: created EMPTY in M1 (M3 populates) so v_unaccounted compiles (§10) ──
CREATE TABLE IF NOT EXISTS plans (
  id INTEGER PRIMARY KEY,
  created_at TEXT NOT NULL,
  taxonomy_version TEXT NOT NULL,        -- taxonomy the plan was compiled against (FR-P6)
  status TEXT NOT NULL DEFAULT 'draft'
    CHECK (status IN ('draft','in-review','approved','applying','applied','superseded')),
  notes TEXT
);

-- ── plan_items: created EMPTY in M1; exactly one of hash / tree_instance_id set ──
CREATE TABLE IF NOT EXISTS plan_items (
  id INTEGER PRIMARY KEY,
  plan_id INTEGER NOT NULL REFERENCES plans(id),
  hash BLOB REFERENCES objects(hash),    -- single-object placement
  tree_instance_id INTEGER REFERENCES tree_instances(id),  -- whole-tree placement (§12.4)
  src_sighting_id INTEGER REFERENCES files(id),  -- sighting whose name/dir context won (§12.2/§12.3)
  dest_path TEXT NOT NULL UNIQUE,        -- collision-resolved, archive-relative (§12.2)
  companion_group TEXT,                  -- pairing key for FR-F2 (§12.3)
  status TEXT NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending','applied','verified','failed','skipped')),
  CHECK ((hash IS NULL) != (tree_instance_id IS NULL))
);
CREATE INDEX IF NOT EXISTS idx_plan_items_hash ON plan_items(hash);
CREATE INDEX IF NOT EXISTS idx_plan_items_tree ON plan_items(tree_instance_id);
                                         -- v_unaccounted verified-in-archive branch (NFR-4)

-- ── exclusions: manual excludes + error waivers, cited by FR-V3 (§10) ─────────
CREATE TABLE IF NOT EXISTS exclusions (   -- rule/LLM skips live in classifications, §8.6.1
  id INTEGER PRIMARY KEY,
  rule_id TEXT NOT NULL,                 -- rules-config id | 'manual' | waiver reference
  scope TEXT NOT NULL CHECK (scope IN ('object','path-pattern','error-waiver')),
  hash BLOB,
  pattern TEXT,
  file_id INTEGER REFERENCES files(id),  -- error-waiver target (FR-S4/FR-V3)
  rationale TEXT NOT NULL,
  created_at TEXT NOT NULL
);

-- ── Views ─────────────────────────────────────────────────────────────────────
-- v_object_locations: one row per object → each drive/path sighting (§10 prose).
-- Filtered to hashed sightings so the covering idx_files_hash can be used to skip
-- the NULL-hash (in-flight/errored) rows.
CREATE VIEW IF NOT EXISTS v_object_locations AS
SELECT f.hash,
       f.drive_id,
       f.path,
       f.size,
       f.mtime,
       f.birthtime
FROM files f
WHERE f.hash IS NOT NULL;

-- v_dupes: objects sighted on more than one drive (§10 prose, FR-Q2). Selects only
-- (hash, drive_id, size) and GROUPs BY hash so the plan streams off the covering
-- idx_files_hash(hash, drive_id, size) with no per-row table probe (NFR-4).
CREATE VIEW IF NOT EXISTS v_dupes AS
SELECT f.hash,
       f.size,
       COUNT(DISTINCT f.drive_id) AS drive_count,
       COUNT(*) AS sighting_count
FROM files f
WHERE f.hash IS NOT NULL
GROUP BY f.hash
HAVING COUNT(DISTINCT f.drive_id) > 1;

-- v_drive_novelty: per-drive object/byte totals vs objects seen ONLY on that drive
-- (§10 prose, FR-Q3). Both sub-aggregations touch only (hash, drive_id, size), so
-- they resolve through the covering idx_files_hash (NFR-4).
CREATE VIEW IF NOT EXISTS v_drive_novelty AS
SELECT loc.drive_id,
       COUNT(*) AS objects_total,
       SUM(loc.size) AS bytes_total,
       SUM(CASE WHEN dc.drive_count = 1 THEN 1 ELSE 0 END) AS objects_novel,
       SUM(CASE WHEN dc.drive_count = 1 THEN loc.size ELSE 0 END) AS bytes_novel
FROM (
  SELECT f.drive_id, f.hash, MIN(f.size) AS size
  FROM files f
  WHERE f.hash IS NOT NULL
  GROUP BY f.drive_id, f.hash
) loc
JOIN (
  SELECT f.hash, COUNT(DISTINCT f.drive_id) AS drive_count
  FROM files f
  WHERE f.hash IS NOT NULL
  GROUP BY f.hash
) dc ON dc.hash = loc.hash
GROUP BY loc.drive_id;

-- v_object_earliest_times: earliest birthtime & earliest mtime per object across all
-- sightings (§10 prose, feeds FR-P7). GROUP BY hash uses idx_files_hash for grouping.
CREATE VIEW IF NOT EXISTS v_object_earliest_times AS
SELECT f.hash,
       MIN(f.birthtime) AS earliest_birthtime,
       MIN(f.mtime) AS earliest_mtime
FROM files f
WHERE f.hash IS NOT NULL
GROUP BY f.hash;

-- v_unaccounted: files on a drive not yet safe to lose (§10, FR-V3). Verbatim from
-- SPEC §10 lines 898–914 — its plan_items/classifications/exclusions joins are why
-- those tables must exist (empty is fine) for this view to compile.
CREATE VIEW IF NOT EXISTS v_unaccounted AS
SELECT f.drive_id, f.id AS file_id, f.path, f.hash, f.error
FROM files f
WHERE f.scan_id = (SELECT MAX(s.id) FROM scans s                 -- latest COMPLETE scan only
                   WHERE s.drive_id = f.drive_id AND s.status = 'complete')
  AND f.missing_since_scan_id IS NULL
  AND NOT EXISTS (SELECT 1 FROM plan_items pi                    -- (a) verified in archive
                  WHERE pi.status = 'verified'
                    AND (pi.hash = f.hash
                         OR pi.tree_instance_id = f.tree_instance_id))
  AND NOT EXISTS (SELECT 1 FROM classifications c                -- (b) approved skip (§8.6.1)
                  WHERE c.hash = f.hash AND c.stage = 'disposition'
                    AND c.category LIKE 'skip:%' AND c.status = 'approved')
  AND NOT EXISTS (SELECT 1 FROM exclusions e                     -- (c) manual exclusion /
                  WHERE (e.scope = 'object'       AND e.hash = f.hash)      --     error waiver
                     OR (e.scope = 'path-pattern' AND f.path GLOB e.pattern)
                     OR (e.scope = 'error-waiver' AND e.file_id = f.id));
