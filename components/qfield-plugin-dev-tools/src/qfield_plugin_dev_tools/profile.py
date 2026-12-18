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

"""How a QField profile stores plugins, shared with qfield-driver."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

# Relative to the home directory, where QField looks for app plugins.
PLUGINS_DIR = "Documents/QField Documents/QField/plugins"
# QField keeps its app plugin settings in this group of `QField.conf`.
PLUGINS_GROUP = "[qfield]"


def settings_key(main_qml: Path) -> str:
    """Return a plugin's key in `QField.conf`."""
    return str(main_qml).replace("/", "_").replace(" ", "%20")


def plugin_settings(main_qml: Path, uuid: str, *, grant: bool = True) -> list[str]:
    """Return the `QField.conf` lines that enable an app plugin.

    :param grant: Also grant its permission. Without it QField asks once, at the
        next start, and remembers the answer for that path.
    """
    key = settings_key(main_qml)
    return [
        f"plugins\\{key}\\userEnabled=true",
        *([f"plugins\\{key}\\permissionGranted=true"] if grant else []),
        f"plugins\\{key}\\uuid={uuid}",
    ]


def edit_conf_group(conf: Path, group: str, prefix: str, add: list[str]) -> None:
    """Replace the lines of a `QField.conf` group that start with `prefix`.

    Every other line stays as it is, QField writes more than an ini parser keeps.
    """
    lines = conf.read_text(encoding="utf-8").splitlines() if conf.exists() else []
    if group not in lines:
        lines += [group]
    start = lines.index(group) + 1
    end = next(
        (i for i in range(start, len(lines)) if lines[i].startswith("[")), len(lines)
    )
    kept = [line for line in lines[start:end] if not line.startswith(prefix)]
    lines[start:end] = [*kept, *add]
    conf.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text("\n".join(lines) + "\n", encoding="utf-8")
