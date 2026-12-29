"""Compare device measurement batches."""

from .core import compare
from .inputs import BatchDiffError

__all__ = ["BatchDiffError", "compare"]
