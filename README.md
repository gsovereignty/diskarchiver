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

## Usage

The core loop for bringing a drive into the archive is `register` → `attach` → `scan` → `status`.

```bash
# 1. Register a drive the first time you see it.
#    Run it with no path and it lists the currently-mounted volumes and lets you
#    pick one interactively, then prompts for a physical description:
uv run diskarchiver register
#    …or pass the mount path and description explicitly (scripting escape):
uv run diskarchiver register /Volumes/BACKUP "black WD 1TB, sticker: photos 2013"

# 2. Attach it (every time you plug it in) to confirm identity + bind the mount.
uv run diskarchiver attach /Volumes/BACKUP

# 3. Scan it read-only into the BLAKE3 catalog (resumable; never writes to the source).
uv run diskarchiver scan blue-usb-32g

# 4. See the fleet dashboard, or one drive's counts + health.
uv run diskarchiver status
uv run diskarchiver status blue-usb-32g
```

> **Note:** the scan/catalog pipeline (layer L1) is currently *unverified inventory* pending
> re-verification — see the resume block at the top of this file. Treat these commands as the
> intended interface, not a proven end-to-end flow.

## Development

```bash
uv python install 3.13        # provision the runtime (system python may differ)
uv sync                        # install dependencies
uv run pytest -q -m "not slow and not hardware"
uv run diskarchiver --help
```
