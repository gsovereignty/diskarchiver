-- diskarchiver catalog schema — M0 subset of SPEC §10 (normative data model).
--
-- Scope notes:
--   * Tables created here: devices, drives, scans, files, events, files_history.
--   * M1+ tables (tree_instances, objects, classifications, plans, plan_items,
--     exclusions) and M1+ views are intentionally NOT created in M0 — Phase 2
--     EXTENDS this schema (adds columns/tables) rather than migrating it (R-OQ2).
--   * The full §10 `files` column set is created NOW so Phase 2 never migrates it;
--     M1+ columns are present but stay NULL in M0 (R-OQ2 / checker W4).
--   * Uniqueness is UNIQUE(drive_id, path) — one latest-observation row per path
--     (R-OQ1). Generation is carried by scan_id on the scans row, not by any
--     per-generation uniqueness key; the literal D-13 multi-generation key is
--     superseded (see 01-CONTEXT R-OQ1).

-- ── devices: the physical object you hold & retire (§10.2.1) ──────────────────
CREATE TABLE IF NOT EXISTS devices (
  id INTEGER PRIMARY KEY,
  slug TEXT UNIQUE NOT NULL,              -- 'd07-wd-black-1tb' (sticker label)
  physical_desc TEXT NOT NULL,           -- 'black WD 1TB, sticker: photos 2013'
  hw_serial TEXT,
  status TEXT NOT NULL DEFAULT 'active'
    CHECK (status IN ('active','retire-approved','retired')),
  health TEXT NOT NULL DEFAULT 'unknown' -- FR-D5 SMART + read-error monitor verdict
    CHECK (health IN ('unknown','ok','suspect','failing')),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

-- ── drives: one row per VOLUME (a device may hold several) ─────────────────────
CREATE TABLE IF NOT EXISTS drives (
  id INTEGER PRIMARY KEY,
  device_id INTEGER NOT NULL REFERENCES devices(id),
  slug TEXT UNIQUE NOT NULL,             -- 'd07a-macbackup'
  volume_uuid TEXT,                      -- platform volume UUID; NULL on FAT32/optical (G-1)
  fs_signature TEXT,                     -- fstype|volname|serial|size fallback identity
  label TEXT,
  fs_type TEXT,
  capacity_bytes INTEGER,
  -- M0 additive columns beyond §10's literal DDL, consistent with §10 intent:
  free_bytes INTEGER,                    -- FR-D1 free space (B2)
  mount_point TEXT,                      -- persisted attachment binding (FR-D3a/B1)
  attached_at TEXT,                      -- when the mount_point binding was confirmed (B1)
  media_kind TEXT NOT NULL DEFAULT 'rotational'
    CHECK (media_kind IN ('rotational','flash','optical','virtual')),
  status TEXT NOT NULL DEFAULT 'registered'
    CHECK (status IN ('registered','scanned','classified','ingested','verified')),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

-- ── scans: one generation of observing a drive ────────────────────────────────
CREATE TABLE IF NOT EXISTS scans (
  id INTEGER PRIMARY KEY,
  drive_id INTEGER NOT NULL REFERENCES drives(id),
  started_at TEXT NOT NULL,
  finished_at TEXT,
  status TEXT NOT NULL
    CHECK (status IN ('running','interrupted','halted-health','complete','failed')),
  files_seen INTEGER DEFAULT 0,
  bytes_hashed INTEGER DEFAULT 0,
  errors INTEGER DEFAULT 0,
  tool_version TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_scans_drive_status ON scans(drive_id, status);

-- ── files: one row per (drive, path) — the LATEST observation (§10.2) ──────────
CREATE TABLE IF NOT EXISTS files (
  id INTEGER PRIMARY KEY,
  drive_id INTEGER NOT NULL REFERENCES drives(id),
  first_scan_id INTEGER NOT NULL REFERENCES scans(id),
  scan_id INTEGER NOT NULL REFERENCES scans(id),        -- last scan that observed this path
  missing_since_scan_id INTEGER REFERENCES scans(id),   -- created NULL, populated M1+ (§10.2)
  path TEXT NOT NULL,                    -- NFC-normalized, '/'-separated, volume-relative
  path_raw BLOB,                         -- M0 in-scope (populated Plan 01-05): raw bytes iff != NFC (G-4)
  size INTEGER NOT NULL,
  mtime TEXT,
  birthtime TEXT,                        -- FR-P7 earliest-wins
  hash BLOB,                             -- BLAKE3-256; NULL only while scan in flight or on error
  mime TEXT,                             -- M0 in-scope, populated Plan 01-05 (FR-S5)
  kind TEXT,                             -- M0 in-scope, populated Plan 01-05 (FR-S1/S5)
  exif JSON,                             -- M0 in-scope, populated Plan 01-05 (FR-S5)
  bundle_root TEXT,                      -- created NULL, populated M1+ (FR-S7)
  tree_instance_id INTEGER,              -- created NULL, populated M1+ (§12.4). FK to tree_instances
                                         --   omitted in M0: that table is not created until Phase 2.
  companion_group TEXT,                  -- created NULL, populated M1+ (§12.3)
  flags INTEGER NOT NULL DEFAULT 0,      -- bitfield: symlink, hidden, hardlink-dup, container, sensitive-hit
  error TEXT,                            -- errno/message if unreadable (FR-S4)
  UNIQUE (drive_id, path)
);
CREATE INDEX IF NOT EXISTS idx_files_hash ON files(hash, drive_id, size);

-- ── files_history: superseded observations (created empty in M0, §10) ─────────
CREATE TABLE IF NOT EXISTS files_history (
  id INTEGER PRIMARY KEY,
  file_id INTEGER NOT NULL,
  drive_id INTEGER NOT NULL,
  path TEXT NOT NULL,
  size INTEGER,
  mtime TEXT,
  hash BLOB,
  scan_id INTEGER,
  superseded_by_scan_id INTEGER NOT NULL REFERENCES scans(id)
);

-- ── events: FR-R2/R4 audit trail ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY,
  at TEXT NOT NULL,
  actor TEXT NOT NULL,
  kind TEXT NOT NULL,
  subject TEXT NOT NULL,
  detail JSON
);
