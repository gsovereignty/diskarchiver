"""diskarchiver CLI entrypoint.

A ``click`` command group exposing the flat M0 verbs (D-01) ``register`` /
``attach`` / ``scan`` / ``status`` plus a top-level ``--config <path>`` option
(D-16) whose resolved path is stashed on the click context so every command
loads its configuration from that override (or the baked-in defaults when
absent, D-15).

The four verbs delegate to the ``diskarchiver.commands`` implementations, each of
which loads its catalog/config from the resolved ``--config`` override (D-16/B3).
"""

from __future__ import annotations

import click

from . import __version__

# Key under which the resolved --config path is stored on the click context.
CONFIG_OBJ_KEY = "config_path"


@click.group()
@click.version_option(__version__, prog_name="diskarchiver")
@click.option(
    "--config",
    "config_path",
    type=click.Path(dir_okay=False, path_type=str),
    default=None,
    help="Path to diskarchiver.toml (default: ./diskarchiver.toml; baked-in "
    "defaults are used when no file is present). [D-16]",
)
@click.pass_context
def main(ctx: click.Context, config_path: str | None) -> None:
    """diskarchiver — register, attach, scan (read-only) and report on drives.

    Completeness with proof (G1): the tool proposes, the human disposes, and
    nothing on a source drive is ever modified.
    """
    ctx.ensure_object(dict)
    # Stash the resolved override so each command loads config from it (D-16/B3).
    ctx.obj[CONFIG_OBJ_KEY] = config_path


def _echo(lines: list[str]) -> None:
    for line in lines:
        click.echo(line)


@main.command()
@click.argument("path", required=False)
@click.argument("description", required=False)
@click.option("--slug", default=None, help="Permanent human slug (auto-suggested if omitted).")
@click.pass_context
def register(
    ctx: click.Context, path: str | None, description: str | None, slug: str | None
) -> None:
    """Register a volume (FR-D1/D2).

    With no PATH, enumerates the mounted candidate volumes and presents an
    interactive numbered picker. Supplying ``register <path> "<description>"``
    (the scripting escape) registers that exact mount non-interactively. A missing
    physical description is prompted for; an empty description is refused (FR-D1).
    """
    from .commands import register as impl

    _echo(impl.run(ctx.obj[CONFIG_OBJ_KEY], path, description, slug))


@main.command()
@click.argument("path", type=click.Path(exists=True, file_okay=False))
@click.option("--confirm", "confirm_slug", default=None, help="Bypass the prompt and bind <slug>.")
@click.option(
    "--accept-risk",
    "accept_risk",
    is_flag=True,
    default=False,
    help="Session-scoped health waiver: suppress the read-error/SMART halt for "
    "this attach only (a fresh attach re-arms monitoring). [FR-D5/D-10]",
)
@click.pass_context
def attach(
    ctx: click.Context, path: str, confirm_slug: str | None, accept_risk: bool
) -> None:
    """Attach a volume: confirm identity and persist the mount-point binding (FR-D3/D3a)."""
    from .commands import attach as impl

    _echo(impl.run(ctx.obj[CONFIG_OBJ_KEY], path, confirm_slug, accept_risk))


@main.command()
@click.argument("slug")
@click.option(
    "--exclude",
    "exclude",
    multiple=True,
    help="Exclude PATTERN from byte-reading/hashing (repeatable); still enumerated "
    "+ recorded as an explicit exclusion (G1). Subtree/prefix (e.g. '.bitcoin') or "
    "filename glob (e.g. '*.dmg'). Extends [scan].exclude in config.",
)
@click.pass_context
def scan(ctx: click.Context, slug: str, exclude: tuple[str, ...]) -> None:
    """Scan a bound volume read-only: BLAKE3 every file into the catalog (FR-S*)."""
    from .commands import scan as impl

    _echo(impl.run(ctx.obj[CONFIG_OBJ_KEY], slug, exclude=exclude))


@main.command()
@click.argument("slug", required=False)
@click.option(
    "--json",
    "json_output",
    is_flag=True,
    default=False,
    help="Emit machine-readable JSON instead of the plain table (D-05).",
)
@click.pass_context
def status(ctx: click.Context, slug: str | None, json_output: bool) -> None:
    """Report the fleet dashboard, or one drive's counts/health (FR-R1)."""
    from .commands import status as impl

    _echo(impl.run(ctx.obj[CONFIG_OBJ_KEY], slug, json_output))


@main.command()
@click.argument("slug")
@click.pass_context
def capture(ctx: click.Context, slug: str) -> None:
    """Fused scan+stage a bound drive into the CAS in one read (FR-I1/I8, D2-10)."""
    from .commands import capture as impl

    _echo(impl.run(ctx.obj[CONFIG_OBJ_KEY], slug))


