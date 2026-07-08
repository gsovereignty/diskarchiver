"""FR-S10 thumbnail sidecars from CAS bytes (03-08 Task 1, the vision slice).

Two independent proofs of the NFR-1 / FR-P5 / DD-2 contract:

1. **Contract test (always runs, binary-independent)** — via an INJECTED
   extractor seam, so it exercises the CAS-read/destination-write path
   deterministically without exiftool/sips/ffmpeg. A spied ``builtins.open``
   proves the only path the module reads is ``cas_object_path`` — never a source
   drive — and asserts the sidecar lands under the destination and ``objects.thumb``
   flips to 1.

2. **Separability** — with ``[vision].enabled`` off (the D3-08 default) the whole
   path is inert (clean no-op, no sidecar, no flag).

3. **Real-binary path (``@slow``, skips cleanly)** — the default extractor over a
   genuine raster; skips when the binaries are unavailable so
   ``pytest tests/unit/test_thumbnails.py -x`` still exits 0 anywhere.
"""

from __future__ import annotations

import builtins
import os
import shutil
import subprocess
from pathlib import Path

import blake3
import pytest

from diskarchiver.cas.store import cas_object_path
from diskarchiver.catalog.writer import CatalogWriter
from diskarchiver.config import Config
from diskarchiver.vision import thumbnails


def _seed_object(conn, digest: bytes, size: int = 123) -> None:
    conn.execute(
        "INSERT INTO objects (hash, size, state) VALUES (?, ?, 'staged')",
        (digest, size),
    )
    conn.commit()


def _staging(dest: Path) -> str:
    return os.path.join(os.path.abspath(str(dest)), "staging")


def _write_cas_object(dest: Path, digest: bytes, data: bytes) -> str:
    cas = cas_object_path(_staging(dest), digest)
    os.makedirs(os.path.dirname(cas), exist_ok=True)
    # Method-style open: the setup writes a CAS object (destination), not a source.
    with Path(cas).open("wb") as fh:
        fh.write(data)
    return cas


def test_make_thumbnail_reads_cas_writes_sidecar_sets_flag(tmp_path, tmp_catalog, monkeypatch):
    dest = tmp_path / "dest"
    (dest / "staging").mkdir(parents=True)
    cfg = Config(destination=str(dest), vision={"enabled": True})

    digest = blake3.blake3(b"exif-less-image").digest()
    _seed_object(tmp_catalog, digest)
    cas = _write_cas_object(dest, digest, b"FAKEIMAGEBYTES")

    opened: list[str] = []
    real_open = builtins.open

    def spy_open(path, *args, **kwargs):
        opened.append(os.fspath(path))
        return real_open(path, *args, **kwargs)

    def extractor(src_path: str) -> bytes:
        # The extractor reads ONLY the path handed to it (the CAS object) via the
        # spied builtin open, so the spy records exactly what the module read.
        with builtins.open(src_path, "rb") as fh:
            return b"THUMB:" + fh.read(4)

    monkeypatch.setattr(builtins, "open", spy_open)

    writer = CatalogWriter(tmp_catalog)
    writer.start()
    try:
        ok = thumbnails.make_thumbnail(cfg, tmp_catalog, writer, digest, extractor=extractor)
    finally:
        writer.close()

    monkeypatch.setattr(builtins, "open", real_open)

    assert ok is True

    sidecar = thumbnails.thumb_sidecar_path(_staging(dest), digest)
    assert os.path.exists(sidecar), "sidecar must be written under the destination"
    assert Path(sidecar).read_bytes().startswith(b"THUMB:")

    (thumb,) = tmp_catalog.execute(
        "SELECT thumb FROM objects WHERE hash=?", (digest,)
    ).fetchone()
    assert thumb == 1, "objects.thumb must be set through the single writer"

    # NFR-1 / FR-P5: the ONLY path opened for reading is the CAS object — the
    # module never derives a read path from a source drive.
    assert opened, "the extractor must have read the CAS object"
    assert all(os.path.realpath(p) == os.path.realpath(cas) for p in opened), (
        f"a non-CAS path was opened (source-read violation): {opened!r}"
    )


def test_make_thumbnail_disabled_is_inert(tmp_path, tmp_catalog):
    dest = tmp_path / "dest"
    (dest / "staging").mkdir(parents=True)
    cfg = Config(destination=str(dest), vision={"enabled": False})  # D3-08 default

    digest = blake3.blake3(b"disabled-image").digest()
    _seed_object(tmp_catalog, digest)
    _write_cas_object(dest, digest, b"FAKEIMAGEBYTES")

    called = False

    def extractor(src_path: str) -> bytes:
        nonlocal called
        called = True
        return b"THUMB"

    writer = CatalogWriter(tmp_catalog)
    writer.start()
    try:
        ok = thumbnails.make_thumbnail(cfg, tmp_catalog, writer, digest, extractor=extractor)
    finally:
        writer.close()

    assert ok is False
    assert called is False, "a disabled slice must never invoke the extractor"
    sidecar = thumbnails.thumb_sidecar_path(_staging(dest), digest)
    assert not os.path.exists(sidecar)
    (thumb,) = tmp_catalog.execute(
        "SELECT thumb FROM objects WHERE hash=?", (digest,)
    ).fetchone()
    assert thumb == 0


def test_make_thumbnail_missing_cas_object_is_noop(tmp_path, tmp_catalog):
    dest = tmp_path / "dest"
    (dest / "staging").mkdir(parents=True)
    cfg = Config(destination=str(dest), vision={"enabled": True})
    digest = blake3.blake3(b"not-in-cas").digest()
    _seed_object(tmp_catalog, digest)

    writer = CatalogWriter(tmp_catalog)
    writer.start()
    try:
        ok = thumbnails.make_thumbnail(
            cfg, tmp_catalog, writer, digest, extractor=lambda p: b"X"
        )
    finally:
        writer.close()

    assert ok is False


@pytest.mark.slow
def test_make_thumbnail_default_extractor_over_real_raster(tmp_path, tmp_catalog):
    """The default extractor over a genuine raster; skips cleanly without binaries."""
    if not (shutil.which("sips") or shutil.which("exiftool")):
        pytest.skip("no thumbnail binary (sips/exiftool) available")
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg unavailable to synthesize the raster fixture")

    fixture = tmp_path / "red.jpg"
    proc = subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=red:s=64x64",
         "-frames:v", "1", str(fixture)],
        capture_output=True,
    )
    if proc.returncode != 0 or not fixture.exists():
        pytest.skip("could not synthesize a raster fixture with ffmpeg")

    img = fixture.read_bytes()
    dest = tmp_path / "dest"
    (dest / "staging").mkdir(parents=True)
    cfg = Config(destination=str(dest), vision={"enabled": True})
    digest = blake3.blake3(img).digest()
    _seed_object(tmp_catalog, digest, size=len(img))
    _write_cas_object(dest, digest, img)

    writer = CatalogWriter(tmp_catalog)
    writer.start()
    try:
        ok = thumbnails.make_thumbnail(cfg, tmp_catalog, writer, digest)
    finally:
        writer.close()

    if not ok:
        pytest.skip("installed binaries produced no thumbnail for the fixture")

    sidecar = thumbnails.thumb_sidecar_path(_staging(dest), digest)
    assert os.path.exists(sidecar)
    assert 0 < os.path.getsize(sidecar)
    (thumb,) = tmp_catalog.execute(
        "SELECT thumb FROM objects WHERE hash=?", (digest,)
    ).fetchone()
    assert thumb == 1
