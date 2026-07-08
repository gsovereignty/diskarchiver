-- diskarchiver catalog schema — scan path-exclusion column (migration 004).
--
-- Scope notes:
--   * This script is migration 004. It EXTENDS the schema with ONE forward-only
--     column: files.excluded_reason. The baseline schema.sql is FROZEN — the
--     files table already exists by migration 001, so the column is added here
--     via ALTER TABLE ... ADD COLUMN (never by editing schema.sql, which would
--     double-add the column on a fresh DB).
--   * files.excluded_reason is BOTH the queryable "is excluded" predicate
--     (excluded_reason IS NOT NULL) AND the reason store ('user-requested' for a
--     CLI --exclude pattern, 'config' for a [scan].exclude pattern). It is NOT
--     reused from `error` (which status counts as a read-error and resume treats
--     as done) nor `flags` (a bitfield that cannot carry the reason string).
--   * G1 (completeness with proof): an excluded regular file is still enumerated
--     and gets a durable files row — hash NULL, excluded_reason set — so each
--     regular-file row partitions cleanly into exactly one of {hashed / errored /
--     excluded}, which is what makes the completeness balance machine-checkable.
--     Exclusion is a first-class audited disposition, never a silent drop.

ALTER TABLE files ADD COLUMN excluded_reason TEXT;
