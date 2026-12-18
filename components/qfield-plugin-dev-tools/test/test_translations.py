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

from qfield_plugin_dev_tools import cli, translations
from qfield_plugin_dev_tools.plugins import deploy_plugin, zip_plugin
from qfield_plugin_dev_tools.translations import (
    TranslationError,
    TranslationSettings,
    add_language,
    find_qt_tool,
    languages,
    load_settings,
    release_translations,
    update_translations,
)

TOOL = """#!/bin/sh
if [ "$1" = "-version" ]; then echo "{name} version {version}"; exit 0; fi
echo "{name} $@" >> "$(dirname "$0")/calls.txt"
while [ $# -gt 0 ]; do
  case "$1" in -ts|-qm) touch "$2";; esac
  shift
done
"""


def _tool(folder: Path, name: str, version: str = "6.8.0") -> Path:
    folder.mkdir(exist_ok=True)
    tool = folder / name
    tool.write_text(TOOL.format(name=name, version=version))
    tool.chmod(0o755)
    return tool


@pytest.fixture
def qt_bin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "qt6"
    _tool(folder, "lupdate")
    _tool(folder, "lrelease")
    monkeypatch.setenv("QT6_BIN", str(folder))
    return folder


@pytest.fixture
def plugin(tmp_path: Path) -> Path:
    source = tmp_path / "myplugin"
    (source / "components").mkdir(parents=True)
    (source / "main.qml").write_text('import QtQuick\nText { text: qsTr("Hello") }\n')
    (source / "components" / "Box.qml").write_text(
        'Item { property string a: qsTr("Box") }'
    )
    (source / "js").mkdir()
    (source / "js" / "util.js").write_text('var a = qsTr("Js");')
    (source / "README.md").write_text("not a source")
    return source


def _calls(qt_bin: Path) -> list[str]:
    return (qt_bin / "calls.txt").read_text().splitlines()


def test_a_qt_6_tool_is_found_through_the_environment(qt_bin: Path) -> None:
    assert find_qt_tool("lupdate") == qt_bin / "lupdate"


def test_a_qt_5_tool_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _tool(tmp_path / "qt5", "lupdate", version="5.15.2")
    monkeypatch.setenv("QT6_BIN", str(tmp_path / "qt5"))
    monkeypatch.setattr(translations.shutil, "which", lambda _name: None)
    monkeypatch.setattr(translations, "TOOL_DIRS", ())

    with pytest.raises(TranslationError, match=r"No Qt 6 lupdate.*QT6_BIN"):
        find_qt_tool("lupdate")


def test_add_runs_lupdate_on_the_qml_and_js_files_only(
    plugin: Path, qt_bin: Path
) -> None:
    target = add_language(plugin, "fi")

    assert target == plugin / "i18n" / "main_fi.ts"
    (call,) = _calls(qt_bin)
    assert call.startswith("lupdate ")
    for source in ("main.qml", "components/Box.qml", "js/util.js"):
        assert str(plugin / source) in call
    assert "README.md" not in call
    assert f"-ts {target}" in call
    assert "-target-language fi" in call
    assert "-locations relative" in call


def test_add_leaves_out_what_the_zip_leaves_out(plugin: Path, qt_bin: Path) -> None:
    (plugin / ".hidden").mkdir()
    (plugin / ".hidden" / "x.qml").write_text("Item {}")
    (plugin / "dist").mkdir()
    (plugin / "dist" / "y.qml").write_text("Item {}")

    add_language(plugin, "fi")

    assert ".hidden" not in _calls(qt_bin)[0]
    assert "dist" not in _calls(qt_bin)[0]


@pytest.mark.parametrize("language", ["FI", "fi-FI", "f", "fi_fi", ""])
@pytest.mark.usefixtures("qt_bin")
def test_add_rejects_something_that_is_not_a_language(
    plugin: Path, language: str
) -> None:
    with pytest.raises(TranslationError, match="Not a language"):
        add_language(plugin, language)


