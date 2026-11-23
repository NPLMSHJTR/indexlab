"""indexlab: measure SQLite index candidates instead of guessing."""

from __future__ import annotations

__version__ = "0.1.0"

from .analyze import analyze, candidate_columns  # noqa: E402
from .dataset import build, queries  # noqa: E402

__all__ = ["__version__", "analyze", "build", "candidate_columns", "queries"]
