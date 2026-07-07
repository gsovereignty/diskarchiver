"""Content-addressed staging (CAS) — the destination-side home of every keep
object and the physical substrate of the G1 completeness proof.

Modules:
  * ``store`` — write-path-verified atomic object publish (FR-I1/FR-I4/D2-15).
  * ``tee``   — bounded destination-write pool sized to dest bandwidth (§11.1).
  * ``cleanup`` — teed-then-skipped auto-clean (D2-13/FR-I2) + gated rejected-plan
    cleanup (FR-I3).
"""
