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

"""Start a QField on a plugin, in a profile of its own."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
from typing import TYPE_CHECKING

from qfield_fetch import default_cache_dir
from qfield_plugin_dev_tools.plugins import (
    PLUGIN_ENTRY,
    check_plugin_dir,
    copy_plugin,
    enable_plugin,
)
from qfield_plugin_dev_tools.profile import PLUGINS_DIR, edit_conf_group

if TYPE_CHECKING:
    from pathlib import Path

PROFILE_ROOT = "qfield-plugin-dev-tools/profiles"
TERMINATE_TIMEOUT_S = 10
PROJECT_IGNORED = shutil.ignore_patterns("*-wal", "*-shm", ".git")
# The AppImage brings its own Qt, a QGIS or Python environment would break it.
DROPPED_ENV = ("QGIS_PREFIX_PATH", "QT_PLUGIN_PATH", "PYTHONPATH")
# Not for a development profile: telemetry, and the intros of a first run.
DEFAULTS = {
    "[General]": ["enableInfoCollection=false"],
    # The spelling is the one QField 4.2.9 reads, see `seed_profile`.
    "[QField]": ["showMapCanvasGuide=false", "showDashboardGuide=false"],
}


def profile_dir(name: str, cache_dir: Path | None = None) -> Path:
    """Return the profile of a plugin, it keeps QField's settings between starts."""
    return (cache_dir or default_cache_dir()) / PROFILE_ROOT / name


def _conf(home: Path) -> Path:
    return home / ".config/OPENGIS.ch/QField.conf"


def seed_profile(
    home: Path,
    plugin_dir: Path,
    name: str,
    project: Path | None = None,
    locale: str | None = None,
) -> Path | None:
    """Put the plugin, and a copy of the project, into a profile.

    The plugin is copied on every start. The settings and the project copy stay,
    so edits made in QField are kept, delete the profile to start over.

    :param locale: QField's language, `fi` or `pt_BR`, empty for the system's. It
        stays in the profile, `None` leaves what the profile has.
    :return: The project in the profile
    """
    check_plugin_dir(plugin_dir)
    conf = _conf(home)
    if not conf.exists():
        for group, lines in DEFAULTS.items():
            edit_conf_group(conf, group, "", lines)
    if locale is not None:
        edit_conf_group(
            conf,
            "[General]",
            "customLanguage=",
            [f"customLanguage={locale}"] * bool(locale),
        )
    target = home / PLUGINS_DIR / name
    copy_plugin(plugin_dir, target)
    enable_plugin(conf, target / PLUGIN_ENTRY, name)
    if project is None:
        return None
    copy = home / "projects" / project.parent.name
    if not copy.exists():
        shutil.copytree(project.parent, copy, ignore=PROJECT_IGNORED)
    return copy / project.name


def run_qfield(app_run: Path, home: Path, project: Path | None) -> int:
    """Run QField on the profile until it exits, and return its exit code.

    QField writes to the terminal, so a plugin's `console.log` shows there.
    """
    env = {name: value for name, value in os.environ.items() if name not in DROPPED_ENV}
    env.update(
        HOME=str(home),
        XDG_CONFIG_HOME=str(home / ".config"),
        XDG_DATA_HOME=str(home / ".local/share"),
        XDG_CACHE_HOME=str(home / ".cache"),
    )
    command = [str(app_run), *([str(project)] if project else [])]
    # Its own process group, so that only QField is stopped, never another one.
    process = subprocess.Popen(command, env=env, start_new_session=True)  # noqa: S603 the AppImage we extracted
    try:
        return process.wait()
    except KeyboardInterrupt:
        _terminate(process)
        return 130


def _terminate(process: subprocess.Popen[bytes]) -> None:
    """Stop one started process group, never anything found by name."""
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(TERMINATE_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait(TERMINATE_TIMEOUT_S)
    except ProcessLookupError:
        pass
