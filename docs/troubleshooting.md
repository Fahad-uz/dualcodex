# Troubleshooting and known limitations

| Symptom | What to do |
| --- | --- |
| Codex executable unavailable | Install official Codex or point the wrapper to it with `terminal-profile-handoff config --codex PATH`. |
| Browser chose the other identity | Run `terminal-profile-handoff login NAME` and choose the registered identity during native sign-in. Device-code sign-in may make it easier to choose another browser profile. |
| Sign-in finished but wrapper is pending | Run `terminal-profile-handoff login NAME --verify`. This checks saved credentials without initiating sign-in again. |
| Keyring fails | Unlock or enable the OS credential store and retry. To use native file storage, create a new profile with `--credentials file`. |
| Cached usage or profile in use | Refresh before launching Codex. During a running native session, the wrapper refreshes idle profiles and keeps the busy profile's last snapshot. It avoids reopening that profile's auth manager while the session is running. |
| Refresh is unavailable | Run `terminal-profile-handoff doctor` and check native authentication and connectivity. Read failures retain the previous snapshot when available. Rate-limit errors trigger backoff even for manual refresh. |
| No 5-hour or weekly numbers | The service can omit windows or return a different duration. The dashboard uses the official bucket and window duration and leaves absent figures unavailable. Workspace credits and earned reset credits are different fields. |
| No old sessions in this profile | Use `codex resume` for sessions in your original standalone home. A managed profile provides native resume for its own authorized sessions. Use an explicit checkpoint for a handover. |
| Codex daemon socket error | Try a short dedicated `DUALCODEX_HOME` before creating profiles. Close sessions before restarting a profile's native daemon. |
| Profile stuck in removal | Finish any running native sessions and retry the same `remove` command. The profile files remain on disk. |
| Interrupted update | Reinstall from the last trusted wheel with the install script and its verified SHA-256 digest. The previous database is backed up under the data directory. Restore manually only with all the wrapper processes stopped, using the matching wrapper version and preserving the current database as a recovery copy. |

Codex's documented extension surfaces expose skills, MCP tools, plugins, and hooks. The native slash-command and status-line interfaces reviewed for 0.174.0 provide built-in commands and items. The wrapper exposes its dashboard and checkpoints as terminal commands and leaves the native TUI intact. [Codex commands](https://learn.chatgpt.com/docs/developer-commands?surface=cli) · [Codex plugins](https://learn.chatgpt.com/docs/plugins)

Native session resumption across separate ChatGPT identities was not verified. The documented local thread methods operate on the authorized thread store. Checkpoints are reviewed locally. Start any new conversation independently with a summary that the destination workspace may receive. Exported transcripts are bounded and text-only. Project notes, decisions, pending work, and known errors are user-authored. [Codex App Server thread methods](https://learn.chatgpt.com/docs/app-server)
