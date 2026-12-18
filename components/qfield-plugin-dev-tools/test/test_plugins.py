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

import zipfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from qfield_plugin_dev_tools import cli, plugins, start
from qfield_plugin_dev_tools.plugins import (
    PluginError,
    check_qfield_closed,
    clean_plugin,
    default_conf,
    deploy_plugin,
    running_qfield,
    zip_plugin,
)

OTHER = (
    "[General]\nenableInfoCollection=false\n\n[qfield]\nplugins\\other\\uuid=other\n"
)


@pytest.fixture
def plugin(tmp_path: Path) -> Path:
    source = tmp_path / "src" / "myplugin"
    (source / "lib").mkdir(parents=True)
    (source / "main.qml").write_text("import QtQuick\nItem {}\n")
    (source / "lib" / "util.js").write_text("var a = 1;")
    return source


@pytest.fixture
def plugins_dir(tmp_path: Path) -> Path:
    return tmp_path / "QField Documents" / "plugins"


@pytest.fixture
def conf(tmp_path: Path) -> Path:
    return tmp_path / "config" / "QField.conf"


def test_deploy_copies_the_plugin_and_enables_it_by_its_real_path(
    plugin: Path, plugins_dir: Path, conf: Path
) -> None:
    target = deploy_plugin(plugin, "myplugin", plugins_dir, conf)

    assert not target.is_symlink()
    assert (target / "lib" / "util.js").read_text() == "var a = 1;"
    key = str(target / "main.qml").replace("/", "_").replace(" ", "%20")
    lines = conf.read_text().splitlines()
    assert lines[0] == "[qfield]"
    assert f"plugins\\{key}\\userEnabled=true" in lines
    assert f"plugins\\{key}\\uuid=myplugin" in lines
    assert "%20" in key


def test_deploy_leaves_the_permission_to_qfield_unless_asked(
    plugin: Path, plugins_dir: Path, conf: Path
) -> None:
    deploy_plugin(plugin, "myplugin", plugins_dir, conf)
    assert "permissionGranted" not in conf.read_text()

    deploy_plugin(plugin, "myplugin", plugins_dir, conf, grant=True)

    assert conf.read_text().count("permissionGranted=true") == 1


def test_deploy_keeps_the_rest_of_the_conf_and_is_repeatable(
    plugin: Path, plugins_dir: Path, conf: Path
) -> None:
    conf.parent.mkdir()
    conf.write_text(OTHER)

    deploy_plugin(plugin, "myplugin", plugins_dir, conf)
    first = conf.read_text()
    deploy_plugin(plugin, "myplugin", plugins_dir, conf)

    assert conf.read_text() == first
    assert first.startswith("[General]\nenableInfoCollection=false\n\n[qfield]\n")
    assert "plugins\\other\\uuid=other" in first
    assert first.count("uuid=myplugin") == 1


def test_deploy_adds_to_a_qfield_group_that_is_not_last(
    plugin: Path, plugins_dir: Path, conf: Path
) -> None:
    conf.parent.mkdir()
    conf.write_text("[qfield]\nplugins\\other\\uuid=other\n[zzz]\na=b\n")

    deploy_plugin(plugin, "myplugin", plugins_dir, conf)

    assert conf.read_text().endswith("[zzz]\na=b\n")
    assert "uuid=myplugin\n[zzz]" in conf.read_text()


def test_deploy_replaces_the_copy_so_deleted_files_go(
    plugin: Path, plugins_dir: Path, conf: Path
) -> None:
    target = deploy_plugin(plugin, "myplugin", plugins_dir, conf)
    (plugin / "lib" / "util.js").unlink()

    deploy_plugin(plugin, "myplugin", plugins_dir, conf)

    assert not (target / "lib" / "util.js").exists()


def test_deploy_replaces_an_old_symlink_without_touching_its_target(
    plugin: Path, plugins_dir: Path, conf: Path
) -> None:
    plugins_dir.mkdir(parents=True)
    (plugins_dir / "myplugin").symlink_to(plugin, target_is_directory=True)

    target = deploy_plugin(plugin, "myplugin", plugins_dir, conf)

    assert not target.is_symlink()
    assert (plugin / "lib" / "util.js").exists()


def test_deploy_needs_a_main_qml(tmp_path: Path, plugins_dir: Path, conf: Path) -> None:
    with pytest.raises(PluginError, match=r"No main\.qml"):
        deploy_plugin(tmp_path, "x", plugins_dir, conf)


