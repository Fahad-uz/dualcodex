# Security and privacy

The wrapper uses native Codex sign-in and sign-out and leaves token refresh and storage to Codex. Use the OS credential store where available. File-backed sign-in stores native `auth.json` inside the private profile directory. The wrapper compares a digest of the account identity before managed launches, usage reads, session listing, and managed checkpoint review. A missing or mismatched identity stops the operation. A local profile separates state within a single OS account. Native sandboxing and organization policies govern what the agent can access.

New profiles start clean. Explicit templates copy only the reviewed Boolean display preferences `tui.animations` and `tui.show_tooltips`. Set up integrations separately in the destination profile. Existing profiles can contain configurations copied by older versions. Review those configurations in place or recreate the profile before using it across trust boundaries.

Wrapper-owned state directories are private to the OS user. The database, backups and checkpoint exports use mode 0600. Backups can contain profile labels, identity digests, settings and cached usage. Checkpoints can include paths, notes, instructions and explicitly requested native conversation excerpts. Keep local exports and backups in private storage. Retirement calls native sign-out and retains local history. Uninstall retains local state and any sign-ins still active.

Checkpoint files are local review material. The optional interactive opener starts an empty native session in an independently chosen directory. Before manually entering a summary, check the active workspace in the native client and confirm that both the source and destination policies allow sharing it. Keep managed-workspace transcripts within the workspace's data-handling rules.

`forced_chatgpt_workspace_id` limits native sign-in to a workspace. It does not authorize transfer from a source workspace. The stable App Server account response can verify the user identity but lacks an authoritative workspace ID in the tested versions. Codex 0.175.0 documents an experimental workspace-routing snapshot. App Server `turn/start` can receive prompt text over stdio, but its documented parameters do not condition the send on the authenticated user and workspace from a previous read. Automatic checkpoint submission remains unavailable. [Codex configuration reference](https://learn.chatgpt.com/docs/config-file/config-reference) · [Codex 0.175.0 workspace routing](https://github.com/openai/codex/blob/rust-v0.175.0/codex-rs/app-server/README.md#selected-workspace-routing) · [App Server turn API](https://learn.chatgpt.com/docs/app-server#start-a-turn)

Use authorized accounts with their own entitlements. Never switch profiles to circumvent rate limits, restrictions, or subscription rules. [OpenAI Terms of Use](https://openai.com/en-US/policies/terms-of-use/) · [Codex authentication](https://learn.chatgpt.com/docs/auth#credential-storage)

## Verifiable builds

Build from a verified release tag in a clean checkout using stable uv 0.13.4 or newer:

```sh
git verify-tag "$RELEASE_TAG"
git switch --detach "$RELEASE_TAG"
uv build --build-constraints src/dualcodex/build-constraints.txt --require-hashes
(cd dist && shasum -a 256 ./*.whl ./*.tar.gz > SHA256SUMS)
```

Release maintainers should authenticate the tag or release provenance and publish `SHA256SUMS` under their control. Verify that source and release provenance before trusting the expected digest. The installer and updater stage wheel bytes privately and check the supplied digest before installation. They accept only the project's package name. Source build dependencies are pinned by version and digest. Installing the resulting wheel runs offline. Use a trusted local Git revision when building from source. [uv security advisory](https://github.com/astral-sh/uv/security/advisories/GHSA-hq85-5cpj-mr62)
