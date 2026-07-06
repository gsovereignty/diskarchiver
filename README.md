# diskarchiver

A single-user CLI tool (Python 3.13) that consolidates accumulated USB sticks, external drives,
and optical discs into one organized, human-browsable archive with machine-checkable proof that
every source file is either archived-and-verified or explicitly excluded.

Core value — **completeness with proof (G1):** no source drive is retired without a
machine-checkable proof that every file on it is hash-verified in the archive or covered by a
reviewed exclusion. The tool proposes; the human disposes; nothing on a source drive is ever
modified.

See `SPEC.md` for the full normative contract.

## Development

```bash
uv python install 3.13        # provision the runtime (system python may differ)
uv sync                        # install dependencies
uv run pytest -q -m "not slow and not hardware"
uv run diskarchiver --help
```
