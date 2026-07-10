---
phase: quick-260710-mcr
plan: 01
type: execute
wave: 1
depends_on: []
files_modified:
  - src/diskarchiver/platform/base.py
  - src/diskarchiver/platform/macos.py
  - src/diskarchiver/platform/linux.py
  - src/diskarchiver/platform/windows.py
  - src/diskarchiver/commands/register.py
  - src/diskarchiver/cli.py
  - tests/conftest.py
  - tests/unit/test_platform.py
  - tests/integration/test_register.py
autonomous: true
requirements: [FR-D1, FR-D2]

must_haves:
  truths:
    - "Running `diskarchiver register` with no path enumerates the currently-mounted candidate volumes and presents a numbered interactive picker showing label, fs_type, capacity, free space and media_kind per row"
    - "Selecting a volume from the picker registers that volume using the exact same create_drive core as the explicit-path form"
    - "Running `diskarchiver register <path> \"<description>\" [--slug]` still behaves exactly as before (non-interactive scripting escape)"
    - "The mandatory physical description is prompted for when omitted, and empty descriptions are still refused (FR-D1)"
    - "Volume enumeration is READ-ONLY — no code path writes to any source volume (NFR-1)"
    - "All OS-specific enumeration lives behind the Platform interface; register.py contains no /Volumes string handling (DD-11)"
  artifacts:
    - path: "src/diskarchiver/platform/base.py"
      provides: "MountCandidate dataclass + abstract Platform.list_volumes()"
      contains: "class MountCandidate"
    - path: "src/diskarchiver/platform/macos.py"
      provides: "MacOSPlatform.list_volumes() scanning /Volumes read-only"
      contains: "def list_volumes"
    - path: "src/diskarchiver/commands/register.py"
      provides: "Interactive volume picker branch reusing create_drive"
    - path: "src/diskarchiver/cli.py"
      provides: "register with optional PATH/DESCRIPTION positionals"
  key_links:
    - from: "src/diskarchiver/commands/register.py"
      to: "platform.list_volumes"
      via: "call when path is None"
      pattern: "list_volumes"
    - from: "src/diskarchiver/commands/register.py"
      to: "create_drive"
      via: "single insert core for both interactive and explicit paths"
      pattern: "create_drive"
---

<objective>
Make `diskarchiver register` interactive by default: when no mount path is supplied it enumerates the currently-mounted candidate volumes and lets the user pick one from a numbered list, while preserving the existing `register <path> "<description>"` positional form as a non-interactive scripting escape.

Purpose: Today the user must know and type the mount path. On a machine with ~50 drives cycling through USB ports, the tool already knows which volumes are mounted — it should offer them. This mirrors how `attach` keeps `--confirm <slug>` alongside its interactive prompt.

Output: A new read-only volume-enumeration seam on the `Platform` interface (macOS-implemented, Linux/Windows stubbed), an interactive picker in `register.py` that reuses the same `create_drive` core, and tests covering enumeration listing, the interactive selection flow, and the unchanged explicit-path behavior.
</objective>

<execution_context>
@$HOME/.claude/get-shit-done/workflows/execute-plan.md
@$HOME/.claude/get-shit-done/templates/summary.md
</execution_context>

<context>
@CLAUDE.md
@.planning/STATE.md
@src/diskarchiver/commands/register.py
@src/diskarchiver/commands/attach.py
@src/diskarchiver/platform/base.py
@src/diskarchiver/platform/macos.py
@src/diskarchiver/platform/linux.py
@src/diskarchiver/platform/windows.py
@src/diskarchiver/commands/__init__.py
@src/diskarchiver/cli.py
@tests/conftest.py
@tests/unit/test_platform.py
@tests/integration/test_register.py
</context>

<tasks>

