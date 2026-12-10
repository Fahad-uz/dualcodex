# Configuration and compatibility

## Paths and settings

The default directory is `~/.dualcodex`. Set `DUALCODEX_HOME` to a dedicated absolute path to change it. Use the same path in every terminal that should share a selection. The path is associated with Codex's credentials. Moving a profile directory may require a fresh sign-in.

```sh
dualcodex config --interval 300 --stale-after 900
dualcodex config --codex /absolute/path/to/codex
dualcodex config --backup
```

The default watch interval is five minutes and the default cache age limit is fifteen minutes. The minimum interval is 60 seconds. A manual refresh has a short duplicate-request cooldown and obeys rate-limit backoff. Reset dates are in local time in the dashboard and UTC in JSON.

## Native configuration

New managed profiles take a one-time snapshot of recognized customization files from `~/.codex`. Supply `--template PATH` to copy from another trusted Codex home, or `--clean` to start with native defaults. The snapshot can include `config.toml`, named `*.config.toml` files, global AGENTS instructions, skills, prompts, rules, themes, hooks, agents, permissions, and local plugin caches. Project configuration and AGENTS instructions still resolve from the native working directory.

Each copy uses the registered auth backend and profile-local database and log paths. Recognized references to files within copied directories are rebased to the new home. Symlinked assets are skipped. Credentials, session databases, history, and marketplace login state are excluded. Reauthorize account-scoped connections and reinstall plugins as needed using Codex's native commands. Review copied TOML for inline MCP environment values or custom provider settings before using it across accounts.

Use `dualcodex accounts` to find the profile directory. Manage native config and integrations there, using `dualcodex start mcp ...`, `dualcodex start plugin ...`, and native TUI commands. Use wrapper `login` and `remove` for authentication changes so the wrapper can verify the identity and update related state.

## Compatibility

| Platform or interface | Support |
| --- | --- |
| macOS Apple Silicon | Target platform. Native verification used Codex CLI 0.174.0 on arm64. |
| Linux | POSIX implementation. Use an accessible OS keyring or explicitly select native file storage. Real account and terminal testing on Linux remain pending. |
| Windows | The Python wrapper uses POSIX execution, locks, and terminal APIs. Use a Linux install in WSL. |
| Older or newer Codex | Native flags are forwarded by the installed executable. App Server features depend on the methods and response shapes that version provides. `dualcodex doctor` reports the installed version. |

For the active account, the native `/statusline` command can display the built-in `five-hour-limit` and `weekly-limit` items. Their values come from the running Codex session. For both accounts, keep a DualCodex watch open in a separate terminal or pane. The native footer uses a fixed item list. [Native configuration reference](https://learn.chatgpt.com/docs/config-file/config-reference) · [Codex 0.174.0 status-line source](https://github.com/openai/codex/blob/rust-v0.174.0/codex-rs/tui/src/bottom_pane/status_line_setup.rs)
