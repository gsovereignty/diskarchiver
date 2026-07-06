"""Chaos suite (NFR-2): destructive interruption tests (kill -9 / unplug).

Marked ``slow`` and excluded from the quick sampling run; these launch a real
scan subprocess and ``kill -9`` it mid-stream to prove catalog-as-checkpoint
resume (D-13/D-14).
"""