<task type="auto" tdd="true">
  <name>Task 1: Add a read-only volume-enumeration seam to the Platform interface</name>
  <files>src/diskarchiver/platform/base.py, src/diskarchiver/platform/macos.py, src/diskarchiver/platform/linux.py, src/diskarchiver/platform/windows.py, tests/conftest.py, tests/unit/test_platform.py</files>
  <behavior>
    - `MountCandidate` frozen dataclass exists in base.py carrying `mount: str` plus `identity: VolumeIdentity`.
    - `Platform.list_volumes()` is an `@abstractmethod` returning `list[MountCandidate]`.
    - macOS `list_volumes()` scans `/Volumes`, skips the boot/root volume (the entry whose realpath is `/`), calls the existing identity path per remaining mount, and returns one `MountCandidate` per successfully-identified volume; a volume whose identity probe raises is skipped (degrade, never abort), mirroring the try/except discipline in `resolve_device_node`/`list_time_machine_snapshots`.
    - The `/Volumes` scan directory is factored into a pure helper (e.g. `_list_volume_mounts(volumes_dir)`) so it is unit-testable against a tmp directory containing fake volume dirs plus a symlink to `/` (no real drive, no `@slow`).
    - LinuxPlatform.list_volumes() and WindowsPlatform.list_volumes() raise `NotImplementedError(_MSG)` matching the existing skeletal-stub convention.
    - `fake_platform` conftest fixture exposes `list_volumes` returning two distinct duck-typed candidates (different `mount`/`label`), each with a nested `identity` namespace of the same shape it already returns from `volume_identity`.
  </behavior>
  <action>
Add a frozen `MountCandidate` dataclass to `src/diskarchiver/platform/base.py` next to `VolumeIdentity`: fields `mount: str` and `identity: VolumeIdentity`. It pairs a mount path with its captured FR-D1 identity so the register picker can render distinguishing columns and then register the chosen mount without a second identity definition. Add `list_volumes(self) -> list[MountCandidate]` as an `@abstractmethod` on `Platform`, documented as READ-ONLY enumeration of currently-mounted candidate source volumes (NFR-1/G5): it must never write to, remount, or modify any volume.

In `src/diskarchiver/platform/macos.py`, add a module-level pure helper `_list_volume_mounts(volumes_dir)` that `os.scandir`s the directory, returns the child mount paths, and skips the boot/root volume by excluding any entry whose `os.path.realpath` resolves to `/` (the macOS boot volume surfaces under `/Volumes` as a symlink to `/`). Implement `MacOSPlatform.list_volumes()` to call `_list_volume_mounts("/Volumes")`, and for each mount call `self.volume_identity(mount)` inside a `try/except (OSError, subprocess.SubprocessError, ValueError)` that skips (continues past) any volume whose probe fails — never raising — appending a `MountCandidate(mount=mount, identity=identity)` for each success. Use ONLY read-only operations (`os.scandir`, `os.path.realpath`, and the existing read-only `diskutil info -plist` via `volume_identity`); do not add any write, mount, unmount, or remount call (NFR-1).

In `src/diskarchiver/platform/linux.py` and `src/diskarchiver/platform/windows.py`, add `def list_volumes(self) -> list: raise NotImplementedError(_MSG)` following the existing stub methods verbatim in style (import `MountCandidate` only if used in an annotation; a bare `list` return annotation is acceptable to avoid an unused import).

In `tests/conftest.py`, extend the `fake_platform` `SimpleNamespace` with a `list_volumes` callable returning two duck-typed candidates — each a `types.SimpleNamespace(mount=..., identity=types.SimpleNamespace(...))` with distinct `mount` and `label` values but the same field shape the existing `_identity` closure produces. Keep it duck-typed (no import of `platform.base`), consistent with the fixture's stated contract.

