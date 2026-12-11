# Configuration and compatibility

## Paths and settings

The default directory is `~/.dualcodex`. Set `DUALCODEX_HOME` to a dedicated absolute path to change it. Use the same path in every terminal that should share a selection. The path is associated with Codex's credentials. Moving a profile directory may require a fresh sign-in.

```sh
dualcodex config --interval 300 --stale-after 900
dualcodex config --codex /absolute/path/to/codex
dualcodex config --backup
```

The default watch interval is five minutes and the default cache age limit is fifteen minutes. The minimum interval is 60 seconds. A manual refresh has a short duplicate-request cooldown and obeys rate-limit backoff. Reset dates are in local time in the dashboard and UTC in JSON.

## Upgrade and rollback

Back up the database with `dualcodex config --backup` before moving from 1.0.0. The verified 2.x installer replaces the existing uv tool in place. Profile homes and checkpoint files retain their 1.0.0 formats. Existing profiles may require reconnecting with `dualcodex login NAME` if the live identity cannot be verified.

If you need to revert, close managed sessions and reinstall a trusted copy of the previous package into the same uv tool directory. The database format is unchanged, so a package rollback normally needs no database restore. Restore a database backup only when you also intend to revert selections or profile registration changes made after it. DualCodex 1.0.0 predates the current installer and checkpoint safeguards.

## Native configuration

New managed profiles start clean. Use `--template PATH` to review and optionally import the Boolean display settings `tui.animations` and `tui.show_tooltips`. The template review requires an interactive terminal. Configure hooks, permissions, MCP servers, plugins and custom providers individually inside the new profile, subject to workspace policy. Project instructions still resolve from the native working directory.

Existing profiles retain their settings. Profiles from older versions may contain customizations copied from another account. Review them locally before using the profile. Use the wrapper's `login` and `remove` commands to manage sign-in and sign-out.

## Compatibility

| Platform or interface | Support |
| --- | --- |
| macOS Apple Silicon | Target platform. Native verification used Codex CLI 0.174.0 on arm64. |
| Linux | POSIX implementation. Use an accessible OS keyring or explicitly select native file storage. Real account and terminal testing on Linux remain pending. |
| Windows | The Python wrapper uses POSIX execution, locks, and terminal APIs. Use a Linux install in WSL. |
| Older or newer Codex | Native flags are forwarded by the installed executable. App Server features depend on the methods and response shapes that version provides. `dualcodex doctor` reports the installed version. |

For the active account, the native `/statusline` command can display the built-in `five-hour-limit` and `weekly-limit` items. Their values come from the running Codex session. For both accounts, keep a DualCodex watch open in a separate terminal or pane. The native footer uses a fixed item list. [Native configuration reference](https://learn.chatgpt.com/docs/config-file/config-reference) · [Codex 0.174.0 status-line source](https://github.com/openai/codex/blob/rust-v0.174.0/codex-rs/tui/src/bottom_pane/status_line_setup.rs)