@main.command()
@click.argument("slug", required=False)
@click.option(
    "--pending",
    is_flag=True,
    default=False,
    help="Drain deferred copies queued when the destination was absent (FR-I5).",
)
@click.pass_context
def ingest(ctx: click.Context, slug: str | None, pending: bool) -> None:
    """Stage the keep set into the CAS and run Gate-1 approval (FR-I2/I5, D2-14)."""
    from .commands import ingest as impl

    _echo(impl.run(ctx.obj[CONFIG_OBJ_KEY], slug, pending))


@main.command(name="preflight-dest")
@click.option(
    "--json",
    "json_output",
    is_flag=True,
    default=False,
    help="Emit machine-readable JSON instead of the plain table (D-05).",
)
@click.pass_context
def preflight_dest(ctx: click.Context, json_output: bool) -> None:
    """Probe the runtime destination; hard-block the FATAL capability set (FR-I7, D2-20)."""
    from . import config as config_mod
    from .commands import preflight_dest as impl

    config_path = ctx.obj[CONFIG_OBJ_KEY]
    # Resolve the runtime destination from config (DD-9); preflight REQUIRES one —
    # its whole job is to gate that destination, so an unconfigured dest is a clean
    # user error, never a crash (FR-I8).
    dest = config_mod.load(config_path).destination
    if dest is None:
        raise click.ClickException(
            "no destination configured — set 'destination' in diskarchiver.toml "
            "before running preflight-dest (FR-I8)."
        )
    _echo(impl.run(config_path, dest, json_output))


@main.command()
@click.option(
    "--json",
    "json_output",
    is_flag=True,
    default=False,
    help="Emit machine-readable JSON instead of the plain table (D-05).",
)
@click.pass_context
def dupes(ctx: click.Context, json_output: bool) -> None:
    """Report cross-drive duplicate factor and largest duplicate groups (FR-Q2)."""
    from .commands import dupes as impl

    _echo(impl.run(ctx.obj[CONFIG_OBJ_KEY], json_output))


@main.command()
@click.option(
    "--tokens-per-sec",
    "tokens_per_sec",
    type=float,
    default=None,
    help="Use this MEASURED provider throughput instead of probing (pilot planning "
    "before a runtime is installed). [FR-C8]",
)
@click.option(
    "--json",
    "json_output",
    is_flag=True,
    default=False,
    help="Emit machine-readable JSON instead of the plain table (D-05).",
)
@click.pass_context
def estimate(ctx: click.Context, tokens_per_sec: float | None, json_output: bool) -> None:
    """Project the Tier-2 run's wall-clock vs the NFR-7 ceiling; hard-cap it (FR-C8)."""
    from .commands import estimate as impl

    _echo(
        impl.run(
            ctx.obj[CONFIG_OBJ_KEY],
            tokens_per_sec=tokens_per_sec,
            json_output=json_output,
        )
    )


@main.command()
@click.argument("kind")
@click.option(
    "--json",
    "json_output",
    is_flag=True,
    default=False,
    help="Emit machine-readable JSON instead of the plain table (D-05).",
)
@click.pass_context
def report(ctx: click.Context, kind: str, json_output: bool) -> None:
    """Report object location sets (FR-Q1) or same-content/same-name drift (FR-Q3).

    KIND is one of: objects | locations | same-content | same-name. An unknown
    kind exits cleanly (never a traceback, T-02-14-04).
    """
    from .commands import report as impl

    _echo(impl.run(ctx.obj[CONFIG_OBJ_KEY], kind, json_output))


@main.command()
@click.option(
    "--subset",
    "subset",
    type=click.Choice(["classifications", "objects"]),
    default="classifications",
    help="Which catalog slice to export (default: classifications joined to objects).",
)
@click.option(
    "--format",
    "fmt",
    type=click.Choice(["json", "csv", "parquet"]),
    default="json",
    help="Output codec. json/csv are zero-dependency; parquet needs the optional "
    "'pyarrow' package (a clean error if absent). [FR-Q5]",
)
@click.option(
    "--out",
    "out",
    type=click.Path(dir_okay=False, path_type=str),
    default=None,
    help="Write to this file instead of stdout (required for parquet).",
)
@click.option("--stage", "stage", default=None, help="Filter: selection | placement.")
@click.option("--tier", "tier", default=None, help="Filter: rule | llm | manual.")
@click.option(
    "--status",
    "status",
    default=None,
    help="Filter: proposed | approved | modified | rejected | superseded.",
)
@click.pass_context
def export(
    ctx: click.Context,
    subset: str,
    fmt: str,
    out: str | None,
    stage: str | None,
    tier: str | None,
    status: str | None,
) -> None:
    """Export a catalog subset to JSON/CSV/parquet — the pilot-inspection surface (FR-Q5)."""
    from .commands import export as impl

    _echo(
        impl.run(
            ctx.obj[CONFIG_OBJ_KEY],
            subset=subset,
            fmt=fmt,
            out=out,
            stage=stage,
            tier=tier,
            status=status,
        )
    )


