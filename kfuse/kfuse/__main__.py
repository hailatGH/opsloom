"""Command-line interface for kfuse tool."""

import sys
import argparse
from .merger import KubeconfigMerger


def main():
    """Main entry point for the CLI."""
    parser = argparse.ArgumentParser(
        prog="kfuse",
        description="Fuse multiple kubeconfig files into ~/.kube/config",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Fuse multiple kubeconfig files (with backup, default)
  kfuse /path/to/config1 /path/to/config2

  # Append, and refresh entries whose server or credentials changed
  kfuse --append /path/to/new/config

  # Fuse without creating a backup
  kfuse --no-backup /path/to/config

  # Preview changes without writing
  kfuse --dry-run /path/to/config
        """,
    )

    parser.add_argument(
        "kubeconfig",
        nargs="+",
        help="Path(s) to kubeconfig file(s) to fuse",
    )
    parser.add_argument(
        "--append",
        action="store_true",
        help="Append to existing kubeconfig; refresh entries whose contents changed",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview merged config without writing to disk",
    )
    
    # Backup option group
    backup_group = parser.add_mutually_exclusive_group()
    backup_group.add_argument(
        "--backup",
        dest="backup",
        action="store_true",
        default=True,
        help="Create backup of existing config before merging (default: enabled)",
    )
    backup_group.add_argument(
        "--no-backup",
        dest="backup",
        action="store_false",
        help="Skip backup of existing config",
    )

    args = parser.parse_args()

    try:
        merger = KubeconfigMerger(dry_run=args.dry_run, backup=args.backup)
        merged_config = merger.merge_configs(*args.kubeconfig, append_only=args.append)
        merger.display_summary(merged_config)
        merger.save_config(merged_config)

        print("\n✓ Done!")
        return 0

    except Exception as e:
        print(f"\n✗ Error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
