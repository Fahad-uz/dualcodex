# DualCodex

DualCodex gives each ChatGPT account its own Codex home and remembers which one you selected. It then hands your terminal to the official Codex CLI. Use a second terminal for usage monitoring or account management while Codex runs.

## Install

On macOS or Linux, install the [official Codex CLI](https://learn.chatgpt.com/docs/codex/cli) and [uv](https://docs.astral.sh/uv/getting-started/installation/). Run the installer from the project directory.

```sh
./install.sh
dualcodex doctor
```

The installer needs Python 3.11 or newer. uv can provision it. If `dualcodex` is outside your PATH, add the directory printed by `uv tool dir --bin` to your PATH. The script leaves shell startup files alone. To install from a release wheel, run `./install.sh /path/to/dualcodex-1.0.0-py3-none-any.whl`.

## Connect accounts and start Codex

```sh
dualcodex setup Main
dualcodex add Secondary
dualcodex switch Main
dualcodex
```

Each account opens Codex's official browser sign-in. Select the matching ChatGPT identity on the sign-in page. For a remote terminal, add `--device-auth`. On Linux without an available credential store, use `--credentials file` at account creation. Read the [security guide](docs/security.md) for storage details.

A switch persists across terminal sessions and restarts. The new selection applies to subsequent launches. In-progress sessions retain the profile they started with.

### Check usage

```sh
dualcodex usage --refresh
dualcodex usage --watch
dualcodex usage --json
```

Run a refresh before starting a long coding session to populate its cache. The dashboard reads ChatGPT rate limits through Codex App Server and displays a separate snapshot for each account. If a profile is in use, its cached values stay visible while idle profiles refresh. Missing figures appear as unavailable. Expired or failed reads show the last successful figures as stale when a snapshot exists. [Codex App Server documentation](https://learn.chatgpt.com/docs/app-server#6-rate-limits-chatgpt)

### Resume or hand over a project

```sh
dualcodex sessions
dualcodex resume --last
dualcodex resume SESSION_UUID
dualcodex start -C /path/to/project -m MODEL
```

To hand over work, save and review a checkpoint. Switch to the destination account before starting a new session.

```sh
dualcodex checkpoint save --notes ./handover.md --output /path/to/checkpoint.json
dualcodex checkpoint show /path/to/checkpoint.json
dualcodex switch Secondary
dualcodex start --checkpoint /path/to/checkpoint.json
```

The checkpoint import prompts before sending its contents to Codex. To include authorized conversation excerpts, add `--session SESSION_UUID --turns 3` when saving. Existing standalone Codex history stays in its original home and remains available through `codex resume`. [Command reference](docs/commands.md)

## Update or uninstall

Run `dualcodex update /path/to/updated/dualcodex-wheel.whl` with a trusted build, or pass the updated source directory. The update takes a local database backup before calling uv. Run `./uninstall.sh` to remove the CLI. If you also want to sign out and retire a profile, use `dualcodex remove` before uninstalling. Profile histories remain on disk.

- [Command reference](docs/commands.md)
- [Configuration and compatibility](docs/configuration.md)
- [Architecture](docs/architecture.md)
- [Security and privacy](docs/security.md)
- [Troubleshooting and limitations](docs/troubleshooting.md)
- [Verification](docs/verification.md)

## Development

```sh
uv venv
uv pip install -e .
.venv/bin/python -m unittest discover -s tests -v
DUALCODEX_NATIVE_TESTS=1 DUALCODEX_PACKAGE_TESTS=1 .venv/bin/python -m unittest discover -s tests -v
uv build
```
