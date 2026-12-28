"""tshctx — idempotent Teleport login and kubectl context bootstrap."""

__version__ = "0.1.0"

from .sync import sync

__all__ = ["sync"]
