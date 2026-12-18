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

"""The `qfield-plugin` command, helpers for developing QField plugins."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Annotated

import typer

from qfield_fetch import CACHE_ENV, FetchError, appimage, default_cache_dir
from qfield_plugin_dev_tools.plugins import (
    PluginError,
    check_qfield_closed,
    clean_plugin,
    default_conf,
    default_plugins_dir,
    deploy_plugin,
    zip_plugin,
)
from qfield_plugin_dev_tools.start import profile_dir, run_qfield, seed_profile
from qfield_plugin_dev_tools.translations import (
    TranslationSettings,
    add_language,
    i18n_dir_of,
    ignored_languages,
    load_settings,
    release_translations,
    update_translations,
    with_overrides,
)

app = typer.Typer(help="Develop QField plugins.", no_args_is_help=True)
translations_app = typer.Typer(
    help="Translate a plugin with Qt's lupdate and lrelease.", no_args_is_help=True
)
app.add_typer(translations_app, name="translations")

PluginDir = Annotated[
    Path,
    typer.Argument(
        exists=True, file_okay=False, resolve_path=True, help="Folder of main.qml."
    ),
]
Name = Annotated[
    str | None,
    typer.Option(help="Plugin uuid in QField, the folder name by default."),
]
CacheDir = Annotated[
    Path | None,
    typer.Option(
        envvar=CACHE_ENV,
        help="qfield-fetch cache, ~/.cache/qfield-fetch by default.",
        show_default=False,
    ),
]
PluginsDir = Annotated[
    Path | None,
    typer.Option(
        envvar="QFIELD_PLUGINS_DIR",
        help="QField's plugins folder, ~/Documents/QField Documents/QField/plugins.",
        show_default=False,
    ),
]
Conf = Annotated[
    Path | None,
    typer.Option(
        envvar="QFIELD_CONF",
        help="QField.conf, ~/.config/OPENGIS.ch/QField.conf by default.",
        show_default=False,
    ),
]


Force = Annotated[
    bool,
    typer.Option(help="Do not check that your QField is closed."),
]


def _check_closed(conf: Path | None, *, force: bool) -> None:
    """Check your QField is closed, only when it is your own `QField.conf`."""
    if conf is None and not force:
        check_qfield_closed()


I18nDir = Annotated[
    Path | None,
    typer.Option(
        "--i18n-dir",
        help="Folder of the main_<language>.ts files, <plugin folder>/i18n by default.",
        show_default=False,
    ),
]
FunctionAlias = Annotated[
    list[str] | None,
    typer.Option(
        "--function-alias",
        help="lupdate alias such as qsTranslate+=tr, repeat for more.",
        show_default=False,
    ),
]
SourceLanguage = Annotated[
    str | None,
    typer.Option(
        "--source-language",
        help="Language of the texts. Its file only holds the plural forms.",
        show_default=False,
    ),
]
NoObsolete = Annotated[
    bool | None,
    typer.Option(
        "--no-obsolete/--keep-obsolete",
        help="Drop the texts that are gone from the files.",
        show_default=False,
    ),
]


def _settings(  # noqa: PLR0913 one parameter per option
    plugin_dir: Path,
    *,
    i18n_dir: Path | None,
    function_alias: list[str] | None,
    source_language: str | None,
    no_obsolete: bool | None,
    languages: list[str] | None = None,
) -> TranslationSettings:
    settings = load_settings(plugin_dir)
    return with_overrides(
        settings,
        languages=languages,
        i18n_dir=i18n_dir.expanduser().absolute() if i18n_dir else None,
        function_aliases=function_alias,
        source_language=source_language,
        no_obsolete=no_obsolete,
    )


@app.callback()
def main() -> None:
    """Develop QField plugins."""


def _fail(error: Exception) -> typer.Exit:
    typer.echo(error, err=True)
    return typer.Exit(1)


@app.command()
def start(  # noqa: PLR0913, PLR0917 one parameter per CLI option
    plugin_dir: PluginDir,
    name: Name = None,
    project: Annotated[
        Path | None,
        typer.Option(
            exists=True,
            dir_okay=False,
            resolve_path=True,
            help="QGIS project to open, its folder is copied into the profile.",
        ),
    ] = None,
    qfield_version: Annotated[
        str,
        typer.Option(
            envvar="QFIELD_VERSION",
            help="QField release, fetched with qfield-fetch, or latest.",
        ),
    ] = "latest",
    locale: Annotated[
        str | None,
        typer.Option(
            envvar="QFIELD_LOCALE",
            help="Language such as fi, empty for the system's. Stays in the profile.",
            show_default=False,
        ),
    ] = None,
    cache_dir: CacheDir = None,
    fresh: Annotated[  # noqa: FBT002 Typer flag
        bool,
        typer.Option(help="Delete the profile first: settings and project copy."),
    ] = False,
) -> None:
    """Start QField on a plugin, in a profile of its own.

    Your own QField is never touched. Plugin edits show after a restart, the
    profile keeps QField's settings and the project's data between starts.
    """
    name = name or plugin_dir.name
    cache = cache_dir.expanduser().resolve() if cache_dir else default_cache_dir()
    home = profile_dir(name, cache)
    try:
        app_run = appimage(qfield_version, cache)
        if fresh:
            shutil.rmtree(home, ignore_errors=True)
        run_project = seed_profile(home, plugin_dir, name, project, locale)
    except (PluginError, FetchError) as error:
        raise _fail(error) from error
    typer.echo(f"Profile {home}")
    raise typer.Exit(run_qfield(app_run, home, run_project))


@app.command("deploy")
def deploy(  # noqa: PLR0913 one parameter per CLI option
    plugin_dir: PluginDir,
    name: Name = None,
    plugins_dir: PluginsDir = None,
    conf: Conf = None,
    *,
    grant_permission: Annotated[
        bool,
        typer.Option(help="Grant the plugin's permission, QField asks otherwise."),
    ] = False,
    force: Force = False,
) -> None:
    """Copy a plugin into your QField and enable it. Close QField first.

    QField asks for the plugin's permission once, at its next start.
    """
    try:
        _check_closed(conf, force=force)
        target = deploy_plugin(
            plugin_dir,
            name or plugin_dir.name,
            plugins_dir.expanduser().absolute()
            if plugins_dir
            else default_plugins_dir(),
            conf.expanduser().absolute() if conf else default_conf(),
            grant=grant_permission,
        )
    except PluginError as error:
        raise _fail(error) from error
    typer.echo(f"Deployed {target}")


@app.command("clean")
def clean(
    name: Annotated[str, typer.Argument(help="Plugin uuid in QField.")],
    plugins_dir: PluginsDir = None,
    conf: Conf = None,
    *,
    force: Force = False,
) -> None:
    """Remove a plugin from your QField and disable it. Close QField first."""
    try:
        _check_closed(conf, force=force)
    except PluginError as error:
        raise _fail(error) from error
    found = clean_plugin(
        name,
        plugins_dir.expanduser().absolute() if plugins_dir else default_plugins_dir(),
        conf.expanduser().absolute() if conf else default_conf(),
    )
    typer.echo("Removed" if found else "Nothing to remove")


@app.command("zip")
def zip_command(
    plugin_dir: PluginDir,
    output_dir: Annotated[
        Path, typer.Option("--output-dir", help="Folder of the zip.")
    ] = Path("dist"),
) -> None:
    """Zip a plugin for QField's "Install plugin from URL".

    The zip goes into ./dist of the current directory unless --output-dir says
    otherwise.
    """
    try:
        archive = zip_plugin(plugin_dir, output_dir.expanduser().absolute())
    except PluginError as error:
        raise _fail(error) from error
    typer.echo(f"Zipped {archive}")


@translations_app.command("add")
def translations_add(  # noqa: PLR0913, PLR0917 one parameter per CLI option
    plugin_dir: PluginDir,
    language: Annotated[str, typer.Argument(help="Language such as fi or pt_BR.")],
    i18n_dir: I18nDir = None,
    function_alias: FunctionAlias = None,
    source_language: SourceLanguage = None,
    no_obsolete: NoObsolete = None,
) -> None:
    """Start the translation of a plugin into a language."""
    try:
        settings = _settings(
            plugin_dir,
            i18n_dir=i18n_dir,
            function_alias=function_alias,
            source_language=source_language,
            no_obsolete=no_obsolete,
        )
        target = add_language(plugin_dir, language, settings)
    except PluginError as error:
        raise _fail(error) from error
    typer.echo(f"Created {target}")


@translations_app.command("update")
def translations_update(  # noqa: PLR0913, PLR0917 one parameter per CLI option
    plugin_dir: PluginDir,
    language: Annotated[
        list[str] | None,
        typer.Option("--language", help="Only this language, repeat for more."),
    ] = None,
    i18n_dir: I18nDir = None,
    function_alias: FunctionAlias = None,
    source_language: SourceLanguage = None,
    no_obsolete: NoObsolete = None,
) -> None:
    """Update the translation files with the plugin's current texts."""
    try:
        settings = _settings(
            plugin_dir,
            i18n_dir=i18n_dir,
            function_alias=function_alias,
            source_language=source_language,
            no_obsolete=no_obsolete,
            languages=language,
        )
        updated = update_translations(plugin_dir, settings)
        ignored = ignored_languages(i18n_dir_of(plugin_dir, settings), settings)
    except PluginError as error:
        raise _fail(error) from error
    for target in updated:
        typer.echo(f"Updated {target}")
    if ignored:
        typer.echo(f"Not in the language list: {', '.join(ignored)}", err=True)


@translations_app.command("release")
def translations_release(
    plugin_dir: PluginDir,
    language: Annotated[
        list[str] | None,
        typer.Option("--language", help="Only this language, repeat for more."),
    ] = None,
    i18n_dir: I18nDir = None,
) -> None:
    """Compile the translations into the .qm files QField loads."""
    try:
        settings = _settings(
            plugin_dir,
            i18n_dir=i18n_dir,
            function_alias=None,
            source_language=None,
            no_obsolete=None,
            languages=language,
        )
        compiled = release_translations(plugin_dir, settings)
    except PluginError as error:
        raise _fail(error) from error
    for target in compiled:
        typer.echo(f"Compiled {target}")