@main.command()
@click.argument("slug", required=False)
@click.option(
    "--select",
    "select",
    is_flag=True,
    default=False,
    help="Compose keep-dominance keep/skip verdicts from already-hashed files "
    "(backfills the objects layer; NO source re-read). Use when a drive was scanned "
    "with 'scan' or its 'capture' health-halted before the selection step.",
)
@click.option(
    "--tier1",
    "tier1",
    is_flag=True,
    default=False,
    help="Run the deterministic Tier-1 placement engine over the drive's objects (FR-C2).",
)
@click.option(
    "--tier2",
    "tier2",
    is_flag=True,
    default=False,
    help="Run the local-only Tier-2 LLM pass: ambiguous-tree selection + "
    "placement of the remainder with a CAS excerpt (FR-C3/C4/C5, resumable).",
)
@click.option(
    "--vision",
    "vision",
    is_flag=True,
    default=False,
    help="Run the OPTIONAL vision slice: FR-S10 thumbnails (CAS->sidecar) + FR-C6 "
    "coarse routing of EXIF-less images via a local-only vision model. Inert "
    "unless [vision].enabled is on; fully separable/de-scopable (D3-08).",
)
@click.option(
    "--coverage",
    "coverage",
    is_flag=True,
    default=False,
    help="Report Tier-1 coverage (>=80% bar) + the D3-12 taxonomy-fit report (read-only).",
)
@click.option(
    "--feedback",
    "feedback",
    is_flag=True,
    default=False,
    help="With --tier2: inject mined FR-C7 few-shot exemplars (from prior human "
    "corrections) as additive prompt context so later batches improve. Exemplars "
    "only — candidate Tier-1 rules stay human-approved, never auto-applied (§8.6.1).",
)
@click.option(
    "--limit",
    "limit",
    type=int,
    default=None,
    help="With --tier2: bound the placement remainder to a representative sample of "
    "N objects stratified across kinds (images/docs/audio/video/archives), instead of "
    "the full remainder. For bounded dry-runs; the full pass otherwise (~36 h on 65k).",
)
@click.option(
    "--json",
    "json_output",
    is_flag=True,
    default=False,
    help="Emit machine-readable JSON instead of the plain table (D-05).",
)
@click.pass_context
def classify(
    ctx: click.Context,
    slug: str | None,
    select: bool,
    tier1: bool,
    tier2: bool,
    vision: bool,
    coverage: bool,
    feedback: bool,
    limit: int | None,
    json_output: bool,
) -> None:
    """Run selection/Tier-1/Tier-2/vision placement or report coverage."""
    from .commands import classify as impl

    _echo(
        impl.run(
            ctx.obj[CONFIG_OBJ_KEY],
            slug=slug,
            select=select,
            tier1=tier1,
            tier2=tier2,
            vision=vision,
            coverage=coverage,
            feedback=feedback,
            limit=limit,
            json_output=json_output,
        )
    )


@main.command()
@click.option(
    "--corpus-size",
    "corpus_size",
    type=int,
    default=None,
    help="Full-corpus object count for the NFR-7 projection (default: the "
    "catalog's Tier-2 population).",
)
@click.option(
    "--feedback",
    "feedback",
    is_flag=True,
    default=False,
    help="Mine manual corrections into few-shot exemplars + candidate Tier-1 rule "
    "proposals (FR-C7); proposals are human-approved, never auto-applied.",
)
@click.option(
    "--json",
    "json_output",
    is_flag=True,
    default=False,
    help="Emit machine-readable JSON instead of the plain table (D-05).",
)
@click.pass_context
def pilot(
    ctx: click.Context,
    corpus_size: int | None,
    feedback: bool,
    json_output: bool,
) -> None:
    """Run the label-free M2 gate (coverage, taxonomy-fit, zero-unreviewed-skip,
    selection rule-agreement, NFR-7) or mine FR-C7 feedback."""
    from .commands import pilot as impl

    _echo(
        impl.run(
            ctx.obj[CONFIG_OBJ_KEY],
            json_output=json_output,
            corpus_size=corpus_size,
            feedback=feedback,
        )
    )


@main.command()
@click.argument("selector")
@click.pass_context
def approve(ctx: click.Context, selector: str) -> None:
    """Approve a directory node's skip decision, cascading to its subtree (§8.6.1, D2-18)."""
    from .commands import approve as impl

    _echo(impl.run(ctx.obj[CONFIG_OBJ_KEY], selector))


@main.command()
@click.argument("selector")
@click.pass_context
def reject(ctx: click.Context, selector: str) -> None:
    """Reject a skip decision (retain the directory), cascading to its subtree (§8.6.1, D2-18)."""
    from .commands import reject as impl

    _echo(impl.run(ctx.obj[CONFIG_OBJ_KEY], selector))


@main.command()
@click.argument("slug", required=False)
@click.pass_context
def snapshot(ctx: click.Context, slug: str | None) -> None:
    """Take a safe snapshot of the live-WAL catalog (FR-I6, D2-21)."""
    from .commands import snapshot as impl

    _echo(impl.run(ctx.obj[CONFIG_OBJ_KEY], slug))


if __name__ == "__main__":
    main()
