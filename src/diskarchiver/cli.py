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
@click.argument("path", type=click.Path(exists=True, file_okay=False))
@click.argument("description")
@click.option("--slug", default=None, help="Permanent human slug (auto-suggested if omitted).")
@click.pass_context
def register(ctx: click.Context, path: str, description: str, slug: str | None) -> None:
    """Register a volume: capture identity + a mandatory physical description (FR-D1/D2)."""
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
@click.pass_context
def scan(ctx: click.Context, slug: str) -> None:
    """Scan a bound volume read-only: BLAKE3 every file into the catalog (FR-S*)."""
    from .commands import scan as impl

    _echo(impl.run(ctx.obj[CONFIG_OBJ_KEY], slug))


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


if __name__ == "__main__":
    main()
