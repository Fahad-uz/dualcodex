# Command reference

Use `dualcodex help` for the wrapper command list and `dualcodex help COMMAND` for a specific command. `dualcodex start --help` shows the native flags. If a native command shares a name with a wrapper command, use `dualcodex start NATIVE_COMMAND ...` to forward it.

| Command | Behavior |
| --- | --- |
| `dualcodex [ARGS]` | Launches official Codex for the selected account from the current directory. |
| `dualcodex start [ARGS]` | Forwards arguments exactly as entered, including `--`, model and sandbox options, images, and native subcommands. |
| `dualcodex setup [NAME]` | Registers the first account. The default name is Main. Run `switch` to select it after sign-in. |
| `dualcodex add [NAME]` | Registers another account. Omit the name for an interactive prompt. Supports `--device-auth`, `--credentials file`, and one of `--template CODEX_HOME` or `--clean`. Setup supports the same options. |
| `dualcodex login NAME` | Reconnects a profile to its registered ChatGPT identity. `--verify` checks a completed OAuth flow without repeating it. |
| `dualcodex accounts [--all] [--json]` | Lists accounts and the selection. `--all` includes retired profiles and the paths to their retained homes. |
| `dualcodex switch NAME` | Records the selected profile for future launches. Account names are case-insensitive. |
| `dualcodex rename NAME NEW` | Changes the label and keeps its selection, history, and credentials tied to the same profile. |
| `dualcodex remove NAME` | Confirms removal, signs out using native Codex, and retains the home for recovery. Use `--yes` for scripts. Use `--clear-active` to explicitly clear the selection when removing the active account. |
| `dualcodex status [--json]` | Shows the selection, profile state, and configuration location. |
| `dualcodex usage [--refresh] [--watch]` | Shows cached usage by default. Supports `--interval SECONDS`, `--plain`, and `--json`. Watch with JSON produces one JSON record per sample. In the interactive dashboard, use the arrows or `j` and `k` to scroll, `r` to refresh, and `q` to quit. |
| `dualcodex sessions` | Lists authorized sessions in the selected home. Supports `--cwd DIR`, `--archived`, `--all-sources`, `--limit N`, `--cursor CURSOR`, and `--json`. |
| `dualcodex resume [ARGS]` | Verifies the registered account and runs native `codex resume`. Use the picker, an explicit session UUID, or native options such as `--last`, `--all`, and `--include-non-interactive`. |
| `dualcodex checkpoint [save] [OPTIONS]` | Creates a private checkpoint at `--output FILE` or in the default checkpoint directory. |
| `dualcodex checkpoint show FILE` | Displays the saved working directory and contents locally. |
| `dualcodex start --checkpoint FILE --cd DIR [--open]` | Verifies the selected account and displays user-authored notes locally for a directory you choose. In a terminal, `--open` asks for confirmation, rechecks the account, and opens an empty native session. |
| `dualcodex doctor [--json]` | Reports native version, local authentication, and profile configuration. |
| `dualcodex config` | Shows settings. Supports `--codex PATH`, `--reset-codex`, `--interval SECONDS`, `--stale-after SECONDS`, `--backup [FILE]`, and `--json`. |
| `dualcodex update SOURCE` | Backs up the database and reinstalls from trusted local source or a wheel. Wheels require `--sha256 DIGEST` from a verified release. |

## Checkpoint options

- `--notes FILE` adds user-authored text. A JSON notes file accepts string values under `objective`, `context`, `progress`, `decisions`, `pending_tasks`, `known_errors`, and `next_steps`.
- `--session UUID` optionally records native session metadata. `--turns N` includes text from up to ten of its most recent turns. Scripts can use the UUID from `sessions --json`. Use `--archived` to look up an archived session.
- `--cwd DIR` sets the captured working directory. The default is the native session directory when known, otherwise the current directory. If it is a Git checkout, a bounded list of modified and untracked paths is captured automatically.
- `--include-instructions` includes excerpts of project `AGENTS.md` or `AGENTS.override.md` along the directory path from the Git root.
- `--from-native CODEX_HOME` reads an authorized session from an existing standalone Codex home for an explicit handover. Use it while the source profile is idle. The native session and its files stay with that home.
