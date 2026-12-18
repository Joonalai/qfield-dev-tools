# qfield-dev-tools

Tools for developing and testing [QField](https://github.com/opengisch/QField) and its plugins.

## Where to start

| I want to | Use |
| --- | --- |
| run my QField plugin while I write it, and package it | [qfield-plugin-dev-tools](components/qfield-plugin-dev-tools/README.md), the `qfield-plugin` command |
| unit test a plugin's QML and JS, fast | [pytest-qfield](components/pytest-qfield/README.md) |
| test a plugin in a real QField, with a local QFieldCloud | [pytest-qfield-e2e](components/pytest-qfield-e2e/README.md) |
| let an AI agent use a real QField | [qfield-mcp](components/qfield-mcp/README.md) |

## Components

| Component | What it does | PyPI |
| --- | --- | --- |
| [qfield-fetch](components/qfield-fetch/README.md) | downloads QField AppImages and QField and QFieldCloud sources into one cache | [![PyPI](https://img.shields.io/pypi/v/qfield-fetch)](https://pypi.org/project/qfield-fetch) |
| [pytest-qfield](components/pytest-qfield/README.md) | a pytest plugin for testing QField QML plugins | [![PyPI](https://img.shields.io/pypi/v/pytest-qfield)](https://pypi.org/project/pytest-qfield) |
| [qfield-plugin-dev-tools](components/qfield-plugin-dev-tools/README.md) | runs QField on a plugin you are developing, packages it and installs it | [![PyPI](https://img.shields.io/pypi/v/qfield-plugin-dev-tools)](https://pypi.org/project/qfield-plugin-dev-tools) |
| [qfield-driver](components/qfield-driver/README.md) | drives a real QField app from Python, with a local QFieldCloud | [![PyPI](https://img.shields.io/pypi/v/qfield-driver)](https://pypi.org/project/qfield-driver) |
| [pytest-qfield-e2e](components/pytest-qfield-e2e/README.md) | pytest fixtures for QField plugin and end-to-end tests against a real QField app | [![PyPI](https://img.shields.io/pypi/v/pytest-qfield-e2e)](https://pypi.org/project/pytest-qfield-e2e) |
| [qfield-mcp](components/qfield-mcp/README.md) | an MCP server that lets agents drive a real QField app | [![PyPI](https://img.shields.io/pypi/v/qfield-mcp)](https://pypi.org/project/qfield-mcp) |

## Development

See [DEVELOPMENT.md](DEVELOPMENT.md) for setup, tests, hooks, commits and releases.
