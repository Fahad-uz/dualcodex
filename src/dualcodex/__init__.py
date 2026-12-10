"""Account and context management for the official Codex CLI."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("dualcodex")
except PackageNotFoundError:
    __version__ = "1.0.0"
