from __future__ import annotations

from importlib.metadata import version as _dist_version

__all__ = ["__version__", "version"]

__version__ = version = _dist_version("cl-keeper")