In `tests/unit/test_platform.py`, add: (a) a test that `_list_volume_mounts` against a `tmp_path` containing two fake volume subdirs plus a symlink named like a boot volume pointing at `/` returns the two real mounts and excludes the boot symlink; (b) a test that `MacOSPlatform.list_volumes` skips a mount whose `volume_identity` raises (monkeypatch `_list_volume_mounts` to return two mounts and `volume_identity` to raise for one) and returns a `MountCandidate` (with `.mount` and `.identity`) for the other; (c) extend the existing skeletal-adapter parametrized test to assert `list_volumes()` raises `NotImplementedError` on Linux and Windows adapters. Do NOT require a real drive and do NOT use `@slow`.
  </action>
  <verify>
    <automated>uv run pytest tests/unit/test_platform.py -m "not slow" -q && uv run ruff check src/diskarchiver/platform tests/unit/test_platform.py tests/conftest.py</automated>
  </verify>
  <done>`MountCandidate` and abstract `Platform.list_volumes` exist in base.py; macOS enumerates `/Volumes` read-only skipping the boot volume and degrading past probe failures; Linux/Windows raise NotImplementedError; `fake_platform` exposes `list_volumes`; new unit tests pass and ruff is clean.</done>
</task>

<task type="auto" tdd="true">
  <name>Task 2: Make register interactive-by-default with an explicit-path scripting escape</name>
  <files>src/diskarchiver/cli.py, src/diskarchiver/commands/register.py, tests/integration/test_register.py</files>
  <behavior>
    - `register` with no arguments enumerates volumes via `platform.list_volumes()`, prints a numbered picker with one row per candidate showing mount, label, fs_type, capacity_bytes, free_bytes and media_kind, prompts for a selection index, then registers the chosen volume.
    - When no candidate volumes are mounted, `register` (no path) raises a clean `click.ClickException` (never a traceback).
    - The physical description is prompted for when omitted; an empty/whitespace description is still refused (FR-D1) via the existing `create_drive` guard.
    - `register <path> "<description>" --slug x` behaves exactly as today: same identity capture, same `create_drive`, same `register` + `register-path` events, same output lines.
    - Both the interactive and explicit paths flow through the SAME `create_drive` core (single fs_signature/uniqueness definition) and both emit `register-path` with the chosen mount.
  </behavior>
  <action>
In `src/diskarchiver/cli.py`, change the `register` command's positional arguments to be optional: make `path` `required=False` (drop `exists=True` enforcement so the no-path case reaches `run`; keep `type=click.Path(file_okay=False)` only if it still permits `None`, otherwise use a plain optional string argument) and make `description` a `required=False` positional argument. Update the delegator call to pass `path` and `description` (which may be `None`) through to `impl.run`. Do not add a new flag — the scripting escape is simply supplying the positional path, exactly as today (mirroring how `attach` keeps `--confirm <slug>` alongside its prompt).

In `src/diskarchiver/commands/register.py`, change `run(config_path, path, description, slug)` so `path: str | None` and `description: str | None`. After `platform = resolve_platform()`:
  - If `path is None`: call `candidates = platform.list_volumes()`. If empty, raise `click.ClickException` explaining no candidate volumes are mounted and to plug in / mount a drive (or pass an explicit path). Otherwise print a numbered list (1-based) — one row per candidate showing `mount`, `label`, `fs_type`, `capacity_bytes`, `free_bytes`, `media_kind` from `candidate.identity` — via `click.echo`, prompt with `click.prompt(..., type=click.IntRange(1, len(candidates)))`, and take the selected candidate. Set `identity = selected.identity` and `chosen_mount = selected.mount` (reuse the enumerated identity — do NOT re-probe, keeping one identity definition).
  - Else (explicit path): `identity = platform.volume_identity(path)` and `chosen_mount = path`, exactly as today.
  - If `description is None`: `description = click.prompt("Physical description for this drive")`. Do NOT prompt when a description was explicitly supplied (even whitespace) — pass it straight to `create_drive`, so the existing "refuse empty" rule and its test keep holding.
  - Call `create_drive(conn, identity, description, slug)` unchanged, then `events.emit(conn, "register-path", chosen, {"path": os.fspath(chosen_mount)})`, commit, and return the same output lines (using `chosen_mount`/`identity.free_bytes` as before).
Keep all OS-specific handling behind `platform.list_volumes()` — no `/Volumes` string appears in this file (DD-11).

