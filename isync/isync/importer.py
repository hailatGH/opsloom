"""Bidirectionally sync Infisical secrets with a CSV."""

from __future__ import annotations

import csv
import json
import subprocess
import tempfile
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

RESERVED = {
    "secret key",
    "key",
    "secret path",
    "path",
    "secret comment",
    "comment",
    "comments",
    "description",
}

# Infisical rejects empty secret values; blank CSV cells become this
# only when Infisical does not already have a real value.
PLACEHOLDER = "CHANGE_ME"


def yaml_escape(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _cell(row: dict[str, str], *names: str) -> str:
    lookup = {k.strip().lower(): k for k in row}
    for name in names:
        key = lookup.get(name.lower())
        if key is not None:
            return (row.get(key) or "").strip()
    return ""


def env_columns(headers: list[str]) -> list[tuple[str, str]]:
    """Return (csv_header, infisical_env_slug) for every non-reserved column."""
    cols: list[tuple[str, str]] = []
    for header in headers:
        if header.strip().lower() in RESERVED:
            continue
        slug = header.strip().lower().replace(" ", "-")
        if slug:
            cols.append((header, slug))
    return cols


def folders_for(path: str) -> list[tuple[str, str]]:
    """Parent path + folder name for each segment of a secret path."""
    parts = [p for p in path.strip().split("/") if p]
    created: list[tuple[str, str]] = []
    parent = "/"
    for part in parts:
        created.append((parent, part))
        parent = f"{parent.rstrip('/')}/{part}"
    return created


def load_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        headers = reader.fieldnames or []
        return headers, list(reader)


def write_csv(path: Path, headers: list[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=headers, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({header: row.get(header) or "" for header in headers})


def secret_path(row: dict[str, str]) -> str:
    path = _cell(row, "SECRET PATH", "PATH") or "/"
    if not path.startswith("/"):
        path = f"/{path}"
    return path


def is_unset(value: str | None, placeholder: str = PLACEHOLDER) -> bool:
    if value is None:
        return True
    stripped = value.strip()
    return stripped == "" or stripped == placeholder


@dataclass(frozen=True)
class SyncDecision:
    """One cell: push to Infisical, pull into the CSV, or leave both alone."""

    action: str  # push | pull | skip
    value: str
    reason: str  # create | update | pull | placeholder | unchanged | skip-empty


def decide_sync(
    csv_value: str,
    infisical_value: str | None,
    *,
    skip_empty: bool = False,
    placeholder: str = PLACEHOLDER,
) -> SyncDecision:
    """CSV real values win; empty/placeholder CSV cells pull from Infisical."""
    csv_unset = is_unset(csv_value, placeholder)
    inf_missing = infisical_value is None
    inf_unset = inf_missing or is_unset(infisical_value, placeholder)

    if not csv_unset:
        if infisical_value == csv_value:
            return SyncDecision("skip", csv_value, "unchanged")
        return SyncDecision(
            "push",
            csv_value,
            "create" if inf_missing else "update",
        )

    if not inf_unset:
        return SyncDecision("pull", infisical_value or "", "pull")

    if csv_value.strip() == "" and skip_empty:
        return SyncDecision("skip", csv_value, "skip-empty")

    if inf_missing:
        return SyncDecision("push", placeholder, "placeholder")

    return SyncDecision("skip", infisical_value or "", "unchanged")


def _printable(args: list[str]) -> list[str]:
    printable = []
    skip_next = False
    for arg in args:
        if skip_next:
            printable.append("***")
            skip_next = False
            continue
        if arg == "--token":
            printable.append(arg)
            skip_next = True
            continue
        printable.append(arg)
    return printable


def run(
    args: list[str],
    *,
    dry_run: bool,
    check: bool = True,
) -> None:
    print("+", " ".join(_printable(args)))
    if dry_run:
        return
    subprocess.run(args, check=check)


def capture(args: list[str]) -> str:
    result = subprocess.run(args, check=False, capture_output=True, text=True)
    if result.returncode != 0:
        return ""
    return result.stdout


def _parse_json(raw: str) -> object:
    text = raw.strip()
    if not text or text == "null":
        return None
    return json.loads(text)


def list_folders(
    cli: list[str],
    common: list[str],
    *,
    env: str,
    path: str,
) -> set[str]:
    raw = capture(
        [
            *cli,
            "secrets",
            "folders",
            "get",
            f"--path={path}",
            f"--env={env}",
            "--output=json",
            "--silent",
            *common,
        ]
    )
    data = _parse_json(raw)
    if not isinstance(data, list):
        return set()
    names: set[str] = set()
    for item in data:
        if isinstance(item, dict) and item.get("folderName"):
            names.add(str(item["folderName"]))
    return names


def parse_secrets(raw: str) -> dict[str, str]:
    data = _parse_json(raw)
    if data is None:
        return {}
    if isinstance(data, dict):
        out: dict[str, str] = {}
        for key, value in data.items():
            if isinstance(value, dict):
                out[str(key)] = str(
                    value.get("secretValue")
                    or value.get("value")
                    or value.get("Value")
                    or ""
                )
            else:
                out[str(key)] = "" if value is None else str(value)
        return out
    if isinstance(data, list):
        out = {}
        for item in data:
            if not isinstance(item, dict):
                continue
            key = item.get("secretKey") or item.get("key") or item.get("Key")
            value = item.get("secretValue") or item.get("value") or item.get("Value")
            if key:
                out[str(key)] = "" if value is None else str(value)
        return out
    return {}


def list_secrets(
    cli: list[str],
    common: list[str],
    *,
    env: str,
    path: str,
) -> dict[str, str]:
    raw = capture(
        [
            *cli,
            "export",
            "--format=json",
            f"--path={path}",
            f"--env={env}",
            "--expand=false",
            "--include-imports=false",
            "--silent",
            *common,
        ]
    )
    return parse_secrets(raw)


def _cached_secrets(
    cache: dict[tuple[str, str], dict[str, str]],
    cli: list[str],
    common: list[str],
    *,
    env: str,
    path: str,
) -> dict[str, str]:
    key = (env, path)
    if key not in cache:
        cache[key] = list_secrets(cli, common, env=env, path=path)
    return cache[key]


def sync_csv(
    csv_path: Path,
    *,
    project_id: str,
    domain: str,
    token: str = "",
    skip_empty: bool = False,
    placeholder: str = PLACEHOLDER,
    dry_run: bool = False,
) -> int:
    headers, rows = load_rows(csv_path)
    if not rows:
        raise SystemExit(f"no rows in {csv_path}")

    env_cols = env_columns(headers)
    if not env_cols:
        raise SystemExit(
            "CSV needs environment columns besides KEY/PATH/COMMENT "
            "(e.g. PREPROD, PRODUCTION)"
        )

    cli = ["infisical"]
    common = ["--domain", domain, "--projectId", project_id]
    if token:
        common += ["--token", token]

    paths = {secret_path(row) for row in rows}
    envs = [slug for _, slug in env_cols]
    folder_cache: dict[tuple[str, str], set[str]] = {}
    created_folders = 0
    skipped_folders = 0

    for env in envs:
        seen: set[tuple[str, str]] = set()
        for path in sorted(paths):
            for parent, name in folders_for(path):
                if (parent, name) in seen:
                    continue
                seen.add((parent, name))
                cache_key = (env, parent)
                if cache_key not in folder_cache:
                    folder_cache[cache_key] = list_folders(
                        cli, common, env=env, path=parent
                    )
                if name in folder_cache[cache_key]:
                    skipped_folders += 1
                    continue
                run(
                    [
                        *cli,
                        "secrets",
                        "folders",
                        "create",
                        f"--path={parent}",
                        f"--name={name}",
                        f"--env={env}",
                        *common,
                    ],
                    dry_run=dry_run,
                    check=False,
                )
                folder_cache[cache_key].add(name)
                created_folders += 1

    secret_cache: dict[tuple[str, str], dict[str, str]] = {}
    to_push: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
    created = 0
    updated = 0
    unchanged = 0
    placeholders = 0
    pulled = 0
    csv_changed = False

    for row in rows:
        key = _cell(row, "SECRET KEY", "KEY")
        path = secret_path(row)
        if not key:
            continue
        for header, slug in env_cols:
            existing = _cached_secrets(secret_cache, cli, common, env=slug, path=path)
            decision = decide_sync(
                row.get(header) or "",
                existing.get(key),
                skip_empty=skip_empty,
                placeholder=placeholder,
            )
            if decision.action == "pull":
                row[header] = decision.value
                csv_changed = True
                pulled += 1
                print(f"+ csv pull {key} {slug} {path}")
                continue
            if decision.action == "skip":
                unchanged += 1
                continue
            to_push[(slug, path)].append((key, decision.value))
            if decision.reason == "create":
                created += 1
            elif decision.reason == "update":
                updated += 1
            elif decision.reason == "placeholder":
                created += 1
                placeholders += 1

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        for (env, path), pairs in sorted(to_push.items()):
            if not pairs:
                continue
            file = tmp_path / f"{env}{path.replace('/', '_') or '_root'}.yaml"
            file.write_text(
                "".join(f"{key}: {yaml_escape(value)}\n" for key, value in pairs),
                encoding="utf-8",
            )
            run(
                [
                    *cli,
                    "secrets",
                    "set",
                    f"--file={file}",
                    f"--env={env}",
                    f"--path={path}",
                    *common,
                ],
                dry_run=dry_run,
            )

    if csv_changed:
        if dry_run:
            print(f"+ would write {pulled} values into {csv_path}")
        else:
            write_csv(csv_path, headers, rows)
            print(f"wrote {pulled} values from Infisical into {csv_path}")

    print(f"folders: created {created_folders}, skipped {skipped_folders} existing")
    print(
        f"secrets: created {created}, updated {updated}, pulled {pulled}, "
        f"skipped {unchanged} unchanged"
    )
    if placeholders:
        print(f"seeded {placeholders} missing Infisical secrets with {placeholder}")
    return 0
