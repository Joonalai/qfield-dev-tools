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

"""Put a QField plugin from a source folder into QField, or into a zip."""

from __future__ import annotations

import configparser
import os
import shutil
import tempfile
import zipfile
from fnmatch import fnmatch
from pathlib import Path

from qfield_plugin_dev_tools.profile import (
    PLUGINS_DIR,
    PLUGINS_GROUP,
    edit_conf_group,
    plugin_settings,
    settings_key,
)

PLUGIN_ENTRY = "main.qml"
# Never part of a plugin: version control, caches and hidden files, earlier builds.
# Translation sources stay out, QField loads the `.qm` files.
SKIPPED_PATTERNS = (".*", "__pycache__", "dist", "*.zip", "i18n", "*.ts")
SKIPPED = shutil.ignore_patterns(*SKIPPED_PATTERNS)


class PluginError(RuntimeError):
    """A plugin cannot be deployed, removed or zipped as asked."""


def default_plugins_dir() -> Path:
    """Return QField's plugins folder in the home directory."""
    return Path.home() / PLUGINS_DIR


def default_conf() -> Path:
    """Return QField's `QField.conf` in the user's config directory."""
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return config / "OPENGIS.ch" / "QField.conf"


def enable_plugin(conf: Path, main_qml: Path, uuid: str, *, grant: bool = True) -> None:
    """Enable the plugin at `main_qml` in `QField.conf`, see `plugin_settings`."""
    prefix = f"plugins\\{settings_key(main_qml)}\\"
    lines = plugin_settings(main_qml, uuid, grant=grant)
    edit_conf_group(conf, PLUGINS_GROUP, prefix, lines)


def disable_plugin(conf: Path, main_qml: Path) -> None:
    """Remove the plugin at `main_qml` from `QField.conf`."""
    prefix = f"plugins\\{settings_key(main_qml)}\\"
    edit_conf_group(conf, PLUGINS_GROUP, prefix, [])


def check_plugin_dir(plugin_dir: Path) -> None:
    if not (plugin_dir / PLUGIN_ENTRY).is_file():
        msg = f"No {PLUGIN_ENTRY} in {plugin_dir}"
        raise PluginError(msg)


def copy_plugin(plugin_dir: Path, target: Path) -> None:
    """Replace `target` with a copy of the plugin.

    Never a symlink: QField's uninstall deletes the folder's files, through a
    link it would delete the sources.
    """
    if target.is_symlink():
        target.unlink()
    else:
        shutil.rmtree(target, ignore_errors=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(plugin_dir, target, ignore=SKIPPED)


def deploy_plugin(
    plugin_dir: Path,
    name: str,
    plugins_dir: Path,
    conf: Path,
    *,
    grant: bool = False,
) -> Path:
    """Copy a plugin into QField's plugins folder and enable it.

    `name` is the plugin's uuid in QField. QField rewrites `QField.conf` when it
    exits, so deploy while it is closed, see `check_qfield_closed`.

    :param grant: Grant the plugin's permission too, QField asks at its next start
        otherwise
    """
    check_plugin_dir(plugin_dir)
    target = plugins_dir / name
    copy_plugin(plugin_dir, target)
    enable_plugin(conf, target / PLUGIN_ENTRY, name, grant=grant)
    return target


def clean_plugin(name: str, plugins_dir: Path, conf: Path) -> bool:
    """Remove a deployed plugin and its `QField.conf` entries.

    :return: Whether a plugin was there
    """
    target = plugins_dir / name
    found = target.is_symlink() or target.exists()
    if target.is_symlink():
        target.unlink()
    else:
        shutil.rmtree(target, ignore_errors=True)
    if conf.exists():
        disable_plugin(conf, target / PLUGIN_ENTRY)
    return found


def running_qfield(proc: Path = Path("/proc")) -> list[int]:
    """Return the pids of QField processes that use your own profile.

    One with another `HOME`, such as the profile of `start` or of a test app,
    never writes your `QField.conf`.
    """
    home = str(Path.home())
    pids = []
    for entry in proc.iterdir():
        try:
            if (entry / "comm").read_text().strip() != "qfield":
                continue
            environ = (entry / "environ").read_bytes().split(b"\0")
        except (OSError, ValueError):
            # Gone, or not ours to read: not one that we can say is another profile.
            if (entry / "comm").exists() and entry.name.isdigit():
                pids.append(int(entry.name))
            continue
        if f"HOME={home}".encode() in environ or not any(
            item.startswith(b"HOME=") for item in environ
        ):
            pids.append(int(entry.name))
    return pids


def check_qfield_closed(proc: Path = Path("/proc")) -> None:
    """Raise when your QField runs, it would write its settings over our change."""
    if pids := running_qfield(proc):
        listed = ", ".join(map(str, pids))
        msg = (
            f"QField is running (pid {listed}). Close it first, it writes its"
            " settings back when it exits and would undo this, or use --force."
        )
        raise PluginError(msg)


def _version(plugin_dir: Path) -> str:
    metadata = configparser.ConfigParser(interpolation=None)
    metadata.read(plugin_dir / "metadata.txt", encoding="utf-8")
    return metadata.get("general", "version", fallback="").strip()


def zip_plugin(plugin_dir: Path, output_dir: Path) -> Path:
    """Zip a plugin the way QField installs it, `main.qml` at the root.

    The zip is named after the plugin folder, with `-v<version>` when
    `metadata.txt` has a version, which QField strips on install.
    """
    check_plugin_dir(plugin_dir)
    version = _version(plugin_dir)
    suffix = f"-v{version}" if version else ""
    output = output_dir / f"{plugin_dir.name}{suffix}.zip"
    # Zipped aside and moved, so a failure leaves neither a folder nor a part zip.
    with tempfile.TemporaryDirectory() as scratch:
        built = Path(scratch) / output.name
        with zipfile.ZipFile(built, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(plugin_dir.rglob("*")):
                relative = path.relative_to(plugin_dir)
                if path.is_file() and not is_skipped(relative):
                    archive.write(path, relative.as_posix())
        output_dir.mkdir(parents=True, exist_ok=True)
        shutil.move(built, output)
    return output


def is_skipped(relative: Path) -> bool:
    """Whether a file is one of the `SKIPPED` kinds, as `copytree` would skip it."""
    return any(
        fnmatch(part, pattern)
        for part in relative.parts
        for pattern in SKIPPED_PATTERNS
    )