def test_deploy_leaves_out_hidden_files_and_caches(
    plugin: Path, plugins_dir: Path, conf: Path
) -> None:
    (plugin / ".git").mkdir()
    (plugin / ".git" / "HEAD").write_text("x")
    (plugin / "dist").mkdir()

    target = deploy_plugin(plugin, "myplugin", plugins_dir, conf)

    assert sorted(path.name for path in target.iterdir()) == ["lib", "main.qml"]


def test_clean_removes_the_copy_and_only_its_conf_lines(
    plugin: Path, plugins_dir: Path, conf: Path
) -> None:
    conf.parent.mkdir()
    conf.write_text(OTHER)
    deploy_plugin(plugin, "myplugin", plugins_dir, conf)

    assert clean_plugin("myplugin", plugins_dir, conf)

    assert not (plugins_dir / "myplugin").exists()
    assert conf.read_text() == OTHER


def test_clean_without_a_plugin_changes_nothing(plugins_dir: Path, conf: Path) -> None:
    assert not clean_plugin("myplugin", plugins_dir, conf)
    assert not conf.exists()


def test_default_conf_follows_xdg_config_home(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))

    assert default_conf() == tmp_path / "OPENGIS.ch" / "QField.conf"


def test_zip_has_main_qml_at_the_root_and_is_named_after_the_folder(
    plugin: Path, tmp_path: Path
) -> None:
    (plugin / ".git").mkdir()
    (plugin / ".git" / "HEAD").write_text("x")
    (plugin / "__pycache__").mkdir()
    (plugin / "__pycache__" / "a.pyc").write_text("x")
    (plugin / "old.zip").write_text("x")

    archive = zip_plugin(plugin, tmp_path / "dist")

    assert archive.name == "myplugin.zip"
    assert sorted(zipfile.ZipFile(archive).namelist()) == ["lib/util.js", "main.qml"]


def test_zip_name_carries_the_metadata_version(plugin: Path, tmp_path: Path) -> None:
    (plugin / "metadata.txt").write_text("[general]\nname=My\nversion=1.2.0\n")

    assert zip_plugin(plugin, tmp_path).name == "myplugin-v1.2.0.zip"


def test_zip_needs_a_main_qml(tmp_path: Path) -> None:
    with pytest.raises(PluginError, match=r"No main\.qml"):
        zip_plugin(tmp_path, tmp_path / "dist")


APP = '#!/bin/sh\necho "$HOME|$XDG_CONFIG_HOME|$1" > "$HOME/ran"\nexit 3\n'


@pytest.fixture
def fake_qfield(tmp_path: Path) -> Path:
    app_run = tmp_path / "AppRun"
    app_run.write_text(APP)
    app_run.chmod(0o755)
    return app_run


@pytest.fixture
def project(tmp_path: Path) -> Path:
    folder = tmp_path / "proj"
    folder.mkdir()
    (folder / "p.qgz").write_text("project")
    (folder / "data.gpkg").write_text("v1")
    (folder / "data.gpkg-wal").write_text("wal")
    return folder / "p.qgz"


def test_seed_puts_the_plugin_enabled_and_the_defaults_in_the_profile(
    plugin: Path, tmp_path: Path
) -> None:
    home = tmp_path / "home"

    assert start.seed_profile(home, plugin, "myplugin") is None

    conf = (home / ".config/OPENGIS.ch/QField.conf").read_text()
    assert "enableInfoCollection=false" in conf
    assert "showDashboardGuide=false" in conf
    assert "uuid=myplugin" in conf
    assert "permissionGranted=true" in conf
    plugin_dir = home / "Documents/QField Documents/QField/plugins/myplugin"
    assert (plugin_dir / "main.qml").is_file()


def test_seed_keeps_settings_and_project_edits_but_refreshes_the_plugin(
    plugin: Path, project: Path, tmp_path: Path
) -> None:
    home = tmp_path / "home"
    copy = start.seed_profile(home, plugin, "myplugin", project)
    assert copy is not None
    copy.with_name("data.gpkg").write_text("edited in QField")
    conf = home / ".config/OPENGIS.ch/QField.conf"
    conf.write_text(conf.read_text() + "[Mine]\nkept=1\n")
    (plugin / "main.qml").write_text("Item { property int v: 2 }")

    again = start.seed_profile(home, plugin, "myplugin", project)

    assert again == copy
    assert copy.with_name("data.gpkg").read_text() == "edited in QField"
    assert "kept=1" in conf.read_text()
    assert conf.read_text().count("uuid=myplugin") == 1
    plugin_main = home / "Documents/QField Documents/QField/plugins/myplugin/main.qml"
    assert "v: 2" in plugin_main.read_text()


