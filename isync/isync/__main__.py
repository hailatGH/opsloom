"""Command-line interface for isync."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

from .importer import PLACEHOLDER, sync_csv

DEFAULT_DOMAIN = "https://app.infisical.com"


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="isync",
        description=(
            "Bidirectionally sync secrets between a CSV and Infisical " "(idempotent)"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
CSV columns:
  SECRET KEY, PREPROD, PRODUCTION, SECRET COMMENT, SECRET PATH

Environment slugs are the extra column headers, lowercased (PREPROD → preprod).
Folders are created from SECRET PATH (/api, /web, /workflows, /vault, …).

A real CSV value is pushed to Infisical. An empty or CHANGE_ME cell is filled
from Infisical when that secret already has a real value.

Examples:
  infisical login --domain https://app.infisical.com
  isync --csv deploy/meta/infisical/secrets.csv --project-id <id>
  isync --csv secrets.csv --project-id <id> --dry-run
        """,
    )
    parser.add_argument(
        "--csv",
        type=Path,
        required=True,
        help="CSV with SECRET KEY, per-env value columns, SECRET PATH",
    )
    parser.add_argument(
        "--project-id",
        default="",
        help="Infisical project id (or INFISICAL_PROJECT_ID)",
    )
    parser.add_argument("--domain", default=DEFAULT_DOMAIN)
    parser.add_argument(
        "--token",
        default="",
        help="Machine-identity token; omit if already logged in",
    )
    parser.add_argument(
        "--skip-empty",
        action="store_true",
        help="Do not seed Infisical with the placeholder when a CSV cell is blank",
    )
    parser.add_argument(
        "--placeholder",
        default=PLACEHOLDER,
        help=(
            "Value treated as empty, and seeded into Infisical when both sides "
            f"are missing (default: {PLACEHOLDER})"
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned Infisical and CSV updates without applying them",
    )
    args = parser.parse_args()

    if not args.csv.is_file():
        print(f"CSV not found: {args.csv}", file=sys.stderr)
        return 1

    project_id = args.project_id or os.environ.get("INFISICAL_PROJECT_ID", "")
    if not project_id:
        print("pass --project-id or set INFISICAL_PROJECT_ID", file=sys.stderr)
        return 1

    try:
        return sync_csv(
            args.csv,
            project_id=project_id,
            domain=args.domain,
            token=args.token,
            skip_empty=args.skip_empty,
            placeholder=args.placeholder,
            dry_run=args.dry_run,
        )
    except subprocess.CalledProcessError as exc:
        return exc.returncode


if __name__ == "__main__":
    sys.exit(main())
