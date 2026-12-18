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

"""Translate a QField plugin with Qt's `lupdate` and `lrelease`.

QField loads `main_<language>.qm` from the folder of a plugin's `main.qml`, for the
language it runs in, and falls back from `fi_FI` to `fi`. The sources are the
`main_<language>.ts` files, which stay out of the plugin.

Settings come from `[tool.qfield_plugin_dev_tools]` in the `pyproject.toml` at or
above the plugin folder, as qgis-plugin-dev-tools does, and the command line wins.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tomllib
from dataclasses import dataclass, replace
from pathlib import Path

from qfield_plugin_dev_tools.plugins import PluginError, check_plugin_dir, is_skipped

QT_BIN_ENV = "QT6_BIN"
# `lupdate` is Qt 5's on some distributions, QField's QML needs Qt 6.
PATH_NAMES = {
    "lupdate": ("lupdate-qt6", "lupdate6", "lupdate"),
    "lrelease": ("lrelease-qt6", "lrelease6", "lrelease"),
}
TOOL_DIRS = (
    "/usr/lib/qt6/bin",
    "/usr/lib64/qt6/bin",
    "/usr/lib/x86_64-linux-gnu/qt6/bin",
)
VERSION = re.compile(r"version (\d+)\.")
LANGUAGE = re.compile(r"[a-z]{2,3}(_[A-Z]{2})?")
SOURCE_SUFFIXES = (".qml", ".js")
CONFIG_TABLE = "qfield_plugin_dev_tools"
CONFIG_KEYS = frozenset(
    {
        "translation_language_codes",
        "translation_search_paths",
        "translation_i18n_path",
        "translation_function_aliases",
        "translation_source_language",
        "translation_no_obsolete",
    }
)
FUNCTION_ALIAS = re.compile(r"\w+\+?=\w+")
MESSAGE = re.compile(r"<message\b.*?</message>", re.DOTALL)
GONE = re.compile(r'<translation type="(?:vanished|obsolete)"')
TRANSLATED = re.compile(r"<(?:translation|numerusform)>[^<]+<")


class TranslationError(PluginError):
    """A translation step cannot run as asked."""


@dataclass(frozen=True)
class TranslationSettings:
    """What `[tool.qfield_plugin_dev_tools]` and the command line can set.

    :param languages: The plugin's languages, the `main_<language>.ts` files that
        exist when empty
    :param search_paths: Files and folders to extract texts from, the plugin
        folder when empty
    :param i18n_dir: Folder of the `.ts` files, `<plugin folder>/i18n` when unset
    :param function_aliases: lupdate aliases such as `qsTranslate+=tr`, for a
        plugin that calls `tr("Context", "Text")`
    :param source_language: The language the texts are written in. Its `.ts` only
        holds the plural forms, the other forms are the texts themselves.
    :param no_obsolete: Drop the texts that are gone, instead of keeping them
    """

    languages: tuple[str, ...] = ()
    search_paths: tuple[Path, ...] = ()
    i18n_dir: Path | None = None
    function_aliases: tuple[str, ...] = ()
    source_language: str | None = None
    no_obsolete: bool = False

    def __post_init__(self) -> None:
        for language in (*self.languages, *filter(None, [self.source_language])):
            if not LANGUAGE.fullmatch(language):
                msg = f"Not a language code such as fi or pt_BR: {language}"
                raise TranslationError(msg)
        for alias in self.function_aliases:
            if not FUNCTION_ALIAS.fullmatch(alias):
                msg = f"Not a function alias such as qsTranslate+=tr: {alias}"
                raise TranslationError(msg)


def find_config(plugin_dir: Path) -> Path | None:
    """Return the nearest `pyproject.toml` with the tool's table, from the plugin up."""
    for folder in (plugin_dir, *plugin_dir.parents):
        candidate = folder / "pyproject.toml"
        if candidate.is_file() and _table(candidate) is not None:
            return candidate
    return None


def _table(pyproject: Path) -> dict[str, object] | None:
    try:
        table = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as error:
        msg = f"Cannot read {pyproject}: {error}"
        raise TranslationError(msg) from error
    found = table.get("tool", {}).get(CONFIG_TABLE)
    return found if isinstance(found, dict) else None