@pytest.mark.usefixtures("qt_bin")
def test_add_does_not_overwrite_a_translation(plugin: Path) -> None:
    add_language(plugin, "pt_BR")

    with pytest.raises(TranslationError, match="exists, use update"):
        add_language(plugin, "pt_BR")


def test_update_takes_the_languages_from_the_ts_files(
    plugin: Path, qt_bin: Path
) -> None:
    add_language(plugin, "fi")
    add_language(plugin, "sv")
    (qt_bin / "calls.txt").unlink()

    updated = update_translations(plugin)

    assert [path.name for path in updated] == ["main_fi.ts", "main_sv.ts"]
    assert len(_calls(qt_bin)) == 2
    assert languages(plugin / "i18n") == ["fi", "sv"]


@pytest.mark.usefixtures("qt_bin")
def test_update_and_release_say_when_there_is_nothing_to_translate(
    plugin: Path,
) -> None:
    with pytest.raises(TranslationError, match="translations add"):
        update_translations(plugin)
    with pytest.raises(TranslationError, match="translations add"):
        release_translations(plugin)


@pytest.mark.usefixtures("qt_bin")
def test_release_compiles_next_to_main_qml_where_qfield_loads_it(plugin: Path) -> None:
    add_language(plugin, "fi")
    add_language(plugin, "pt_BR")

    compiled = release_translations(plugin)

    assert compiled == [plugin / "main_fi.qm", plugin / "main_pt_BR.qm"]
    assert all(path.exists() for path in compiled)


def test_a_failing_tool_reports_its_error(plugin: Path, qt_bin: Path) -> None:
    (qt_bin / "lupdate").write_text(
        '#!/bin/sh\n[ "$1" = "-version" ] && { echo "lupdate version 6.8.0"; exit 0; }\n'
        "echo boom >&2; exit 1\n"
    )

    with pytest.raises(TranslationError, match="lupdate failed:\nboom"):
        add_language(plugin, "fi")


@pytest.mark.usefixtures("qt_bin")
def test_the_translation_sources_stay_out_of_the_zip_and_the_copy(
    plugin: Path, tmp_path: Path
) -> None:
    add_language(plugin, "fi")
    (plugin / "main_fi.qm").write_text("compiled")

    archive = zip_plugin(plugin, tmp_path / "dist")
    target = deploy_plugin(
        plugin, "myplugin", tmp_path / "plugins", tmp_path / "c.conf"
    )

    assert "main_fi.qm" in zipfile.ZipFile(archive).namelist()
    assert not any(n.startswith("i18n") for n in zipfile.ZipFile(archive).namelist())
    assert (target / "main_fi.qm").exists()
    assert not (target / "i18n").exists()


@pytest.mark.usefixtures("qt_bin")
def test_cli_adds_updates_and_releases(plugin: Path) -> None:
    runner = CliRunner()

    added = runner.invoke(cli.app, ["translations", "add", str(plugin), "fi"])
    updated = runner.invoke(cli.app, ["translations", "update", str(plugin)])
    released = runner.invoke(cli.app, ["translations", "release", str(plugin)])

    assert added.exit_code == 0, added.output
    assert "Created" in added.output
    assert "Updated" in updated.output
    assert "main_fi.qm" in released.output
    assert (plugin / "main_fi.qm").exists()


@pytest.mark.usefixtures("qt_bin")
def test_cli_takes_another_i18n_folder(plugin: Path, tmp_path: Path) -> None:
    folder = tmp_path / "i18n"

    result = CliRunner().invoke(
        cli.app, ["translations", "add", str(plugin), "sv", "--i18n-dir", str(folder)]
    )

    assert result.exit_code == 0, result.output
    assert (folder / "main_sv.ts").exists()
    assert not (plugin / "i18n").exists()