In `tests/integration/test_register.py`, add: (a) an interactive test that invokes `register` with NO path (only `--slug`) and a description arg omitted, driving the picker and description prompt via `cli_runner.invoke(main, [...], input="2\nblack WD 64GB, sticker: photos\n")` (selecting candidate 2 from the two-candidate `fake_platform`), asserting exit 0, that the selected mount is recorded on the `register-path` event / drives row, and that the picker output shows label + free space columns; (b) a test that when `platform.list_volumes` returns `[]` the no-path invocation exits non-zero with a clean "no candidate volumes" message and persists nothing; (c) keep/confirm the existing explicit-path tests (`test_register_persists_identity_free_space_and_signature`, `test_register_refuses_empty_physical_description`) pass unchanged. Use `cli_runner` + `fake_platform` + `monkeypatch` (no real drive, no `@slow`).
  </action>
  <verify>
    <automated>uv run pytest tests/integration/test_register.py tests/unit/test_cli_verbs.py -m "not slow" -q && uv run ruff check src/diskarchiver/cli.py src/diskarchiver/commands/register.py tests/integration/test_register.py</automated>
  </verify>
  <done>`register` with no path shows an interactive numbered picker (label/fs_type/capacity/free/media_kind), registers the chosen volume via the shared `create_drive`, prompts for a missing description while still refusing empty ones, exits cleanly when no volumes are mounted, and the explicit `register <path> "<desc>"` form is unchanged; all listed tests pass and ruff is clean.</done>
</task>

</tasks>

<threat_model>
## Trust Boundaries

| Boundary | Description |
|----------|-------------|
| source volume → tool | Mounted volumes are enumerated and probed; the volume is untrusted and MUST NOT be modified (NFR-1/G5) |
| user → CLI | The picker index and prompted description are user input crossing into the command |

## STRIDE Threat Register

| Threat ID | Category | Component | Disposition | Mitigation Plan |
|-----------|----------|-----------|-------------|-----------------|
| T-mcr-01 | Tampering | MacOSPlatform.list_volumes | mitigate | Enumeration uses only read-only operations (`os.scandir`, `os.path.realpath`, read-only `diskutil info -plist` via existing `volume_identity`); no write/mount/unmount/remount call is added. Covered by the repo-wide `test_no_source_write` static audit. |
| T-mcr-02 | Elevation of Privilege | subprocess argv from mount paths | accept | `diskutil` is invoked with list-form argv (no shell) and the mount path originates from `os.scandir("/Volumes")`, not free-form user text; existing `volume_identity` already passes mounts to `diskutil` this way. |
| T-mcr-03 | Denial of Service | picker on a probe-failing volume | mitigate | `list_volumes` skips (continues past) any volume whose identity probe raises, degrading rather than aborting the whole enumeration. |
</threat_model>

<verification>
- `uv run pytest -m "not slow" -q` passes for the touched test files (unit platform + integration register + cli verbs).
- `uv run ruff check src tests` is clean for touched files.
- The repo-wide no-source-write audit (`tests/unit/test_no_source_write.py`) still passes — enumeration adds no source write.
- Manual sanity (optional, macOS only, not automated): `uv run diskarchiver register` with a USB stick mounted lists it and registers on selection.
</verification>

<success_criteria>
- `register` with no positional path enumerates mounted volumes behind the Platform interface and presents a numbered picker with label/fs_type/capacity/free/media_kind columns.
- Selecting a candidate registers it via the same `create_drive` core and emits `register` + `register-path` (with the chosen mount).
- The explicit `register <path> "<description>" [--slug]` form is byte-for-byte behavior-preserving (backward-compatible scripting escape).
- Missing description is prompted; empty description still refused (FR-D1).
- Enumeration is read-only (NFR-1) and OS-specific logic stays behind `Platform` (DD-11); Linux/Windows stubs raise `NotImplementedError`.
</success_criteria>

<output>
Create `.planning/quick/260710-mcr-register-should-ask-the-user-which-drive/260710-mcr-SUMMARY.md` when done.
</output>