def test_seed_sets_qfields_language_and_keeps_it_until_changed(
    plugin: Path, tmp_path: Path
) -> None:
    home = tmp_path / "home"
    conf = home / ".config/OPENGIS.ch/QField.conf"

    start.seed_profile(home, plugin, "myplugin", locale="fi")
    assert "customLanguage=fi" in conf.read_text().splitlines()
    start.seed_profile(home, plugin, "myplugin")
    assert "customLanguage=fi" in conf.read_text().splitlines()
    start.seed_profile(home, plugin, "myplugin", locale="pt_BR")
    assert conf.read_text().count("customLanguage=") == 1
    start.seed_profile(home, plugin, "myplugin", locale="")
    assert "customLanguage" not in conf.read_text()


def test_seed_copies_the_project_without_database_sidecars(
    plugin: Path, project: Path, tmp_path: Path
) -> None:
    copy = start.seed_profile(tmp_path / "home", plugin, "myplugin", project)

    assert copy is not None
    assert sorted(path.name for path in copy.parent.iterdir()) == [
        "data.gpkg",
        "p.qgz",
    ]


def test_run_gives_qfield_the_profile_as_its_home_and_the_project(
    fake_qfield: Path, project: Path, tmp_path: Path
) -> None:
    home = tmp_path / "home"
    home.mkdir()

    code = start.run_qfield(fake_qfield, home, project)

    assert code == 3
    assert (home / "ran").read_text().strip() == f"{home}|{home}/.config|{project}"


