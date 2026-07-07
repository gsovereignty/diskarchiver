-- diskarchiver catalog schema — dir_decisions ledger (migration 003, D2-18, §8.6.1).
--
-- Scope notes:
--   * This script is migration 003. It EXTENDS the M1 schema (R-OQ2): it only
--     CREATEs the dir_decisions table + its lookup index. It ALTERs/rebuilds
--     NOTHING and populates NO rows. Guarded IF NOT EXISTS so re-apply is a no-op.
--   * dir_decisions is a NEW directory-granularity Gate-1 verdict ledger — it is
--     NOT a SPEC §10 table. It is the durable home for the D2-01 directory-level
--     decision surface and the §8.6.1 "decision group" unit: each human verdict at
--     a directory node (approve-skip / reject-keep / defer) is one row here, and it
--     cascades to the subtree with most-specific-path-wins child-override (D2-18).
--   * Tier-1 PROPOSED skips live in `classifications` (tier='rule', status='proposed')
--     from 02-04. `dir_decisions` records ONLY the HUMAN Gate-1 directory verdict;
--     the two never collide. The per-object retirement-proof rows that `v_unaccounted`
--     cites still live in `classifications` — materialize_skips() writes them
--     (stage='disposition', tier='manual', status='approved') from these verdicts.

CREATE TABLE IF NOT EXISTS dir_decisions (
  id INTEGER PRIMARY KEY,
  drive_id INTEGER NOT NULL REFERENCES drives(id),
  dir TEXT NOT NULL,                     -- drive-relative directory node path,
                                         --   no trailing slash, POSIX-normalized
  verdict TEXT NOT NULL
    CHECK (verdict IN ('approve-skip','reject-keep','defer')),
  reason TEXT,                           -- skip:<reason> annotation carried from the
                                         --   Tier-1 proposed skip; NULL for reject-keep
  source TEXT NOT NULL,                  -- 'rule:<id>' or 'manual'
  decision_group TEXT,                   -- §8.6.1 decision-group id = Tier-1 rule hit-set id
  status TEXT NOT NULL DEFAULT 'approved'
    CHECK (status IN ('approved','superseded')),  -- re-decide supersedes the prior verdict
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_dir_decisions_lookup
  ON dir_decisions(drive_id, dir, status);
