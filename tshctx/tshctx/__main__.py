"""Command-line interface for tshctx."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .sync import CommandError, sync


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="tshctx",
        description=(
            "Refresh Teleport sessions, log into kube clusters from conf.yaml, "
            "and rename kubectl contexts to the short cluster name"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
conf.yaml:

  - proxy: teleport.example.invalid
    user: YOUR_TELEPORT_USER
    childs:
      - teleport.example.invalid
      - leaf.example.invalid

See docs/tools/tshctx/README.md for a safe example.

Flow:
  1. tsh login --proxy=<proxy>:443 --auth=local --user=<user> <child>
  2. tsh kube ls --all, then tsh kube ls --proxy/--cluster for any missed child
  3. tsh kube login only for clusters missing from kubectl
  4. kubectl config rename-context <child>-<cluster> <cluster>

Re-runs refresh sessions only when every expected context is already present.
Password and OTP prompts are passed through to the terminal.

Examples:
  tshctx --config conf.yaml
  tshctx --config examples/conf.yaml --dry-run
        """,
    )
    parser.add_argument(
        "--config",
        "-c",
        type=Path,
        default=Path("conf.yaml"),
        help="Proxy/user/child list (default: ./conf.yaml)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Plan kube login/rename without changing sessions or kubeconfig",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    args = parser.parse_args()

    try:
        return sync(args.config, dry_run=args.dry_run)
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 130
    except (CommandError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
