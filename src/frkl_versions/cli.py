"""Local version maintenance."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

import click
import yaml
from rich.console import Console
from rich.table import Table

from .files import Files, mapping
from .plan import ERRORS, HOLDS, config, plan


def run(options) -> dict:
    path = options["config"]
    files = Files(path.parent)
    deps, scopes = config(files, path.name)
    cmd = options["command"]
    hold_doc = mapping(files.read(HOLDS, True))
    holds = hold_doc.get("holds", {})
    if set(hold_doc) - {"holds"} or not isinstance(holds, dict):
        raise ValueError("invalid holds file")
    with TemporaryDirectory() as work:
        tmp = Path(work)
        if cmd in ("hold", "unhold"):
            if not options["names"]:
                raise ValueError("specify at least one dependency")
            for n in options["names"]:
                if cmd == "hold":
                    if n not in deps:
                        raise ValueError(f"unknown dependency {n}")
                    holds[n] = {"reason": options["reason"]}
                else:
                    holds.pop(n, None)
            files.stage(
                HOLDS,
                yaml.safe_dump({"holds": holds}, sort_keys=True) if holds else None,
            )
            if not options["dry_run"]:
                files.apply(tmp)
            return {
                "holds": holds,
                "applied": bool(files.pending and not options["dry_run"]),
            }
        return plan(files, deps, scopes, holds, options, tmp)


@click.command()
@click.argument(
    "command", type=click.Choice(["check", "plan", "update", "hold", "unhold"])
)
@click.argument("names", nargs=-1)
@click.option(
    "--config",
    type=click.Path(path_type=Path),
    default="versions.yml",
    show_default=True,
)
@click.option("--json", "as_json", is_flag=True, help="Emit machine-readable output.")
@click.option("--reason", default="", help="Record a reason for a hold.")
@click.option("--dry-run", is_flag=True, help="Preview without writing.")
@click.option(
    "--allow-partial",
    is_flag=True,
    help="Apply resolved independent groups despite failures.",
)
@click.option("--exclude", multiple=True, help="Leave a dependency or group unchanged.")
@click.option(
    "--override", is_flag=True, help="Explicitly override one inherited version."
)
def main(as_json, **options):
    """Check, plan or update versions in the local repository."""
    result: dict
    try:
        result = run(options)
    except ERRORS as exc:
        result = {"failed": True, "error": str(exc)}
    if as_json:
        click.echo(json.dumps(result, sort_keys=True))
    elif "dependencies" in result:
        console = Console(markup=False, highlight=False)
        compact = console.width < 112
        table = Table(box=None, pad_edge=False)
        headings = [
            "Dependency",
            "Owner",
            "Configured",
            "Available",
            "Selected",
            "Action",
        ]
        if compact:
            headings = [
                "Dependency / owner",
                "Configured",
                "Available",
                "Selected",
                "Action",
            ]
        for heading in headings:
            table.add_column(heading, overflow="fold")
        for name, row in result["dependencies"].items():
            info = row.get("error", row["action"])
            if row.get("major"):
                info += " (major)"
            if row.get("holds"):
                info += " " + str(row["holds"])
            if row.get("url"):
                info += "\n" + row["url"]
            owner = row.get("owner", "-")
            labels = [name + "\n  " + owner] if compact else [name, owner]
            versions = [
                str(row.get(k, "-")) for k in ("current", "available", "selected")
            ]
            table.add_row(*labels, *versions, info)
        if result["dependencies"]:
            console.print(table)
        else:
            click.echo("No dependencies in this scope.")
        if result["files"]:
            click.echo(
                ("Changed " if result["applied"] else "Proposed ")
                + ", ".join(result["files"])
            )
    elif "error" in result:
        click.echo(result["error"], err=True)
    else:
        click.echo(yaml.safe_dump(result))
    if result.get("failed"):
        raise click.exceptions.Exit(1)
