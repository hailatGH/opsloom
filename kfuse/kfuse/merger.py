"""Kubeconfig merging functionality."""

import os
import shutil
from pathlib import Path
from typing import Dict, List, Any
from datetime import datetime
import yaml


class KubeconfigMerger:
    """Handles merging of kubeconfig files."""

    def __init__(self, dry_run: bool = False, backup: bool = True):
        """
        Initialize the merger.

        Args:
            dry_run: If True, don't write to ~/.kube/config
            backup: If True, create backup before merging
        """
        self.dry_run = dry_run
        self.backup = backup
        self.kube_dir = Path.home() / ".kube"
        self.config_file = self.kube_dir / "config"
        self.backup_dir = Path.home() / ".local" / "share" / "kfuse" / "backups"

    def load_kubeconfig(self, path: str) -> Dict[str, Any]:
        """Load and validate a kubeconfig file."""
        try:
            file_path = Path(path).expanduser().resolve()
            if not file_path.exists():
                raise FileNotFoundError(f"Kubeconfig file not found: {file_path}")

            with open(file_path, "r") as f:
                config = yaml.safe_load(f)

            if not isinstance(config, dict):
                raise ValueError(f"Invalid kubeconfig format in {file_path}")

            # Validate required keys
            if (
                "clusters" not in config
                or "contexts" not in config
                or "users" not in config
            ):
                raise ValueError(
                    f"Missing required keys in kubeconfig: {file_path}. "
                    "Expected: clusters, contexts, users"
                )

            return config
        except yaml.YAMLError as e:
            raise ValueError(f"Failed to parse YAML in {path}: {e}")
        except Exception as e:
            raise Exception(f"Error loading kubeconfig {path}: {e}")

    def load_existing_config(self) -> Dict[str, Any]:
        """Load existing kubeconfig or return empty structure."""
        if self.config_file.exists():
            try:
                with open(self.config_file, "r") as f:
                    config = yaml.safe_load(f)
                if config is None:
                    config = {}
                return config
            except Exception as e:
                print(f"Warning: Failed to load existing config: {e}")
                return {}
        return {}

    def initialize_config_structure(self) -> Dict[str, Any]:
        """Initialize empty kubeconfig structure."""
        return {
            "apiVersion": "v1",
            "kind": "Config",
            "clusters": [],
            "contexts": [],
            "users": [],
            "current-context": None,
        }

    @staticmethod
    def _named_entries(items: Any) -> List[Dict[str, Any]]:
        return [
            item
            for item in (items or [])
            if isinstance(item, dict) and item.get("name")
        ]

    @staticmethod
    def _context_name_from_cluster(cluster_name: str) -> str:
        suffix = "-cluster"
        if cluster_name.endswith(suffix) and len(cluster_name) > len(suffix):
            return cluster_name[: -len(suffix)]
        return cluster_name

    def ensure_contexts(self, config: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Return named contexts, synthesizing one when the kubeconfig omitted them.

        Some cluster generators write cluster + user + current-context but leave
        `contexts: []`. kubectl cannot switch to that cluster without a context.
        """
        existing = self._named_entries(config.get("contexts"))
        if existing:
            return existing

        clusters = self._named_entries(config.get("clusters"))
        users = self._named_entries(config.get("users"))
        if not clusters or not users:
            print("  ⚠ No contexts found and cannot synthesize (need cluster + user)")
            return []

        if len(users) == 1:
            pairs = [(cluster["name"], users[0]["name"]) for cluster in clusters]
        else:
            pairs = [
                (cluster["name"], user["name"])
                for cluster, user in zip(clusters, users)
            ]
            if len(clusters) != len(users):
                print(
                    f"  ⚠ Cluster/user count mismatch "
                    f"({len(clusters)} vs {len(users)}); pairing {len(pairs)}"
                )

        current = config.get("current-context") or ""
        synthesized: List[Dict[str, Any]] = []
        used_names = set()
        for index, (cluster_name, user_name) in enumerate(pairs):
            if index == 0 and current:
                name = current
            else:
                name = self._context_name_from_cluster(cluster_name)
            original = name
            suffix = 2
            while name in used_names:
                name = f"{original}-{suffix}"
                suffix += 1
            used_names.add(name)
            synthesized.append(
                {
                    "name": name,
                    "context": {
                        "cluster": cluster_name,
                        "user": user_name,
                    },
                }
            )
            print(
                f"  ⚠ Synthesized missing context: {name} "
                f"({cluster_name} + {user_name})"
            )
        return synthesized

    @staticmethod
    def _change_detail(label: str, existing: Dict[str, Any], entry: Dict[str, Any]) -> str:
        """Describe why an existing named entry is being replaced. No secrets."""
        if label == "cluster":
            old_server = (existing.get("cluster") or {}).get("server")
            new_server = (entry.get("cluster") or {}).get("server")
            if old_server != new_server:
                return f"{old_server} → {new_server}"
            return "endpoint settings changed"
        if label == "user":
            return "credentials changed"
        old_ctx = existing.get("context") or {}
        new_ctx = entry.get("context") or {}
        changed = [
            key
            for key in ("cluster", "user", "namespace")
            if old_ctx.get(key) != new_ctx.get(key)
        ]
        if changed:
            return "changed " + ", ".join(changed)
        return "context settings changed"

    def _upsert_named_entry(
        self,
        merged: Dict[str, Any],
        key: str,
        entry: Dict[str, Any],
        append_only: bool,
        label: str,
    ) -> None:
        """Insert a cluster, context, or user.

        Append mode keeps an existing entry only when it is identical. A same-named
        entry with a new server, certificate, or credential replaces the stale one.
        """
        name = entry.get("name")
        if not name:
            return

        items = [item for item in merged.get(key, []) if isinstance(item, dict)]
        existing = next((item for item in items if item.get("name") == name), None)

        if existing is not None and append_only and existing == entry:
            print(f"  ⊘ Skipping duplicate {label}: {name}")
            return

        if existing is not None and append_only:
            detail = self._change_detail(label, existing, entry)
            print(f"  ↻ Updated {label}: {name} ({detail})")
        else:
            print(f"  ✓ Added {label}: {name}")

        merged[key] = [item for item in items if item.get("name") != name]
        merged[key].append(entry)

    def merge_configs(
        self, *kubeconfig_paths: str, append_only: bool = False
    ) -> Dict[str, Any]:
        """
        Merge multiple kubeconfig files.

        Args:
            *kubeconfig_paths: Paths to kubeconfig files to merge
            append_only: If True, keep the existing kubeconfig and add entries.
                Same-named entries are replaced when their contents differ.

        Returns:
            Merged kubeconfig dictionary
        """
        if append_only:
            merged = self.load_existing_config()
            if not merged:
                merged = self.initialize_config_structure()
        else:
            merged = self.initialize_config_structure()

        for key in ("clusters", "contexts", "users"):
            merged.setdefault(key, [])

        for path in kubeconfig_paths:
            print(f"Loading kubeconfig from: {path}")
            config = self.load_kubeconfig(path)

            for cluster in config.get("clusters", []):
                self._upsert_named_entry(
                    merged, "clusters", cluster, append_only, "cluster"
                )

            for context in self.ensure_contexts(config):
                self._upsert_named_entry(
                    merged, "contexts", context, append_only, "context"
                )

            for user in config.get("users", []):
                self._upsert_named_entry(merged, "users", user, append_only, "user")

            # Set current-context if available and not set
            if config.get("current-context") and not merged.get("current-context"):
                merged["current-context"] = config.get("current-context")

        return merged

    def migrate_legacy_backups(self) -> None:
        """Move old ~/.kube/config.backup.* files out of the kubeconfig directory.

        Tools like Lens and kubectl treat every file in ~/.kube as a kubeconfig,
        so leftover backups make the same cluster appear multiple times.
        """
        if not self.kube_dir.exists():
            return

        leftovers = sorted(
            path for path in self.kube_dir.glob("config.backup.*") if path.is_file()
        )
        if not leftovers:
            return

        self.backup_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.backup_dir, 0o700)

        for leftover in leftovers:
            destination = self.backup_dir / leftover.name
            shutil.move(str(leftover), destination)
            os.chmod(destination, 0o600)
            print(f"✓ Moved leftover backup out of ~/.kube: {destination}")

    def backup_existing_config(self) -> None:
        """Create a backup of existing kubeconfig outside ~/.kube."""
        if self.config_file.exists() and self.backup:
            self.backup_dir.mkdir(parents=True, exist_ok=True)
            os.chmod(self.backup_dir, 0o700)
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            backup_file = self.backup_dir / f"config.{timestamp}"
            shutil.copy2(self.config_file, backup_file)
            os.chmod(backup_file, 0o600)
            print(f"✓ Backup created: {backup_file}")

    def save_config(self, config: Dict[str, Any]) -> None:
        """Save merged config to ~/.kube/config."""
        if self.dry_run:
            print("\n[DRY RUN MODE] - No changes will be written to disk")
            print("\nMerged kubeconfig would be:")
            print("-" * 60)
            print(yaml.dump(config, default_flow_style=False))
            return

        # Create .kube directory if it doesn't exist
        self.kube_dir.mkdir(parents=True, exist_ok=True)

        self.migrate_legacy_backups()
        self.backup_existing_config()

        # Write merged config
        with open(self.config_file, "w") as f:
            yaml.dump(config, f, default_flow_style=False)

        # Set proper permissions (owner read/write only)
        os.chmod(self.config_file, 0o600)

        print(f"\n✓ Merged kubeconfig saved to: {self.config_file}")
        print(f"  Clusters: {len(config.get('clusters', []))}")
        print(f"  Contexts: {len(config.get('contexts', []))}")
        print(f"  Users: {len(config.get('users', []))}")

    def display_summary(self, config: Dict[str, Any]) -> None:
        """Display a summary of the merged config."""
        print("\n" + "=" * 60)
        print("MERGED KUBECONFIG SUMMARY")
        print("=" * 60)

        clusters = config.get("clusters", [])
        contexts = config.get("contexts", [])
        users = config.get("users", [])

        print(f"\nClusters ({len(clusters)}):")
        for cluster in clusters:
            print(f"  - {cluster.get('name')}")

        print(f"\nContexts ({len(contexts)}):")
        for context in contexts:
            print(f"  - {context.get('name')}")

        print(f"\nUsers ({len(users)}):")
        for user in users:
            print(f"  - {user.get('name')}")

        if config.get("current-context"):
            print(f"\nCurrent Context: {config.get('current-context')}")
        else:
            print("\nCurrent Context: None (you may need to set one)")

        print("=" * 60)
