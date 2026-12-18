# CLAUDE.md: qfield-plugin-dev-tools

Component-specific guidance for `qfield-plugin-dev-tools`. Workspace-wide conventions are in the root `CLAUDE.md`.

## Plugin tools

The `qfield-plugin` command runs a plugin in a real QField, zips it and installs it. It depends on `qfield-fetch` only and must stay light: never import `qfield-driver`, Xlib, pytest, PyQt or qgis. `qfield-driver` depends on this component for `profile.py`, the facts about how a QField profile stores plugins.

```bash
QT_QPA_PLATFORM=offscreen uv run --package qfield-plugin-dev-tools pytest components/qfield-plugin-dev-tools/test
```

Gotchas, checked in the QField 4.2.9 source:

- Copy plugins, never symlink them. `PluginManager::uninstall` runs `QDir::removeRecursively` on the plugin folder, through a symlink it deletes the sources.
- The plugin uuid is the plugin folder name. The `QField.conf` key is the plugin's absolute path with `/` replaced by `_` (and spaces by `%20`), taken before symlinks resolve. It lives in the `[qfield]` group.
- `QField.conf` is edited line by line, only the plugin's own lines. QField writes more than an ini parser keeps. QField rewrites the file when it exits, so edit it while QField is closed.
- Without `permissionGranted`, `PluginManager::loadPlugin` asks the user once and remembers the answer per path. `deploy` into the user's own profile leaves that to QField, `start` grants it in its throwaway profile, and the driver's test profile too.
- `deploy` and `clean` refuse while a `qfield` process runs on the user's own `HOME`, found in `/proc`, never by killing it. A QField on another `HOME` (a `start` profile, a test app) cannot overwrite the user's `QField.conf`.
- QField does not reload plugin files reliably: `loadPlugin` bypasses the QML cache for `main.qml` only, imported `.js` files stay cached. Restart instead, and do not build a reload feature on the third party reloader plugin.
- `start` isolates `HOME` and the XDG dirs, QField then finds its Documents folder under the profile. The language is the `customLanguage` key in `[General]`, QField reads it at start and sets the default locale from it.
- The first run intro key is spelled `showDashboardGuide`, the spelling QField 4.2.9 reads, see `qfield-driver`'s `seed_profile`. Do not "fix" it.
- The AppImage has only the `xcb` Qt platform, `QT_QPA_PLATFORM=offscreen` does not start it. Tests of `start` use a fake QField script. To try the real one without a window, run it on an Xvfb.
- Never stop QField by name, the developer often has it open. `start` stops only the process group it started.
