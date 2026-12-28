import argparse
import json
from pathlib import Path

try:
    from google.cloud import secretmanager
except ModuleNotFoundError:  # pragma: no cover - exercised when dependency is absent.
    secretmanager = None


DEFAULT_OUTPUT_PATH = Path(__file__).resolve().with_name("secrets.json")


def normalize_labels(labels):
    """Convert Secret Manager label strings into JSON-friendly booleans when needed."""
    if not labels:
        return {}

    normalized = {}
    for key, value in labels.items():
        if isinstance(value, str):
            lowered = value.strip().lower()
            if lowered == "true":
                normalized[key] = True
            elif lowered == "false":
                normalized[key] = False
            else:
                normalized[key] = value
        elif isinstance(value, bool):
            normalized[key] = value
        else:
            normalized[key] = bool(value)
    return normalized


def build_secret_entry(secret):
    secret_id = secret.name.split("/")[-1]
    return {
        "key": secret_id,
        "labels": normalize_labels(getattr(secret, "labels", {}) or {}),
    }


def fetch_all_secrets(project_id):
    if secretmanager is None:
        raise RuntimeError(
            "google-cloud-secret-manager is not installed. Install it with: pip install google-cloud-secret-manager"
        )

    client = secretmanager.SecretManagerServiceClient(
        client_options={"quota_project_id": project_id}
    )
    parent = f"projects/{project_id}"
    secrets = client.list_secrets(request={"parent": parent})
    return [build_secret_entry(secret) for secret in secrets]


def write_secret_file(payload, output_path=DEFAULT_OUTPUT_PATH):
    output_path = Path(output_path)
    output_path.write_text(json.dumps(payload, indent=4) + "\n", encoding="utf-8")
    return output_path


def main():
    parser = argparse.ArgumentParser(
        description="Fetch all secrets from a Google Cloud project and save them to a local JSON file."
    )
    parser.add_argument("--project-id", required=True, help="The GCP project ID to fetch secrets from.")
    parser.add_argument(
        "--output",
        default=str(DEFAULT_OUTPUT_PATH),
        help="Optional output path for the JSON file. Defaults to secrets.json in this folder.",
    )
    args = parser.parse_args()

    try:
        payload = fetch_all_secrets(args.project_id)
    except Exception as exc:
        raise SystemExit(
            f"Failed to fetch secrets for project '{args.project_id}': {exc}\n"
            "Ensure you have authenticated with Google Cloud using 'gcloud auth application-default login'."
        ) from exc

    output_path = Path(args.output)
    if not output_path.is_absolute():
        output_path = (Path.cwd() / output_path).resolve()

    output_path = write_secret_file(payload, output_path)
    print(f"Saved {len(payload)} secrets to {output_path}")


if __name__ == "__main__":
    main()
