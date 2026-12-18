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

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest

from qfield_driver.cloud import manual


class FakeStack:
    url = "https://localhost:8543"
    https_port = 8543
    admin = ("admin", "admin123")
    ca_certificate = Path("/ca.pem")

    def __init__(self) -> None:
        self.users: list[tuple[str, str]] = []

    def ensure_user(self, name: str, password: str) -> None:
        self.users.append((name, password))


class FakeClient:
    calls: ClassVar[list[tuple[Any, ...]]] = []

    def __init__(self, *args: Any, **_kwargs: Any) -> None:  # noqa: ANN401
        self.calls.append(("login", args[1]))

    def create_project(self, name: str) -> str:
        self.calls.append(("create", name))
        return "pid"

    def add_collaborator(self, _project_id: str, username: str) -> None:
        self.calls.append(("collaborator", username))

    def upload(self, _project_id: str, directory: Path) -> int:
        self.calls.append(("upload", directory))
        return 1

    def package(self, project_id: str) -> None:
        self.calls.append(("package", project_id))

    def jobs(self, _project_id: str) -> list[dict[str, str]]:
        return [{"type": "package", "status": "finished", "feedback": ""}]


def test_parse_user_defaults_the_password() -> None:
    assert manual.parse_user("a:b") == ("a", "b")
    assert manual.parse_user("a") == ("a", manual.DEFAULT_PASSWORD)


