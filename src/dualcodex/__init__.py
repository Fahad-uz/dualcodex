"""DualCodex, a local profile manager for Codex CLI."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("dualcodex")
except PackageNotFoundError:
    __version__ = "2.0.0"
