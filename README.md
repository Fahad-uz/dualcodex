# DualCodex

DualCodex keeps separately authorized sign-ins in different local Codex homes and remembers the profile you select. It uses the official Codex CLI for sign-in and sessions. This is an independent project with no affiliation with OpenAI.

Use only accounts you own or are authorized to use. Keep work and personal data within their permitted workspaces. Each account retains its own subscription and limits. Switching accounts to circumvent usage limits, access restrictions, or subscription rules is prohibited.

## Install

On macOS or Linux, install [Codex CLI](https://learn.chatgpt.com/docs/codex/cli), Python 3.11 or newer, and a trusted stable [uv](https://docs.astral.sh/uv/getting-started/installation/) release at version **0.13.4 or newer**. From a trusted checkout run:

```sh
./install.sh
dualcodex doctor
```

If the command is outside your PATH, add the directory printed by `uv tool dir --bin`. The installer leaves shell startup files alone.

The uv package and command are both named `dualcodex`. To upgrade an existing DualCodex 1.0.0 uv installation, back up your state with `dualcodex config --backup` and run this checkout's installer. Your local state stays in `~/.dualcodex` or the directory you chose with `DUALCODEX_HOME`. See [upgrade and rollback](docs/configuration.md#upgrade-and-rollback).

### Install or update from a wheel

Obtain the wheel and its SHA-256 digest independently from a maintainer-controlled release. Verify the release tag or provenance before trusting the digest. A digest taken from the same untrusted download provides no proof of origin. From a trusted source checkout, use:

```sh
./install.sh --sha256 "$VERIFIED_WHEEL_SHA256" /path/to/dualcodex-2.0.0-py3-none-any.whl
```

For updates, run `dualcodex update --sha256 "$VERIFIED_WHEEL_SHA256" /path/to/wheel.whl`. You can also update from a trusted source checkout at a verified Git revision. The updater takes a local database backup before the install. Source builds use hash-pinned build dependencies. Wheel installation runs offline and the app has no third-party runtime dependencies. See [the security guide](docs/security.md) for the release build procedure.

## Connect accounts and start Codex

```sh
dualcodex setup Main
dualcodex add Work
dualcodex switch Main
dualcodex
```

Each profile starts with clean configuration. The wrapper uses Codex's browser sign-in and verifies the account before launching a managed session. Add `--device-auth` for an authorized remote terminal. Linux users without an available credential store can select `--credentials file`. To copy the supported display preferences from a trusted home, run setup with `--template DIR` and review the preview.

The selected account persists across terminal sessions. In-progress sessions keep the profile with which they started.

### Check usage

```sh
dualcodex usage --refresh
dualcodex usage --watch
dualcodex usage --json
```

The dashboard reads [Codex App Server rate limits](https://learn.chatgpt.com/docs/app-server#6-rate-limits-chatgpt) for each idle profile. Busy profiles retain their cached values. Unavailable and stale results are labeled.

### Resume or review a project checkpoint

```sh
dualcodex sessions
dualcodex resume --last
dualcodex checkpoint save --notes ./handover.md --output /private/path/checkpoint.json
dualcodex checkpoint show /private/path/checkpoint.json
dualcodex start --checkpoint /private/path/checkpoint.json --cd /path/to/project
dualcodex start --checkpoint /private/path/checkpoint.json --cd /path/to/project --open
```

`checkpoint show` inspects the full local file. The `start --checkpoint` review checks the selected profile's account and shows the project name and user-authored notes locally for the directory you choose. Scripts can use that review command for local output. Use `--open` in a terminal to confirm an empty native session after review. Verify its workspace in native Codex before entering an authorized summary. Automatic submission and the legacy `--approve` flag are unavailable. Keep managed-workspace transcripts in their approved environment.

Native resume uses the selected profile. Existing standalone Codex history remains available through `codex resume`.

## Uninstall

Run `./uninstall.sh` to remove the wrapper. Use `dualcodex remove NAME` beforehand if you want to sign out a managed profile. Profile history and local state stay on disk.

- [Command reference](docs/commands.md)
- [Configuration and compatibility](docs/configuration.md)
- [Architecture](docs/architecture.md)
- [Security and privacy](docs/security.md)
- [Troubleshooting and limitations](docs/troubleshooting.md)
- [Verification](docs/verification.md)

## Development

```sh
uv venv
uv pip install --build-constraints src/dualcodex/build-constraints.txt --require-build-hashes -e .
.venv/bin/python -m unittest discover -s tests -v
DUALCODEX_NATIVE_TESTS=1 DUALCODEX_PACKAGE_TESTS=1 .venv/bin/python -m unittest discover -s tests -v
uv build --build-constraints src/dualcodex/build-constraints.txt --require-hashes
```

[MIT license](LICENSE)
