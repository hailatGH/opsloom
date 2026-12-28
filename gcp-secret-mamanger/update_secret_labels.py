import argparse
import json
import sys
from pathlib import Path

try:
    from google.cloud import secretmanager
except ModuleNotFoundError:  # pragma: no cover - exercised when dependency is absent
    secretmanager = None

try:
    from google.protobuf import field_mask_pb2
except ModuleNotFoundError:  # pragma: no cover - exercised when dependency is absent
    field_mask_pb2 = None

DEFAULT_SECRETS_PATH = Path(__file__).resolve().with_name("secrets.json")


def load_local_secret_definitions(definitions_path=DEFAULT_SECRETS_PATH):
    path = Path(definitions_path)
    if not path.exists():
        raise FileNotFoundError(f"Secret definitions file does not exist: {path}")

    with path.open("r", encoding="utf-8") as fh:
        payload = json.load(fh)

    definitions = {}
    for item in payload:
        key = item.get("key")
        labels = item.get("labels") or {}
        if key:
            definitions[key] = labels
    return definitions


def as_gcp_labels(labels):
    gcp_labels = {}
    for key, value in (labels or {}).items():
        label_key = str(key).strip()
        if not label_key:
            continue

        if isinstance(value, bool):
            gcp_labels[label_key] = "true" if value else "false"
        elif isinstance(value, str):
            normalized = value.strip().lower()
            if normalized == "true":
                gcp_labels[label_key] = "true"
            elif normalized == "false":
                gcp_labels[label_key] = "false"
            else:
                gcp_labels[label_key] = value
        else:
            gcp_labels[label_key] = str(value)

    return gcp_labels


def format_label_diff(before, after):
    before_map = dict(before or {})
    after_map = dict(after or {})

    added = sorted(set(after_map) - set(before_map))
    removed = sorted(set(before_map) - set(after_map))
    changed = sorted(
        key
        for key in set(before_map) | set(after_map)
        if key in before_map and key in after_map and before_map.get(key) != after_map.get(key)
    )

    if not (added or removed or changed):
        return "  labels unchanged"

    lines = []
    if added:
        lines.append("  + added: " + ", ".join(f"{key}={after_map[key]}" for key in added))
    if removed:
        lines.append("  - removed: " + ", ".join(f"{key}={before_map[key]}" for key in removed))
    if changed:
        lines.append(
            "  ~ changed: "
            + ", ".join(
                f"{key}:{before_map[key]}->{after_map[key]}" for key in changed
            )
        )
    return "\n".join(lines)


def update_secret_labels(project_id, secret_id=None, definitions_path=DEFAULT_SECRETS_PATH, dry_run=False):
    if secretmanager is None or field_mask_pb2 is None:
        raise RuntimeError(
            "google-cloud-secret-manager and protobuf are required. Run: poetry add google-cloud-secret-manager"
        )

    try:
        client = secretmanager.SecretManagerServiceClient(
            client_options={"quota_project_id": project_id}
        )
    except Exception as exc:
        print(f"Error creating Secret Manager client: {exc}")
        print("Ensure you have set up application default credentials (gcloud auth application-default login).")
        sys.exit(1)

    local_definitions = load_local_secret_definitions(definitions_path)

    if secret_id:
        print(f"Fetching secret '{secret_id}' for project: {project_id}...")
        try:
            secret = client.get_secret(request={"name": client.secret_path(project_id, secret_id)})
            secrets = [secret]
        except Exception as exc:
            print(f"Error fetching secret '{secret_id}': {exc}")
            sys.exit(1)
    else:
        parent = f"projects/{project_id}"
        print(f"Fetching all secrets for project: {project_id}...")
        try:
            secrets = client.list_secrets(request={"parent": parent})
        except Exception as exc:
            print(f"Error listing secrets: {exc}")
            sys.exit(1)

    count = 0

    for secret in secrets:
        count += 1
        current_secret_id = secret.name.split('/')[-1]
        print(f"\n[{count}] Processing secret: {current_secret_id}")

        desired_labels = local_definitions.get(current_secret_id, {})
        if not desired_labels:
            print(f"  No local definition found in {definitions_path} for {current_secret_id}; skipping.")
            continue

        current_labels = dict(getattr(secret, "labels", {}) or {})
        new_labels = as_gcp_labels(desired_labels)
        label_diff = format_label_diff(current_labels, new_labels)

        if dry_run:
            print("  current labels: " + str(current_labels))
            print("  target labels:  " + str(new_labels))
            print(label_diff)
            print("  [DRY RUN] No changes were applied.")
            continue

        print("  current labels: " + str(current_labels))
        print("  target labels:  " + str(new_labels))
        print(label_diff)

        updated_secret_obj = secretmanager.Secret(
            name=secret.name,
            labels=new_labels
        )

        update_mask = field_mask_pb2.FieldMask(paths=["labels"])

        try:
            client.update_secret(
                request={
                    "secret": updated_secret_obj,
                    "update_mask": update_mask
                }
            )
            print(f"  Successfully updated labels for {current_secret_id}")
        except Exception as exc:
            print(f"  Failed to update labels for {current_secret_id}: {exc}")

    print(f"\nDone. Processed {count} secrets.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Modify Secret Manager secret labels using the local secrets.json file.")
    parser.add_argument("--project-id", required=True, help="The GCP Project ID to target.")
    parser.add_argument("--secret-id", help="Optional: A specific secret ID to update. If omitted, all secrets in the JSON file are updated.")
    parser.add_argument(
        "--file",
        default=str(DEFAULT_SECRETS_PATH),
        help="Path to the local secret definitions JSON file. Defaults to the project secrets.json.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Perform a dry run without making changes.")

    args = parser.parse_args()

    update_secret_labels(args.project_id, args.secret_id, args.file, args.dry_run)