def test_run_drops_the_qgis_and_python_environment(
    fake_qfield: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_qfield.write_text(
        '#!/bin/sh\necho "$PYTHONPATH$QT_PLUGIN_PATH" > "$HOME/ran"\n'
    )
    monkeypatch.setenv("PYTHONPATH", "/qgis")
    monkeypatch.setenv("QT_PLUGIN_PATH", "/qt")
    home = tmp_path / "home"
    home.mkdir()

    start.run_qfield(fake_qfield, home, None)

    assert (home / "ran").read_text().strip() == ""


def test_cli_start_seeds_the_profile_runs_qfield_and_passes_its_exit_code(
    plugin: Path, project: Path, tmp_path: Path, fake_qfield: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    versions: list[str] = []

    def fetch(version: str, _cache: Path) -> Path:
        versions.append(version)
        return fake_qfield

    monkeypatch.setattr(cli, "appimage", fetch)

    result = CliRunner().invoke(
        cli.app,
        ["start", str(plugin), "--project", str(project),
         "--cache-dir", str(tmp_path / "cache"), "--qfield-version", "4.2.9"],
    )  # fmt: skip

    assert result.exit_code == 3, result.output
    assert versions == ["4.2.9"]
    home = tmp_path / "cache" / "qfield-plugin-dev-tools" / "profiles" / "myplugin"
    assert (home / "ran").read_text().strip().endswith("p.qgz")


def test_cli_start_fresh_deletes_the_profile_first(
    plugin: Path, tmp_path: Path, fake_qfield: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "appimage", lambda *_a: fake_qfield)
    home = tmp_path / "cache" / "qfield-plugin-dev-tools" / "profiles" / "myplugin"
    home.mkdir(parents=True)
    (home / "old").write_text("x")

    CliRunner().invoke(
        cli.app,
        ["start", str(plugin), "--cache-dir", str(tmp_path / "cache"), "--fresh"],
    )

    assert not (home / "old").exists()


def test_cli_deploys_and_cleans_with_the_environment(
    plugin: Path, plugins_dir: Path, conf: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("QFIELD_PLUGINS_DIR", str(plugins_dir))
    monkeypatch.setenv("QFIELD_CONF", str(conf))
    runner = CliRunner()

    deployed = runner.invoke(cli.app, ["deploy", str(plugin)])
    cleaned = runner.invoke(cli.app, ["clean", "myplugin"])

    assert deployed.exit_code == 0, deployed.output
    assert cleaned.exit_code == 0, cleaned.output
    assert "Removed" in cleaned.output


def test_cli_reports_a_plugin_folder_without_main_qml(
    tmp_path: Path, plugins_dir: Path, conf: Path
) -> None:
    result = CliRunner().invoke(
        cli.app,
        ["deploy", str(tmp_path), "--plugins-dir", str(plugins_dir),
         "--conf", str(conf)],
    )  # fmt: skip

    assert result.exit_code == 1
    assert "main.qml" in result.output


def test_cli_zip_writes_into_the_output_folder(plugin: Path, tmp_path: Path) -> None:
    result = CliRunner().invoke(
        cli.app, ["zip", str(plugin), "--output-dir", str(tmp_path / "out")]
    )

    assert result.exit_code == 0, result.output
    assert (tmp_path / "out" / "myplugin.zip").is_file()


def _process(proc: Path, pid: int, comm: str, home: str | None) -> None:
    folder = proc / str(pid)
    folder.mkdir()
    (folder / "comm").write_text(f"{comm}\n")
    environ = [f"HOME={home}"] if home else []
    (folder / "environ").write_bytes("\0".join(["LANG=C", *environ]).encode())


def test_only_a_qfield_on_your_own_profile_counts_as_running(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Path, "home", lambda: Path("/home/me"))
    proc = tmp_path / "proc"
    proc.mkdir()
    _process(proc, 10, "qfield", "/home/me")
    _process(proc, 11, "qfield", "/cache/profiles/myplugin")
    _process(proc, 12, "firefox", "/home/me")
    _process(proc, 13, "qfield", None)
    (proc / "self").mkdir()

    assert sorted(running_qfield(proc)) == [10, 13]


def test_check_closed_names_the_pid_and_the_way_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Path, "home", lambda: Path("/home/me"))
    proc = tmp_path / "proc"
    proc.mkdir()
    _process(proc, 10, "qfield", "/home/me")

    with pytest.raises(PluginError, match=r"pid 10.*--force"):
        check_qfield_closed(proc)


def test_cli_refuses_to_change_your_own_conf_while_qfield_runs(
    plugin: Path, plugins_dir: Path, conf: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def running() -> None:
        msg = "QField is running (pid 10)"
        raise PluginError(msg)

    monkeypatch.setattr(cli, "check_qfield_closed", running)
    monkeypatch.setattr(cli, "default_conf", lambda: conf)
    monkeypatch.setattr(cli, "default_plugins_dir", lambda: plugins_dir)
    runner = CliRunner()

    refused = runner.invoke(cli.app, ["deploy", str(plugin)])
    forced = runner.invoke(cli.app, ["deploy", str(plugin), "--force"])
    refused_clean = runner.invoke(cli.app, ["clean", "myplugin"])

    assert refused.exit_code == 1
    assert "running" in refused.output
    assert forced.exit_code == 0, forced.output
    assert refused_clean.exit_code == 1


def test_cli_does_not_check_qfield_for_a_conf_of_your_choosing(
    plugin: Path, plugins_dir: Path, conf: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def running() -> None:
        msg = "QField is running"
        raise PluginError(msg)

    monkeypatch.setattr(cli, "check_qfield_closed", running)

    result = CliRunner().invoke(
        cli.app,
        ["deploy", str(plugin), "--plugins-dir", str(plugins_dir), "--conf", str(conf)],
    )

    assert result.exit_code == 0, result.output


def test_cli_deploy_can_grant_the_permission(
    plugin: Path, plugins_dir: Path, conf: Path
) -> None:
    result = CliRunner().invoke(
        cli.app,
        ["deploy", str(plugin), "--plugins-dir", str(plugins_dir), "--conf", str(conf),
         "--grant-permission"],
    )  # fmt: skip

    assert result.exit_code == 0, result.output
    assert "permissionGranted=true" in conf.read_text()


def test_a_failed_zip_leaves_no_folder_and_no_part_zip(
    plugin: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_args: object, **_kwargs: object) -> None:
        msg = "disk full"
        raise OSError(msg)

    monkeypatch.setattr(plugins.zipfile.ZipFile, "write", fail)

    with pytest.raises(OSError, match="disk full"):
        zip_plugin(plugin, tmp_path / "dist")

    assert not (tmp_path / "dist").exists()
