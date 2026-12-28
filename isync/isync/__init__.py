"""isync — bidirectionally sync Infisical secrets with a CSV."""

__version__ = "0.2.0"

from .importer import sync_csv

__all__ = ["sync_csv"]
