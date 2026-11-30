"""FX Lab: research, validation and export of rules-based Forex strategies to MT5."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("fxlab")
except PackageNotFoundError:  # pragma: no cover - only when running from an uninstalled tree
    __version__ = "0.0.0+unknown"