def test_session_creates_users_and_a_packaged_project(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(manual, "QFieldCloudClient", FakeClient)
    stack = FakeStack()

    state = manual.start_session(stack, ["one", "two:pw"], tmp_path)  # type: ignore[arg-type]

    assert stack.users == [("one", manual.DEFAULT_PASSWORD), ("two", "pw")]
    assert state["project"] == {
        "id": "pid",
        "name": tmp_path.name,
        "job": [{"type": "package", "status": "finished", "feedback": ""}],
        "error": "",
    }
    assert state["ok"] is True
    assert [call[0] for call in FakeClient.calls[-5:]] == [
        "login",
        "create",
        "collaborator",
        "upload",
        "package",
    ]
    text = manual.format_state(state)
    assert "two / pw" in text
    assert "Disposable" in text


def test_state_file_is_json(tmp_path: Path) -> None:
    manual.write_state({"url": "u"}, tmp_path / "s.json")

    assert json.loads((tmp_path / "s.json").read_text()) == {"url": "u"}


def test_doctor_names_ports_in_use(monkeypatch: pytest.MonkeyPatch) -> None:
    stack = SimpleNamespace(
        cache_dir=Path("/c"),
        runs_here=lambda: False,
        https_port=1,
        http_port=2,
        postgres_port=3,
        storage_port=4,
        storage_api_port=5,
    )
    ok = manual.Check("x", ok=True)
    monkeypatch.setattr(manual, "check_socket", lambda: ok)
    monkeypatch.setattr(manual, "_check_compose", lambda: ok)
    monkeypatch.setattr(manual, "_check_cache", lambda _c: ok)
    monkeypatch.setattr(manual, "_port_free", lambda port: port != 2)

    checks = manual.doctor(stack)  # type: ignore[arg-type]

    ports = checks[-1]
    assert not ports.ok
    assert "http_port 2" in ports.detail


def _docker_run(monkeypatch: pytest.MonkeyPatch, codes: list[int]) -> list[list[str]]:
    calls: list[list[str]] = []

    def run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        if cmd[:3] == ["docker", "image", "ls"]:
            return subprocess.CompletedProcess(cmd, 0, "a:1\n<none>:<none>\nb:2\n", "")
        return subprocess.CompletedProcess(cmd, codes[len(calls) - 2], "", "")

    monkeypatch.setattr(manual.subprocess, "run", run)
    return calls


def test_cache_check_never_pulls_and_tries_the_next_image(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls = _docker_run(monkeypatch, [127, 0])

    assert manual._check_cache(tmp_path).ok
    runs = [call for call in calls if call[1] == "run"]
    assert len(runs) == 2
    assert all("--pull=never" in call for call in runs)


def test_cache_check_fails_when_the_engine_misses_the_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _docker_run(monkeypatch, [1])

    assert not manual._check_cache(tmp_path).ok


def test_cache_check_is_skipped_without_a_usable_image(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _docker_run(monkeypatch, [126, 127])

    check = manual._check_cache(tmp_path)

    assert check.ok
    assert "not checked" in check.detail


def test_cache_check_ignores_the_host_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _docker_run(monkeypatch, [0])
    monkeypatch.setattr(manual.socket, "gethostname", lambda: "vallu-dev.j-t")

    assert manual._check_cache(tmp_path).ok


def test_busybox_flag_tests_the_mount_in_a_container(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[list[str]] = []

    def run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(manual.subprocess, "run", run)

    assert manual._check_cache_mount(tmp_path).ok
    assert "busybox" in calls[0]
    assert "--pull=missing" in calls[0]


class FailingClient(FakeClient):
    def package(self, project_id: str) -> None:
        msg = f"Jobs failed: {project_id}"
        raise manual.CloudError(msg)

    def jobs(self, _project_id: str) -> list[dict[str, str]]:
        return [{"type": "package", "status": "failed", "feedback": "no qgis"}]


def test_failed_package_still_returns_the_session(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(manual, "QFieldCloudClient", FailingClient)

    state = manual.start_session(FakeStack(), ["one"], tmp_path)  # type: ignore[arg-type]

    assert state["ok"] is False
    assert state["project"]["id"] == "pid"
    text = manual.format_state(state)
    assert "Feedback no qgis" in text
    assert "FAILED   Jobs failed" in text


def test_up_exits_1_but_writes_the_state_when_packaging_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from typer.testing import CliRunner  # noqa: PLC0415

    from qfield_driver.cloud import cli  # noqa: PLC0415

    state = {"ok": False, "url": "u", "port": 1, "users": [], "note": "n",
             "admin": {"username": "a", "password": "p"}}  # fmt: skip
    stack = SimpleNamespace(up=lambda: None, url="u")
    monkeypatch.setattr(cli, "_stack", lambda *_a: stack)
    monkeypatch.setattr(cli, "start_session", lambda *_a: state)
    target = tmp_path / "s.json"

    result = CliRunner().invoke(cli.app, ["up", "--user", "x", "--state", str(target)])

    assert result.exit_code == 1
    assert json.loads(target.read_text())["ok"] is False


def test_up_stops_on_a_dead_socket_before_building(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from typer.testing import CliRunner  # noqa: PLC0415

    from qfield_driver.cloud import cli  # noqa: PLC0415

    built: list[bool] = []
    stack = SimpleNamespace(up=lambda: built.append(True), url="u")
    monkeypatch.setattr(cli, "_stack", lambda *_a: stack)
    monkeypatch.setattr(
        cli, "check_socket", lambda: manual._fail("container socket", "dead")
    )

    result = CliRunner().invoke(cli.app, ["up"])

    assert result.exit_code == 1
    assert "dead" in result.output
    assert not built


def test_up_failure_points_to_doctor(monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner  # noqa: PLC0415

    from qfield_driver.cloud import cli  # noqa: PLC0415

    def up() -> None:
        msg = "boom"
        raise cli.StackError(msg)

    monkeypatch.setattr(cli, "_stack", lambda *_a: SimpleNamespace(up=up))
    monkeypatch.setattr(
        cli, "check_socket", lambda: manual._ok("container socket", "x")
    )

    result = CliRunner().invoke(cli.app, ["up"])

    assert result.exit_code == 1
    assert "qfdc doctor" in result.output


def test_socket_check_skips_a_remote_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCKER_HOST", "tcp://engine:2375")

    check = manual.check_socket()

    assert check.ok
    assert "not checked" in check.detail
