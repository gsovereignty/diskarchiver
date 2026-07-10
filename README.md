# diskarchiver

> **Picking this back up after a while?** Read these three, in order, before writing any code:
>
> 1. **`.planning/STATE.md`** — the single source of truth for *where you are right now*: current
>    layer, what's in flight, and the last thing that happened. Start here every time.
> 2. **`.planning/ROADMAP.md`** — the 13-layer pipeline (`L1 scan → L2 catalogue → … → L13 photos`)
>    and what each layer must deliver. This is the map; STATE.md is the "you are here" pin.
> 3. **`SPEC.md`** — the normative contract behind it all (only when you need the *why* of a decision).
>
> **Important context (as of 2026-07-10):** a verification reset (quick `260710-k1r`) **voided every
> prior "done"/"verified" claim.** Existing code in `src/` is *unverified inventory, not progress* —
> `0 / 13` layers are verified. The current job is re-verifying **L1 (Scan + Catalog)** from scratch,
> then building the new **L2 (Catalogue)** layer.
>
> **To resume the workflow:** `/gsd-progress` shows the board; `/gsd-discuss-phase 1` or
> `/gsd-plan-phase 1` continues L1. GSD planning docs live in `.planning/`.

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
