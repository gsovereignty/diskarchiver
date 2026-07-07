"""FR-C3 bounded placement excerpt read from the CAS (03-05 Task 3).

``excerpt.read_excerpt`` reads the first N KB (config ``[classify]
.placement_excerpt_kb``) of an object's bytes via ``cas.store.cas_object_path`` —
the CAS ONLY, never a source drive (NFR-1/FR-P5/DD-2). The spy test mirrors the
03-08 thumbnail no-source-read assertion: it records every path ``open`` touches
and proves the sole read is the CAS object path, bounded to N KB.
"""

from __future__ import annotations

import builtins
import os

import blake3

from diskarchiver.cas.store import cas_object_path
from diskarchiver.classify import excerpt
from diskarchiver.config import Config


def _digest(label: str) -> bytes:
    return blake3.blake3(label.encode("utf-8")).digest()


def _seed_cas(destination, digest: bytes, data: bytes) -> str:
    staging_root = os.path.join(os.path.abspath(destination), "staging")
    path = cas_object_path(staging_root, digest)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)
    return path


def test_read_excerpt_reads_only_cas_path_bounded_to_n_kb(tmp_path, monkeypatch) -> None:
    digest = _digest("household-budget")
    body = b"A" * (10 * 1024)  # 10 KB in the CAS; excerpt bound is 4 KB
    cas_path = _seed_cas(tmp_path, digest, body)

    cfg = Config(destination=os.fspath(tmp_path), classify={"placement_excerpt_kb": 4})

    opened: list[str] = []
    real_open = builtins.open

    def spy_open(file, *args, **kwargs):
        opened.append(os.fspath(file))
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", spy_open)
    text = excerpt.read_excerpt(cfg, digest)

    # The ONLY path opened is the CAS object path — never a source drive.
    assert opened == [cas_path]
    # Bounded to exactly N KB (4096 bytes), never the whole 10 KB object.
    assert len(text) == 4 * 1024
    assert text == "A" * (4 * 1024)


def test_read_excerpt_absent_destination_returns_empty(tmp_path) -> None:
    # No destination configured (FR-I5 index-only mode) → no CAS → empty excerpt.
    cfg = Config(destination=None)
    assert excerpt.read_excerpt(cfg, _digest("nope")) == ""


def test_read_excerpt_missing_object_returns_empty(tmp_path) -> None:
    cfg = Config(destination=os.fspath(tmp_path), classify={"placement_excerpt_kb": 4})
    # The CAS object was never staged → a clean empty excerpt, never a crash.
    assert excerpt.read_excerpt(cfg, _digest("missing")) == ""
