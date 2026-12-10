"""Terminal Profile Handoff, a local profile manager for Codex CLI."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("terminal-profile-handoff")
except PackageNotFoundError:
    __version__ = "2.0.0"
