# Verification

## Automated account and usage checks

The process-level suite uses a fixture Codex executable. It covers independent sign-in state for two identities, duplicate identity rejection, manual selection across launches, renaming, removal recovery, default clean provisioning and allowlisted template review, native argument forwarding, terminal input and signals, usage normalization and caching, stale data, backoff, checkpoint review without submission, and concurrent usage refresh while a profile is busy.

## Native Codex checks

The opt-in suite uses the installed Codex CLI and signed-out file-backed fixture homes. It checks the wrapper rejects an unauthenticated launch and exercises unsigned local fixture sessions directly through native Codex. On macOS arm64 with Codex CLI 0.174.0, it verifies the native App Server handshake and signed-out response, local MCP and plugin management, global skill discovery, project instructions, permissions, native session creation and resumption, and authorized history reads. A terminal test resumes the same session in the native TUI and checks that the preceding turn is visible. A loopback Responses fixture supplies model output for replayable tests. It uses no ChatGPT generation allowance.

## Package lifecycle checks

The opt-in package test installs through uv in a temporary tool directory, rejects older uv and missing or incorrect digests, updates from a verified locally built wheel, and uninstalls. It checks the wrapper version, SQLite backup, preserved account selection, and intact standalone Codex history.

## Live account checks

Real ChatGPT sign-in, Keychain credential persistence after OAuth, and live quota or credit reads for two personal accounts still require a two-account smoke test. The automated suites use temporary homes and keep personal credentials out of the tests. Use the account setup and usage commands in the README for that check.
