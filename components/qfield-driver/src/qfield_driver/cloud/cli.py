# Copyright (C) 2026 qfield-dev-tools Contributors.
#
#
# This file is part of qfield-dev-tools.
#
# qfield-dev-tools is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 2 of the License, or
# (at your option) any later version.
#
# qfield-dev-tools is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with qfield-dev-tools.  If not, see <https://www.gnu.org/licenses/>.


"""The `qfield-driver-cloud` command, managing local QFieldCloud stacks."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Annotated

import typer

from qfield_driver.cloud.client import CloudError
from qfield_driver.cloud.manual import (
    check_socket,
    format_state,
    start_session,
    write_state,
)
from qfield_driver.cloud.manual import (
    doctor as run_doctor,
)
from qfield_driver.cloud.stack import (
    HOSTED,
    SOURCE_ENV,
    QFieldCloudStack,
    StackError,
    down_stale,
    hosted_ref,
    resolve_ref,
)
from qfield_fetch import CACHE_ENV, default_cache_dir

app = typer.Typer(help="Manage local QFieldCloud stacks.", no_args_is_help=True)

Ref = Annotated[
    str,
    typer.Option(help="hosted (what app.qfield.cloud runs), latest or a tag."),
]
CacheDir = Annotated[
    Path | None,
    typer.Option(
        envvar=CACHE_ENV,
        help="qfield-fetch cache, ~/.cache/qfield-fetch by default.",
        show_default=False,
    ),
]

SourceDir = Annotated[
    Path | None,
    typer.Option(
        envvar=SOURCE_ENV,
        help="QFieldCloud checkout of your own, used instead of --ref.",
        show_default=False,
    ),
]

PortOffset = Annotated[
    int,
    typer.Option(
        min=0,
        envvar="QFIELDCLOUD_PORT_OFFSET",
        help="Move every port and the compose project by this offset.",
    ),
]


@app.callback()
def main() -> None:
    logging.basicConfig(level=logging.INFO)


def _cache_dir(cache_dir: Path | None) -> Path:
    return cache_dir.expanduser().resolve() if cache_dir else default_cache_dir()


def _stack(
    ref: str, cache_dir: Path | None, source_dir: Path | None, offset: int = 0
) -> QFieldCloudStack:
    if source_dir:
        return QFieldCloudStack.local(source_dir, _cache_dir(cache_dir), offset)
    return QFieldCloudStack.with_offset(resolve_ref(ref), _cache_dir(cache_dir), offset)


@app.command("ref")
def show_ref(
    ref: Ref = HOSTED,
    check: Annotated[
        str | None,
        typer.Option(help="Exit 1 unless this tag is what app.qfield.cloud runs."),
    ] = None,
) -> None:
    """Print the tag a ref resolves to, or compare a pinned tag with hosted."""
    if check is None:
        typer.echo(resolve_ref(ref))
        return
    hosted = hosted_ref()
    typer.echo(f"pinned {check}, hosted {hosted}")
    if check != hosted:
        raise typer.Exit(1)


@app.command()
def up(  # noqa: PLR0913, PLR0917 one parameter per CLI option
    ref: Ref = HOSTED,
    cache_dir: CacheDir = None,
    source_dir: SourceDir = None,
    port_offset: PortOffset = 0,
    user: Annotated[
        list[str] | None,
        typer.Option(help="User to create, `name` or `name:password`. Repeatable."),
    ] = None,
    project: Annotated[
        Path | None,
        typer.Option(
            exists=True,
            file_okay=False,
            help="Project directory to upload and package. Owned by the first --user.",
        ),
    ] = None,
    project_name: Annotated[
        str | None,
        typer.Option(help="Name of the cloud project, the directory name by default."),
    ] = None,
    state: Annotated[
        Path | None,
        typer.Option(help="Write the URL, ids and credentials here as JSON."),
    ] = None,
) -> None:
    """Build and start a stack, and print its URL.

    With --user or --project, also prints the credentials and project id.
    """
    stack = _stack(ref, cache_dir, source_dir, port_offset)
    socket_check = check_socket()
    if not socket_check.ok:
        typer.echo(f"{socket_check.name}: {socket_check.detail}", err=True)
        raise typer.Exit(1)
    try:
        stack.up()
        if not (user or project or state):
            typer.echo(stack.url)
            return
        session = start_session(stack, user or [], project, project_name)
    except (StackError, CloudError) as error:
        typer.echo(f"{error}\nRun `qfdc doctor` for the full checklist.", err=True)
        raise typer.Exit(1) from error
    typer.echo(format_state(session))
    if state:
        write_state(session, state)
    if not session["ok"]:
        raise typer.Exit(1)


@app.command()
def doctor(
    ref: Ref = HOSTED,
    cache_dir: CacheDir = None,
    source_dir: SourceDir = None,
    port_offset: PortOffset = 0,
    busybox: Annotated[  # noqa: FBT002 Typer flag
        bool,
        typer.Option(help="Test the cache mount in busybox, pulled if missing."),
    ] = False,
) -> None:
    """Check the engine socket, cache directory, ports and images before `up`."""
    checks = run_doctor(
        _stack(ref, cache_dir, source_dir, port_offset), busybox=busybox
    )
    for check in checks:
        typer.echo(f"{'ok  ' if check.ok else 'FAIL'} {check.name}: {check.detail}")
    if not all(check.ok for check in checks):
        raise typer.Exit(1)


@app.command()
def down(
    ref: Ref = HOSTED,
    cache_dir: CacheDir = None,
    source_dir: SourceDir = None,
    port_offset: PortOffset = 0,
) -> None:
    """Remove a stack and its data volumes, keep its images."""
    _stack(ref, cache_dir, source_dir, port_offset).down()


@app.command()
def prune(ref: Ref = HOSTED, cache_dir: CacheDir = None) -> None:
    """Remove the stacks and checkouts of all other releases."""
    for removed in down_stale(_cache_dir(cache_dir), keep=resolve_ref(ref)):
        typer.echo(f"removed {removed}")
