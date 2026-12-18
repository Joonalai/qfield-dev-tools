# qfield-plugin-dev-tools

Run, package and install QField plugins while you develop them.

You write a QField plugin as a folder with a `main.qml` (and optionally a
`metadata.txt`, QML and JS files). QField has no development mode and no official
tooling; its [plugin docs](https://api.qfield.org/) only say to test on desktop first.
`qfield-plugin` fills that gap: it runs a real QField on your plugin, in a profile of its
own, and packages it.

## Install

```bash
uv tool install qfield-plugin-dev-tools      # or: pip install qfield-plugin-dev-tools
```

Linux x64 only, QField is the stock AppImage fetched with
[qfield-fetch](https://github.com/Joonalai/qfield-dev-tools/tree/main/components/qfield-fetch)
and needs a display.

## Run your plugin

```bash
qfield-plugin start ./my-plugin
qfield-plugin start ./my-plugin --project ./project/project.qgz
```

This downloads QField once, starts it with the plugin enabled and prints QField's
output, so `console.log` shows in your terminal. Ctrl-C stops it. Your own QField, its
settings and plugins are never touched.

- **Edit, restart, look.** Plugin files are copied in on every start. QField does not
  reload plugin files reliably (imported `.js` files stay cached), so restart instead of
  using a reloader.
- **The profile is kept** between starts: QField's settings,
  the copy of your project's folder and the edits made to its data. The original project
  is never changed. `--fresh` starts over.
- **QField version:** `--qfield-version 4.2.9` or `QFIELD_VERSION`, `latest` by default.
  Use the version your users have.
- **Language:** `--locale fi` or `QFIELD_LOCALE` sets QField's language, which also picks
  the plugin's translation file. It stays in the profile until changed, an empty value
  restores your system's.

## Test it

Running it by hand does not replace tests:

- [pytest-qfield](https://github.com/Joonalai/qfield-dev-tools/tree/main/components/pytest-qfield) tests the plugin's QML and JS
  quickly, with stubs of QField's API, no QField needed.
- [pytest-qfield-e2e](https://github.com/Joonalai/qfield-dev-tools/tree/main/components/pytest-qfield-e2e) tests it in a real
  QField with taps, forms, positioning and a local QFieldCloud.

## Translate it

```bash
qfield-plugin translations add ./my-plugin fi      # i18n/main_fi.ts, from your qsTr texts
qfield-plugin translations update ./my-plugin      # after you change texts, all languages
qfield-plugin translations release ./my-plugin     # main_fi.qm next to main.qml
qfield-plugin start ./my-plugin --locale fi        # see it in QField
```

Write the texts in QML and JS with `qsTr("...")` (or `qsTranslate`), the context is the
file name. Translate `i18n/main_<language>.ts` in Qt Linguist or by hand. QField loads
`main_<language>.qm` from the folder of `main.qml` for the language it runs in, and falls
back from `fi_FI` to `fi`. Only the `.qm` files ship, the `i18n` folder and `.ts` files stay
out of the zip and of `deploy`.

- Without configuration the languages are the `main_<language>.ts` files that exist, in
  `<plugin folder>/i18n`, and every `.qml` and `.js` file of the plugin is searched.
  For anything else, set it once in the `pyproject.toml` at or above the plugin, as
  `qgis-plugin-dev-tools` does. Paths are relative to that file, and options on the
  command line win:

  ```toml
  [tool.qfield_plugin_dev_tools]
  translation_language_codes = ["en", "fi", "sv"]       # --language
  translation_i18n_path = "i18n"                        # --i18n-dir
  translation_search_paths = ["plugin/main.qml", "plugin/components", "plugin/js"]
  translation_function_aliases = ["qsTranslate+=tr"]    # --function-alias
  translation_source_language = "en"                    # --source-language
  translation_no_obsolete = true                        # --no-obsolete / --keep-obsolete
  ```

- A plugin that calls `tr("Context", "Text")` needs the alias `qsTranslate+=tr`, because
  lupdate does not know `tr`. `update` refuses to write a file that has translations
  when lupdate finds no texts at all, which is what a missing alias looks like.
- The source language's file only holds the plural forms of `%n` texts (lupdate
  `-pluralonly`), the other texts are their own translation.
- A language in the list without a `.ts` file gets one with `update`. A `.ts` file that is
  not in the list is left alone and named.
- It needs Qt 6's `lupdate` and `lrelease` (Debian `qt6-l10n-tools`, Fedora `qt6-linguist`,
  Arch `qt6-tools`). They are found in `QT6_BIN`, on `PATH` and in the usual Qt folders, and
  a Qt 5 `lupdate` is skipped.
- The locations in the `.ts` files are relative, so they are the same on every machine.
- This is for app plugins with a `main.qml`. QField names the translation of a project
  plugin differently.

## Package it

```bash
qfield-plugin zip ./my-plugin       # ./dist/my-plugin[-v<version>].zip
```

The zip follows QField's rules: `main.qml` at the root, named after the folder.
`-v<version>` comes from `metadata.txt`, which QField strips on install. The zip goes into
`dist` of the current directory, `--output-dir` changes that. Hidden files, caches, `dist` and
translation sources stay out. Install it in QField with "Install plugin from URL".

## Put it into the QField you use every day

```bash
qfield-plugin deploy ./my-plugin    # close QField first
qfield-plugin clean my-plugin
```

`deploy` copies the plugin into QField's plugins folder and enables it in `QField.conf`,
leaving the rest of that file as it is. It copies instead of linking, because QField's
uninstall deletes the files of a plugin folder, through a link it would delete your
sources. The plugin's name in QField is the folder name, `--name` changes it.

- QField writes its settings back when it exits, which would undo the change, so `deploy`
  and `clean` refuse while your QField runs. `--force` skips the check. It looks only at
  QField processes on your own profile, so a `start` session does not block it. The
  check is skipped when you give your own `--conf`.
- `deploy` does not grant the plugin's permission. QField asks once, at its next start,
  and remembers the answer. `--grant-permission` writes the grant for you, for scripts.
  `start` always grants it, its profile is throwaway.

| Option | Environment | Default |
| --- | --- | --- |
| `--plugins-dir` | `QFIELD_PLUGINS_DIR` | `~/Documents/QField Documents/QField/plugins` |
| `--conf` | `QFIELD_CONF` | `~/.config/OPENGIS.ch/QField.conf` |
| `--qfield-version` | `QFIELD_VERSION` | `latest` |
| `--locale` | `QFIELD_LOCALE` | the system's |
| `--cache-dir` | `QFIELD_FETCH_CACHE_DIR` | `~/.cache/qfield-fetch` |

## Inspiration

This tool is inspired by [qgis-plugin-dev-tools](https://github.com/nlsfi/qgis-plugin-dev-tools)
from the National Land Survey of Finland, which does the same job for QGIS plugins:
a separate development profile, a `--locale` option, and translations configured in the
`pyproject.toml`. It is worth a look if you write QGIS plugins too. No code is taken from it.