def _strings(value: object, key: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
        msg = f"{key} must be a list of strings"
        raise TranslationError(msg)
    return tuple(value)


def load_settings(plugin_dir: Path) -> TranslationSettings:
    """Read the settings from the `pyproject.toml` at or above the plugin folder.

    Paths in it are relative to that file.
    """
    pyproject = find_config(plugin_dir)
    if pyproject is None:
        return TranslationSettings()
    table = _table(pyproject) or {}
    if unknown := sorted(set(table) - CONFIG_KEYS):
        names = ", ".join(unknown)
        msg = f"Unknown keys in [tool.{CONFIG_TABLE}] of {pyproject}: {names}"
        raise TranslationError(msg)
    base = pyproject.parent
    search = _strings(table.get("translation_search_paths", []), "search paths")
    i18n = table.get("translation_i18n_path")
    source = table.get("translation_source_language")
    no_obsolete = table.get("translation_no_obsolete", False)
    if not isinstance(no_obsolete, bool) or not isinstance(i18n or "", str):
        msg = f"Wrong types in [tool.{CONFIG_TABLE}] of {pyproject}"
        raise TranslationError(msg)
    return TranslationSettings(
        languages=_strings(
            table.get("translation_language_codes", []), "language codes"
        ),
        search_paths=tuple(base / path for path in search),
        i18n_dir=base / str(i18n) if i18n else None,
        function_aliases=_strings(
            table.get("translation_function_aliases", []), "function aliases"
        ),
        source_language=str(source) if source else None,
        no_obsolete=no_obsolete,
    )


def with_overrides(  # noqa: PLR0913 one parameter per setting
    settings: TranslationSettings,
    *,
    languages: list[str] | None = None,
    i18n_dir: Path | None = None,
    function_aliases: list[str] | None = None,
    source_language: str | None = None,
    no_obsolete: bool | None = None,
) -> TranslationSettings:
    """Return the settings with what the command line gave, it wins."""
    changes: dict[str, object] = {}
    if languages:
        changes["languages"] = tuple(languages)
    if i18n_dir is not None:
        changes["i18n_dir"] = i18n_dir
    if function_aliases:
        changes["function_aliases"] = tuple(function_aliases)
    if source_language:
        changes["source_language"] = source_language
    if no_obsolete is not None:
        changes["no_obsolete"] = no_obsolete
    return replace(settings, **changes)  # type: ignore[arg-type]


def _is_qt6(tool: Path) -> bool:
    try:
        completed = subprocess.run(  # noqa: S603 a candidate Qt tool
            [str(tool), "-version"],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    match = VERSION.search(completed.stdout + completed.stderr)
    return match is not None and match[1] == "6"


def find_qt_tool(name: str) -> Path:
    """Return a Qt 6 tool such as `lupdate`, from `QT6_BIN`, `PATH` or known folders."""
    candidates: list[Path] = []
    if folder := os.environ.get(QT_BIN_ENV):
        candidates.append(Path(folder).expanduser() / name)
    aliases = PATH_NAMES.get(name, (f"{name}-qt6", f"{name}6", name))
    candidates += [Path(found) for alias in aliases if (found := shutil.which(alias))]
    candidates += [Path(folder) / name for folder in TOOL_DIRS]
    for candidate in candidates:
        if candidate.is_file() and _is_qt6(candidate):
            return candidate
    msg = (
        f"No Qt 6 {name} found. Install the Qt 6 localization tools (Debian:"
        f" qt6-l10n-tools, Fedora: qt6-linguist, Arch: qt6-tools), or set"
        f" {QT_BIN_ENV} to the folder of the Qt 6 tools."
    )
    raise TranslationError(msg)


def _run(command: list[str]) -> None:
    completed = subprocess.run(  # noqa: S603 a Qt tool and our own paths
        command, check=False, capture_output=True, text=True
    )
    if completed.returncode:
        msg = f"{Path(command[0]).name} failed:\n{completed.stderr[-2000:]}"
        raise TranslationError(msg)


def default_i18n_dir(plugin_dir: Path) -> Path:
    return plugin_dir / "i18n"


def i18n_dir_of(plugin_dir: Path, settings: TranslationSettings) -> Path:
    return settings.i18n_dir or default_i18n_dir(plugin_dir)


def ts_file(i18n_dir: Path, language: str) -> Path:
    return i18n_dir / f"main_{language}.ts"


def languages(i18n_dir: Path) -> list[str]:
    """Return the languages that have a `.ts` file."""
    return sorted(
        path.stem.removeprefix("main_") for path in i18n_dir.glob("main_*.ts")
    )


def selected_languages(i18n_dir: Path, settings: TranslationSettings) -> list[str]:
    """Return the plugin's languages: the configured ones, else the `.ts` files."""
    return list(settings.languages) or languages(i18n_dir)


def ignored_languages(i18n_dir: Path, settings: TranslationSettings) -> list[str]:
    """Return the `.ts` files' languages that the configured list leaves out."""
    if not settings.languages:
        return []
    return [name for name in languages(i18n_dir) if name not in settings.languages]


def _sources(plugin_dir: Path, settings: TranslationSettings) -> list[Path]:
    found: list[Path] = []
    for root in settings.search_paths or (plugin_dir,):
        if root.is_file():
            found.append(root)
            continue
        found += [
            path
            for path in sorted(root.rglob("*"))
            if path.is_file()
            and path.suffix in SOURCE_SUFFIXES
            and not is_skipped(path.relative_to(root))
        ]
    return list(dict.fromkeys(found))


def _active(text: str) -> list[str]:
    return [m for m in MESSAGE.findall(text) if not GONE.search(m)]


def _translated(text: str) -> list[str]:
    return [
        m
        for m in _active(text)
        if 'type="unfinished"' not in m and TRANSLATED.search(m)
    ]


def _lupdate_command(
    plugin_dir: Path, target: Path, language: str, settings: TranslationSettings
) -> list[str]:
    command = [
        str(find_qt_tool("lupdate")),
        *map(str, _sources(plugin_dir, settings)),
        *("-ts", str(target)),
        *("-target-language", language),
        # Relative to the `.ts`, the same on every machine
        *("-locations", "relative"),
    ]
    if settings.function_aliases:
        command += ["-tr-function-alias", ",".join(settings.function_aliases)]
    if settings.no_obsolete:
        command.append("-no-obsolete")
    if settings.source_language:
        command += ["-source-language", settings.source_language]
        if language == settings.source_language:
            command.append("-pluralonly")
    return command


def _lupdate(plugin_dir: Path, language: str, settings: TranslationSettings) -> Path:
    i18n_dir = i18n_dir_of(plugin_dir, settings)
    target = ts_file(i18n_dir, language)
    i18n_dir.mkdir(parents=True, exist_ok=True)
    before = target.read_text(encoding="utf-8") if target.exists() else None
    try:
        _run(_lupdate_command(plugin_dir, target, language, settings))
        after = target.read_text(encoding="utf-8")
        if before is not None and _translated(before) and not _active(after):
            msg = (
                f"lupdate found no texts for {target.name}, which has"
                f" {len(_translated(before))} translations, and they would all be"
                ' lost. A plugin that calls tr("Context", "Text") needs'
                " --function-alias qsTranslate+=tr, left as it was."
            )
            raise TranslationError(msg)  # noqa: TRY301 restored just below
    except (TranslationError, OSError):
        if before is not None:
            target.write_text(before, encoding="utf-8")
        raise
    return target


def add_language(
    plugin_dir: Path, language: str, settings: TranslationSettings | None = None
) -> Path:
    """Create the `.ts` file of a language, with the plugin's source texts."""
    check_plugin_dir(plugin_dir)
    settings = settings or TranslationSettings()
    TranslationSettings(languages=(language,))  # validates the code
    i18n_dir = i18n_dir_of(plugin_dir, settings)
    if ts_file(i18n_dir, language).exists():
        msg = f"{ts_file(i18n_dir, language)} exists, use update"
        raise TranslationError(msg)
    return _lupdate(plugin_dir, language, settings)


def _languages_or_error(i18n_dir: Path, settings: TranslationSettings) -> list[str]:
    found = selected_languages(i18n_dir, settings)
    if not found:
        msg = f"No main_<language>.ts in {i18n_dir}, start one with `translations add`"
        raise TranslationError(msg)
    return found


def update_translations(
    plugin_dir: Path, settings: TranslationSettings | None = None
) -> list[Path]:
    """Update the `.ts` file of each language with the plugin's current texts.

    A configured language without a `.ts` file gets one.
    """
    check_plugin_dir(plugin_dir)
    settings = settings or TranslationSettings()
    i18n_dir = i18n_dir_of(plugin_dir, settings)
    found = _languages_or_error(i18n_dir, settings)
    return [_lupdate(plugin_dir, language, settings) for language in found]


def release_translations(
    plugin_dir: Path, settings: TranslationSettings | None = None
) -> list[Path]:
    """Compile each language's `.ts` into a `.qm` next to the plugin's `main.qml`."""
    check_plugin_dir(plugin_dir)
    settings = settings or TranslationSettings()
    i18n_dir = i18n_dir_of(plugin_dir, settings)
    found = _languages_or_error(i18n_dir, settings)
    if missing := [lang for lang in found if not ts_file(i18n_dir, lang).exists()]:
        msg = f"No .ts file for {', '.join(missing)}, run `translations update`"
        raise TranslationError(msg)
    lrelease = str(find_qt_tool("lrelease"))
    compiled = []
    for language in found:
        target = plugin_dir / f"main_{language}.qm"
        _run([lrelease, str(ts_file(i18n_dir, language)), "-qm", str(target)])
        compiled.append(target)
    return compiled
