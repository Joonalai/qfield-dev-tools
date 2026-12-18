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

"""A local QFieldCloud ready for manual testing, and the checks before building one."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from qfield_driver.cloud.client import CloudError, QFieldCloudClient
from qfield_driver.cloud.stack import PORTS, container_socket

if TYPE_CHECKING:
    from qfield_driver.cloud.stack import QFieldCloudStack

LOCAL_IMAGES_TRIED = 5
# Exit status of `test` for a false condition.
TEST_FALSE = 1
# Disposable, the stack is local and removed with `qfdc down`.
DEFAULT_PASSWORD = "qfdc-test-123"  # noqa: S105


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str = ""


def _ok(name: str, detail: str) -> Check:
    return Check(name, ok=True, detail=detail)


def _fail(name: str, detail: str) -> Check:
    return Check(name, ok=False, detail=detail)


def parse_user(spec: str) -> tuple[str, str]:
    """Split `name` or `name:password`."""
    name, _, password = spec.partition(":")
    return name, password or DEFAULT_PASSWORD


def start_session(
    stack: QFieldCloudStack,
    users: list[str],
    project_dir: Path | None = None,
    project_name: str | None = None,
) -> dict[str, Any]:
    """Create users and a packaged project in a running stack, and describe it.

    The first user owns the project, the others collaborate as editors. The
    stack's admin owns it when there are no users.
    """
    accounts = [parse_user(spec) for spec in users]
    for name, password in accounts:
        stack.ensure_user(name, password)
    state: dict[str, Any] = {
        "url": stack.url,
        "port": stack.https_port,
        "ca_certificate": str(stack.ca_certificate),
        "admin": {"username": stack.admin[0], "password": stack.admin[1]},
        "users": [{"username": n, "password": p} for n, p in accounts],
        "note": "Disposable test credentials of a local stack.",
        "ok": True,
    }
    if project_dir is None:
        return state
    owner = accounts[0] if accounts else stack.admin
    client = QFieldCloudClient(stack.url, *owner, verify=stack.ca_certificate)
    name = project_name or project_dir.resolve().name
    project_id = client.create_project(name)
    for collaborator, _ in accounts[1:]:
        client.add_collaborator(project_id, collaborator)
    client.upload(project_id, project_dir)
    error = ""
    try:
        client.package(project_id)
    except (CloudError, TimeoutError) as failure:
        # The project stays, its id and job feedback are what debugging needs.
        error = str(failure)
    state["ok"] = not error
    state["project"] = {
        "id": project_id,
        "name": name,
        "job": _job_status(client, project_id),
        "error": error,
    }
    return state


def _job_status(client: QFieldCloudClient, project_id: str) -> list[dict[str, Any]]:
    return [
        {key: job.get(key) for key in ("type", "status", "feedback")}
        for job in client.jobs(project_id)
    ]


def format_state(state: dict[str, Any]) -> str:
    lines = [f"URL      {state['url']}", f"Port     {state['port']}"]
    project = state.get("project")
    if isinstance(project, dict):
        lines.append(f"Project  {project['id']} ({project['name']})")
        lines += [f"Job      {job['type']}: {job['status']}" for job in project["job"]]
        lines += [
            f"Feedback {job['feedback']}"
            for job in project["job"]
            if job["status"] != "finished" and job["feedback"]
        ]
        if project["error"]:
            lines.append(f"FAILED   {project['error']}")
    for user in state["users"]:
        lines.append(f"User     {user['username']} / {user['password']}")
    lines.append(
        f"Admin    {state['admin']['username']} / {state['admin']['password']}"
    )
    lines.append(str(state["note"]))
    return "\n".join(lines)


def write_state(state: dict[str, Any], path: Path) -> None:
    path.write_text(json.dumps(state, indent=2) + "\n")


def _port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        return probe.connect_ex(("127.0.0.1", port)) != 0


def doctor(stack: QFieldCloudStack, *, busybox: bool = False) -> list[Check]:
    """Check what a build needs, each failure names its fix.

    :param busybox: Test the cache mount in a busybox container, pulling the
        image when it is missing, instead of using an image that is already local
    """
    cache = (_check_cache_mount if busybox else _check_cache)(stack.cache_dir)
    checks = [check_socket(), _check_compose(), cache]
    if stack.runs_here():
        checks.append(_ok("ports", "the stack runs here, its ports are its own"))
    else:
        busy = [
            f"{key} {getattr(stack, key)}"
            for key in PORTS
            if not _port_free(getattr(stack, key))
        ]
        checks.append(
            Check(
                "ports",
                not busy,
                "free"
                if not busy
                else f"in use: {', '.join(busy)}."
                " Stop what uses them or pick another --port-offset.",
            )
        )
    return checks


def check_socket() -> Check:
    """Check that the engine answers on the socket the worker would mount."""
    host = os.environ.get("DOCKER_HOST", "")
    if host and not host.startswith("unix://"):
        return _ok("container socket", f"{host}, not checked")
    path = container_socket()
    try:
        with socket.socket(socket.AF_UNIX) as probe:
            probe.settimeout(5)
            probe.connect(path)
    except OSError as error:
        return _fail(
            "container socket",
            f"{path} does not answer ({error}). Start the engine, or set"
            " DOCKER_HOST=unix://<socket>.",
        )
    return _ok("container socket", path)


def _check_compose() -> Check:
    try:
        completed = subprocess.run(
            ["docker", "compose", "version"],  # noqa: S607 the docker CLI
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError:
        return _fail("images", "docker is not installed, so images cannot be built.")
    if completed.returncode:
        return _fail(
            "images", "`docker compose` is missing, install the compose plugin."
        )
    return _ok("images", "docker compose is available, missing images are built")


def _local_images() -> list[str]:
    completed = subprocess.run(
        ["docker", "image", "ls", "--format", "{{.Repository}}:{{.Tag}}"],  # noqa: S607 the docker CLI
        check=False,
        capture_output=True,
        text=True,
    )
    images = [image for image in completed.stdout.split() if "<none>" not in image]
    return images[:LOCAL_IMAGES_TRIED]


def _probe(cache_dir: Path, image: str, *, pull: bool) -> int:
    """Return the exit status of `test -f` on a marker in the cache, in a container."""
    with tempfile.NamedTemporaryFile(dir=cache_dir, prefix=".doctor-") as marker:
        completed = subprocess.run(  # noqa: S603 fixed arguments
            [
                *("docker", "run", "--rm", f"--pull={'missing' if pull else 'never'}"),
                *("--entrypoint=test", "-v", f"{cache_dir}:/cache:ro", image),
                *("-f", f"/cache/{Path(marker.name).name}"),
            ],
            check=False,
            capture_output=True,
            text=True,
        )
    return completed.returncode


def _cache_verdict(cache_dir: Path, status: int, how: str) -> Check:
    if status:
        return _fail(
            "cache directory",
            f"the engine does not see {cache_dir}, put the cache on a path the"
            " engine mounts, or set the cache dir.",
        )
    return _ok("cache directory", f"{cache_dir}, {how}")


def _check_cache(cache_dir: Path) -> Check:
    """Check that the engine sees the cache it mounts into builds and the worker.

    Runs `test` in an image that is already local, nothing is pulled. Exit 1 of
    `test` means the file is missing, any other failure means the image cannot
    run it and the next one is tried.
    """
    cache_dir.mkdir(parents=True, exist_ok=True)
    for image in _local_images():
        status = _probe(cache_dir, image, pull=False)
        if status in {0, TEST_FALSE}:
            return _cache_verdict(cache_dir, status, f"mounted in {image}")
    return _ok(
        "cache directory",
        "not checked, no local image can run `test`. Try --busybox.",
    )


def _check_cache_mount(cache_dir: Path) -> Check:
    """Check the cache mount in busybox, pulled when it is missing."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    status = _probe(cache_dir, "busybox", pull=True)
    return _cache_verdict(cache_dir, status, "mounted in busybox")
