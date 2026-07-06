"""Per-format content-signal corpus for FR-S5 (Plan 01-05).

Exercises the inline signal extraction that lets classification run later without
ever re-reading the source drive:

  * ``sniff_mime`` identifies formats by *magic bytes*, not the extension (so a
    PNG saved as ``.txt`` still sniffs ``image/png``);
  * ``derive_kind`` maps MIME (or a text fallback) to a coarse ``kind``;
  * ``sniff_text_encoding`` distinguishes UTF-8 from a legacy single-byte
    (Latin-1/CP1252) document;
  * :class:`ExifBatch` extracts selective EXIF (DateTimeOriginal / Make …) from a
    real JPEG through ONE long-lived exiftool ``-stay_open`` process (Pitfall 7).
"""

from __future__ import annotations

import base64
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from diskarchiver.scan import signals

# A minimal but valid 1x1 baseline JPEG (no EXIF yet — the fixture injects it).
_MINIMAL_JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQEAAAAAAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRof"
    "Hh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/wAALCAABAAEBAREA/8QAFAAB"
    "AAAAAAAAAAAAAAAAAAAACP/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AfwD/2Q=="
)

# 8-byte PNG signature + a partial IHDR — enough for a magic-byte sniff.
_PNG_HEADER = bytes.fromhex("89504e470d0a1a0a") + b"\x00\x00\x00\rIHDR" + b"\x00" * 16


@pytest.fixture(scope="session")
def exiftool_exe(tmp_path_factory) -> str:
    """Resolve a runnable exiftool, wrapping a broken shebang via perl if needed.

    exiftool ships as a Perl script; some installs carry a stale interpreter
    shebang. We prefer the on-PATH executable, fall back to ``perl <script>``
    behind a tiny wrapper, and skip only when neither works.
    """
    exe = shutil.which("exiftool")
    if exe:
        try:
            subprocess.run([exe, "-ver"], capture_output=True, check=True, timeout=15)
            return exe
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
            pass
        perl = shutil.which("perl")
        if perl:
            try:
                subprocess.run([perl, exe, "-ver"], capture_output=True, check=True, timeout=15)
            except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
                pytest.skip("no runnable exiftool available")
            wrapper = tmp_path_factory.mktemp("exiftool") / "exiftool"
            wrapper.write_text(f'#!/bin/sh\nexec "{perl}" "{exe}" "$@"\n')
            wrapper.chmod(0o755)
            return os.fspath(wrapper)
    pytest.skip("exiftool not installed")


@pytest.fixture
def jpeg_with_exif(tmp_path: Path, exiftool_exe: str) -> Path:
    """A real JPEG on disk carrying DateTimeOriginal + Make (injected by exiftool)."""
    p = tmp_path / "photo.jpg"
    p.write_bytes(_MINIMAL_JPEG)
    subprocess.run(
        [
            exiftool_exe,
            "-DateTimeOriginal=2019:05:01 12:00:00",
            "-Make=Canon",
            "-Model=TestCam",
            "-overwrite_original",
            os.fspath(p),
        ],
        capture_output=True,
        check=True,
        timeout=15,
    )
    return p


# ── MIME sniff (magic bytes, not extension) ────────────────────────────────────
def test_mime_from_magic_bytes_jpeg_and_png():
    assert signals.sniff_mime(_MINIMAL_JPEG) == "image/jpeg"
    assert signals.sniff_mime(_PNG_HEADER) == "image/png"


def test_mime_ignores_lying_extension(tmp_path: Path):
    # PNG content deliberately stored under a .txt name — magic bytes win.
    mislabeled = tmp_path / "note.txt"
    mislabeled.write_bytes(_PNG_HEADER)
    buffer = mislabeled.read_bytes()
    mime = signals.sniff_mime(buffer)
    assert mime == "image/png"
    assert signals.derive_kind(mime, buffer) == "image"


def test_mime_none_for_unrecognized_binary():
    blob = bytes(range(256))  # no recognizable magic, contains NUL
    assert signals.sniff_mime(blob) is None
    assert signals.derive_kind(None, blob) is None  # NUL byte => not text


# ── text-encoding sniff ────────────────────────────────────────────────────────
def test_text_encoding_utf8_vs_latin1_differ():
    utf8 = "café résumé\n".encode("utf-8")
    latin1 = "café résumé\n".encode("latin-1")
    enc_utf8 = signals.sniff_text_encoding(utf8)
    enc_latin1 = signals.sniff_text_encoding(latin1)
    assert enc_utf8 == "utf-8"
    assert enc_latin1 is not None
    assert enc_latin1 != enc_utf8
    # Both classify as text via the no-MIME fallback.
    assert signals.derive_kind(None, utf8) == "text"
    assert signals.derive_kind(None, latin1) == "text"


# ── EXIF via one long-lived -stay_open process ─────────────────────────────────
def test_exif_batch_extracts_selective_tags(jpeg_with_exif: Path, exiftool_exe: str):
    with signals.ExifBatch(executable=exiftool_exe) as batch:
        exif = batch.extract(os.fspath(jpeg_with_exif))
    assert exif  # non-empty
    assert exif.get("DateTimeOriginal", "").startswith("2019")
    assert exif.get("Make") == "Canon"


def test_exif_batch_reuses_one_process(jpeg_with_exif: Path, exiftool_exe: str):
    # A single ExifBatch handles many files against the same -stay_open process.
    with signals.ExifBatch(executable=exiftool_exe) as batch:
        first = batch.extract(os.fspath(jpeg_with_exif))
        second = batch.extract(os.fspath(jpeg_with_exif))
    assert first == second
    assert first.get("Make") == "Canon"