def test_cli_reports_missing_tools_without_a_traceback(
    plugin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("QT6_BIN", "/nonexistent")
    monkeypatch.setattr(translations.shutil, "which", lambda _name: None)
    monkeypatch.setattr(translations, "TOOL_DIRS", ())

    result = CliRunner().invoke(cli.app, ["translations", "add", str(plugin), "fi"])

    assert result.exit_code == 1
    assert "No Qt 6 lupdate" in result.output


def _real_tools() -> bool:
    try:
        find_qt_tool("lupdate")
        find_qt_tool("lrelease")
    except TranslationError:
        return False
    return True


@pytest.mark.skipif(not _real_tools(), reason="Qt 6 lupdate and lrelease not installed")
def test_real_qt_tools_make_a_ts_and_a_qm_with_the_translation(
    plugin: Path,
) -> None:
    ts = add_language(plugin, "fi")
    text = ts.read_text()
    assert 'language="fi"' in text
    assert "<source>Hello</source>" in text
    assert "<source>Box</source>" in text
    assert "<source>Js</source>" in text
    assert str(plugin) not in text
    ts.write_text(
        text.replace(
            '<source>Hello</source>\n        <translation type="unfinished"></translation>',
            "<source>Hello</source>\n        <translation>Moi</translation>",
        )
    )

    (qm,) = release_translations(plugin)

    assert qm == plugin / "main_fi.qm"
    assert qm.stat().st_size > 0
    assert update_translations(plugin) == [ts]
    assert "<translation>Moi</translation>" in ts.read_text()


CONFIG = """
[tool.qfield_plugin_dev_tools]
translation_language_codes = ["en", "fi"]
translation_i18n_path = "i18n"
translation_search_paths = ["plugin/main.qml", "plugin/js"]
translation_function_aliases = ["qsTranslate+=tr"]
translation_source_language = "en"
translation_no_obsolete = true
"""


def _project(tmp_path: Path, config: str = CONFIG) -> Path:
    plugin = tmp_path / "repo" / "plugin"
    (plugin / "js").mkdir(parents=True)
    (plugin / "components").mkdir()
    (plugin / "main.qml").write_text('Item { property string a: tr("Ctx", "Text") }')
    (plugin / "js" / "a.js").write_text('var a = tr("Ctx", "Js");')
    (plugin / "components" / "B.qml").write_text('Item { x: tr("Ctx", "Left out") }')
    (tmp_path / "repo" / "pyproject.toml").write_text(config)
    return plugin


def test_settings_come_from_the_pyproject_above_the_plugin(tmp_path: Path) -> None:
    plugin = _project(tmp_path)
    repo = tmp_path / "repo"

    settings = load_settings(plugin)

    assert settings.languages == ("en", "fi")
    assert settings.i18n_dir == repo / "i18n"
    assert settings.search_paths == (repo / "plugin/main.qml", repo / "plugin/js")
    assert settings.function_aliases == ("qsTranslate+=tr",)
    assert settings.source_language == "en"
    assert settings.no_obsolete


def test_no_pyproject_means_defaults(tmp_path: Path) -> None:
    assert load_settings(tmp_path) == TranslationSettings()


@pytest.mark.parametrize(
    ("config", "message"),
    [
        ("[tool.qfield_plugin_dev_tools]\nlanguages = []", "Unknown keys.*languages"),
        (
            '[tool.qfield_plugin_dev_tools]\ntranslation_language_codes = ["FI"]',
            "Not a language",
        ),
        (
            '[tool.qfield_plugin_dev_tools]\ntranslation_function_aliases = ["x"]',
            "Not a function alias",
        ),
        (
            '[tool.qfield_plugin_dev_tools]\ntranslation_language_codes = "fi"',
            "list of strings",
        ),
    ],
)
def test_a_wrong_config_is_reported(tmp_path: Path, config: str, message: str) -> None:
    plugin = _project(tmp_path, config)

    with pytest.raises(TranslationError, match=message):
        load_settings(plugin)


def test_lupdate_gets_the_configured_arguments(tmp_path: Path, qt_bin: Path) -> None:
    plugin = _project(tmp_path)

    update_translations(plugin, load_settings(plugin))

    en, fi = _calls(qt_bin)
    assert "-pluralonly" in en
    assert "-pluralonly" not in fi
    for call in (en, fi):
        assert "-tr-function-alias qsTranslate+=tr" in call
        assert "-no-obsolete" in call
        assert "-source-language en" in call
        assert "B.qml" not in call
        assert "a.js" in call
    assert (tmp_path / "repo" / "i18n" / "main_fi.ts").exists()


def test_the_language_list_wins_over_the_ts_files_found(
    tmp_path: Path, qt_bin: Path
) -> None:
    plugin = _project(tmp_path)
    (tmp_path / "repo" / "i18n").mkdir()
    (tmp_path / "repo" / "i18n" / "main_sv.ts").write_text("<TS/>")

    updated = update_translations(plugin, load_settings(plugin))

    assert [path.name for path in updated] == ["main_en.ts", "main_fi.ts"]
    assert len(_calls(qt_bin)) == 2


def test_the_command_line_wins_over_the_config(tmp_path: Path, qt_bin: Path) -> None:
    plugin = _project(tmp_path)

    result = CliRunner().invoke(
        cli.app,
        ["translations", "update", str(plugin), "--language", "fi", "--keep-obsolete"],
    )

    assert result.exit_code == 0, result.output
    (call,) = _calls(qt_bin)
    assert "main_fi.ts" in call
    assert "-no-obsolete" not in call


@pytest.mark.usefixtures("qt_bin")
def test_the_cli_names_the_ts_files_the_list_leaves_out(tmp_path: Path) -> None:
    plugin = _project(tmp_path)
    (tmp_path / "repo" / "i18n").mkdir()
    (tmp_path / "repo" / "i18n" / "main_sv.ts").write_text("<TS/>")

    result = CliRunner().invoke(cli.app, ["translations", "update", str(plugin)])

    assert "Not in the language list: sv" in result.output


def test_an_empty_extraction_does_not_replace_translations(
    tmp_path: Path, qt_bin: Path
) -> None:
    plugin = _project(tmp_path)
    ts = tmp_path / "repo" / "i18n" / "main_fi.ts"
    ts.parent.mkdir()
    original = (
        "<TS><context><name>Ctx</name><message><source>Text</source>"
        "<translation>Teksti</translation></message></context></TS>"
    )
    ts.write_text(original)
    # a lupdate that wipes the file, as one without the alias does
    (qt_bin / "lupdate").write_text(
        '#!/bin/sh\n[ "$1" = "-version" ] && { echo "lupdate version 6.8"; exit 0; }\n'
        f'echo "<TS></TS>" > {ts}\n'
    )

    with pytest.raises(TranslationError, match="would all be lost"):
        update_translations(
            plugin, TranslationSettings(languages=("fi",), i18n_dir=ts.parent)
        )

    assert ts.read_text() == original


@pytest.mark.skipif(not _real_tools(), reason="Qt 6 lupdate and lrelease not installed")
def test_real_lupdate_keeps_translations_with_the_alias_and_refuses_without(
    tmp_path: Path,
) -> None:
    plugin = _project(tmp_path)
    settings = load_settings(plugin)
    update_translations(plugin, settings)
    fi = tmp_path / "repo" / "i18n" / "main_fi.ts"
    fi.write_text(
        fi.read_text().replace(
            '<translation type="unfinished"></translation>',
            "<translation>Teksti</translation>",
        )
    )
    before = fi.read_text()

    update_translations(plugin, settings)

    assert fi.read_text() == before
    assert 'type="vanished"' not in fi.read_text()
    without_alias = TranslationSettings(
        languages=("fi",),
        search_paths=settings.search_paths,
        i18n_dir=settings.i18n_dir,
    )
    with pytest.raises(TranslationError, match="would all be lost"):
        update_translations(plugin, without_alias)
    assert fi.read_text() == before


@pytest.mark.skipif(not _real_tools(), reason="Qt 6 lupdate and lrelease not installed")
def test_real_source_language_file_only_holds_plural_forms(tmp_path: Path) -> None:
    plugin = _project(tmp_path)
    (plugin / "main.qml").write_text(
        'Item { a: tr("Ctx", "Plain"); b: tr("Ctx", "%n item(s)", "", n) }'
    )

    update_translations(plugin, load_settings(plugin))

    en = (tmp_path / "repo" / "i18n" / "main_en.ts").read_text()
    assert "%n item(s)" in en
    assert "<source>Plain</source>" not in en
