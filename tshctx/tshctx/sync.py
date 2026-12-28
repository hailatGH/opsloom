"""Idempotent Teleport session refresh and kubectl context bootstrap."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import yaml

ANSI = re.compile(r"\x1b\[[0-9;]*m")
HEADER_RE = re.compile(r"kube cluster name", re.IGNORECASE)
ALL_HEADER_RE = re.compile(r"\bproxy\b.*\bkube cluster name\b", re.IGNORECASE)
SEPARATOR_RE = re.compile(r"^[- ]+$")
RETRYABLE_RE = re.compile(
    r"connection error|use of closed network connection|i/o timeout|"
    r"server preface|transport:",
    re.IGNORECASE,
)
KUBE_LS_ATTEMPTS = 3


class CommandError(RuntimeError):
    def __init__(self, args: Sequence[str], returncode: int, stderr: str = ""):
        self.args = list(args)
        self.returncode = returncode
        self.stderr = stderr
        detail = stderr.strip() or f"exit {returncode}"
        super().__init__(f"{' '.join(self.args)}: {detail}")


@dataclass
class CommandResult:
    args: list[str]
    returncode: int
    stdout: str = ""
    stderr: str = ""


@dataclass(frozen=True)
class ProxyEntry:
    proxy: str
    user: str
    children: tuple[str, ...]
    auth: str = "local"
    port: int = 443

    @property
    def proxy_addr(self) -> str:
        if ":" in self.proxy:
            return self.proxy
        return f"{self.proxy}:{self.port}"


@dataclass(frozen=True)
class KubeTarget:
    proxy: str
    user: str
    child: str
    kube_cluster: str
    auth: str = "local"
    port: int = 443

    @property
    def proxy_addr(self) -> str:
        if ":" in self.proxy:
            return self.proxy
        return f"{self.proxy}:{self.port}"

    @property
    def tsh_context(self) -> str:
        return f"{self.child}-{self.kube_cluster}"

    @property
    def desired_context(self) -> str:
        return self.kube_cluster


@dataclass(frozen=True)
class KubeListing:
    name: str
    proxy: str | None = None
    cluster: str | None = None


@dataclass(frozen=True)
class Action:
    kind: str
    target: KubeTarget
    reason: str
    source_context: str | None = None


class Runner:
    """Run tsh/kubectl. Interactive calls inherit stdin for password/OTP."""

    def run(
        self,
        args: Sequence[str],
        *,
        interactive: bool = False,
        check: bool = True,
    ) -> CommandResult:
        if interactive:
            completed = subprocess.run(list(args))
            result = CommandResult(list(args), completed.returncode)
        else:
            completed = subprocess.run(
                list(args),
                capture_output=True,
                text=True,
            )
            result = CommandResult(
                list(args),
                completed.returncode,
                strip_ansi(completed.stdout or ""),
                strip_ansi(completed.stderr or ""),
            )
        if check and result.returncode != 0:
            raise CommandError(result.args, result.returncode, result.stderr)
        return result


def strip_ansi(text: str) -> str:
    return ANSI.sub("", text)


def load_config(path: Path) -> list[ProxyEntry]:
    if not path.is_file():
        raise ValueError(f"config not found: {path}")

    raw = yaml.safe_load(path.read_text())
    if isinstance(raw, dict) and "proxies" in raw:
        raw = raw["proxies"]
    if not isinstance(raw, list) or not raw:
        raise ValueError("conf.yaml must be a non-empty list of proxy entries")

    entries: list[ProxyEntry] = []
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"entry {index} must be a mapping")
        proxy = str(item.get("proxy") or "").strip()
        user = str(item.get("user") or "").strip()
        if not proxy:
            raise ValueError(f"entry {index} is missing proxy")
        if not user:
            raise ValueError(f"entry {index} is missing user")

        children_raw = item.get("childs", item.get("children", [proxy]))
        if isinstance(children_raw, str):
            children_raw = [children_raw]
        if not isinstance(children_raw, list) or not children_raw:
            raise ValueError(f"{proxy}: childs must be a non-empty list")

        children: list[str] = []
        for child in children_raw:
            name = str(child or "").strip()
            if name and name not in children:
                children.append(name)
        if not children:
            raise ValueError(f"{proxy}: childs must be a non-empty list")

        auth = str(item.get("auth") or "local").strip() or "local"
        port = int(item.get("port") or 443)
        entries.append(
            ProxyEntry(
                proxy=proxy,
                user=user,
                children=tuple(children),
                auth=auth,
                port=port,
            )
        )
    return entries


def parse_kube_ls(output: str) -> list[str]:
    return [item.name for item in parse_kube_listings(output)]


def parse_kube_listings(output: str) -> list[KubeListing]:
    text = strip_ansi(output).strip()
    if not text or text in {"[]", "null"}:
        return []

    if text.startswith("{") or text.startswith("["):
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            payload = None
        if payload is not None:
            return _listings_from_json(payload)

    return _listings_from_text(text)


def _listings_from_json(payload: object) -> list[KubeListing]:
    if isinstance(payload, dict):
        payload = (
            payload.get("items")
            or payload.get("clusters")
            or payload.get("kube_clusters")
            or []
        )
    if not isinstance(payload, list):
        return []

    listings: list[KubeListing] = []
    seen: set[tuple[str | None, str | None, str]] = set()
    for item in payload:
        listing = _listing_from_json_item(item)
        if listing is None:
            continue
        key = (listing.proxy, listing.cluster, listing.name)
        if key in seen:
            continue
        seen.add(key)
        listings.append(listing)
    return listings


def _listing_from_json_item(item: object) -> KubeListing | None:
    if isinstance(item, str):
        name = item.strip()
        return KubeListing(name) if name else None
    if not isinstance(item, dict):
        return None

    kube = item.get("kube_cluster")
    kube_name = ""
    if isinstance(kube, dict):
        kube_meta = kube.get("metadata") or {}
        kube_name = str(
            kube.get("kube_cluster_name")
            or kube.get("name")
            or kube_meta.get("name")
            or ""
        ).strip()
    elif isinstance(kube, str):
        kube_name = kube.strip()

    metadata = item.get("metadata") or {}
    name = str(
        item.get("kube_cluster_name")
        or kube_name
        or item.get("name")
        or metadata.get("name")
        or ""
    ).strip()
    if not name:
        return None

    proxy = str(item.get("proxy") or "").strip() or None
    cluster = str(
        item.get("cluster") or item.get("teleport_cluster") or ""
    ).strip() or None
    return KubeListing(name=name, proxy=proxy, cluster=cluster)


def _listings_from_text(text: str) -> list[KubeListing]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return []

    all_columns = bool(ALL_HEADER_RE.search(lines[0]))
    listings: list[KubeListing] = []
    seen: set[tuple[str | None, str | None, str]] = set()
    for line in lines:
        if HEADER_RE.search(line) or SEPARATOR_RE.match(line):
            continue
        parts = line.split()
        if all_columns and len(parts) >= 3:
            listing = KubeListing(name=parts[2], proxy=parts[0], cluster=parts[1])
        elif parts:
            listing = KubeListing(name=parts[0])
        else:
            continue
        key = (listing.proxy, listing.cluster, listing.name)
        if key in seen:
            continue
        seen.add(key)
        listings.append(listing)
    return listings


def proxy_host(value: str) -> str:
    text = value.strip().lower()
    for prefix in ("https://", "http://"):
        if text.startswith(prefix):
            text = text[len(prefix) :]
    return text.split("/")[0].split(":")[0]


def same_proxy(left: str, right: str) -> bool:
    return bool(left and right and proxy_host(left) == proxy_host(right))


def match_listing(
    entries: Sequence[ProxyEntry], listing: KubeListing
) -> tuple[ProxyEntry, str] | None:
    for entry in entries:
        if listing.proxy and not same_proxy(listing.proxy, entry.proxy_addr):
            continue
        child = listing.cluster
        if child and child in entry.children:
            return entry, child
        if child is None and listing.proxy and len(entry.children) == 1:
            return entry, entry.children[0]
    if listing.cluster:
        matches = [
            (entry, listing.cluster)
            for entry in entries
            if listing.cluster in entry.children
        ]
        if len(matches) == 1:
            return matches[0]
    return None


def parse_contexts(output: str) -> set[str]:
    return {line.strip() for line in strip_ansi(output).splitlines() if line.strip()}


def plan_actions(targets: Sequence[KubeTarget], contexts: set[str]) -> list[Action]:
    """Decide skip / rename / login from current kubectl context names."""
    actions: list[Action] = []
    claimed: set[str] = set()

    for target in targets:
        desired = target.desired_context
        prefixed = target.tsh_context

        if desired in claimed:
            if desired in contexts:
                actions.append(
                    Action(
                        "skip",
                        target,
                        "desired context already used by another cluster",
                    )
                )
            elif prefixed in contexts:
                actions.append(
                    Action(
                        "skip",
                        target,
                        "rename would collide; keeping prefixed context",
                    )
                )
            else:
                actions.append(
                    Action(
                        "login",
                        target,
                        "missing, but rename would collide; keep prefixed name",
                    )
                )
            continue

        claimed.add(desired)

        if desired in contexts:
            actions.append(Action("skip", target, "already present"))
        elif prefixed in contexts:
            actions.append(
                Action("rename", target, "prefixed context present", prefixed)
            )
        else:
            actions.append(Action("login", target, "missing from kubectl"))

    return actions


def login_args(entry: ProxyEntry, child: str) -> list[str]:
    return [
        "tsh",
        "login",
        f"--proxy={entry.proxy_addr}",
        f"--auth={entry.auth}",
        f"--user={entry.user}",
        child,
    ]


def kube_ls_all_args() -> list[str]:
    return ["tsh", "kube", "ls", "--all", "--format=json"]


def kube_ls_args(entry: ProxyEntry, child: str) -> list[str]:
    return [
        "tsh",
        "kube",
        "ls",
        f"--proxy={entry.proxy_addr}",
        f"--cluster={child}",
        "--format=json",
    ]


def kube_ls_proxy_args(entry: ProxyEntry) -> list[str]:
    return [
        "tsh",
        "kube",
        "ls",
        f"--proxy={entry.proxy_addr}",
        "--format=json",
    ]


def kube_login_args(target: KubeTarget) -> list[str]:
    return [
        "tsh",
        "kube",
        "login",
        f"--proxy={target.proxy_addr}",
        f"--cluster={target.child}",
        target.kube_cluster,
    ]


def rename_args(source: str, dest: str) -> list[str]:
    return ["kubectl", "config", "rename-context", source, dest]


def context_list_args() -> list[str]:
    return ["kubectl", "config", "get-contexts", "-o", "name"]


def require_binaries() -> None:
    missing = [name for name in ("tsh", "kubectl") if shutil.which(name) is None]
    if missing:
        raise ValueError(f"required command(s) not on PATH: {', '.join(missing)}")


def refresh_sessions(entries: Sequence[ProxyEntry], runner: Runner) -> int:
    print("Refreshing Teleport sessions")
    failed = 0
    for entry in entries:
        print(f"\n== {entry.proxy}  user={entry.user}")
        for child in entry.children:
            args = login_args(entry, child)
            print(f"  $ {' '.join(args)}")
            result = runner.run(args, interactive=True, check=False)
            if result.returncode != 0:
                failed += 1
                print(
                    f"  ! login failed for {child} (exit {result.returncode})",
                    file=sys.stderr,
                )
    return failed


def _retryable(stderr: str) -> bool:
    return bool(RETRYABLE_RE.search(stderr or ""))


def _run_kube_ls(runner: Runner, args: Sequence[str]) -> CommandResult:
    last = CommandResult(list(args), 1, "", "kube ls was not attempted")
    for attempt in range(KUBE_LS_ATTEMPTS):
        last = runner.run(args, check=False)
        if last.returncode == 0:
            return last
        if attempt + 1 == KUBE_LS_ATTEMPTS or not _retryable(last.stderr):
            return last
    return last


def list_kube_clusters(
    entry: ProxyEntry, child: str, runner: Runner
) -> list[str]:
    attempts = [kube_ls_args(entry, child)]
    if proxy_host(child) == proxy_host(entry.proxy):
        attempts.append(kube_ls_proxy_args(entry))

    last_error = ""
    for args in attempts:
        result = _run_kube_ls(runner, args)
        if result.returncode == 0:
            return parse_kube_ls(result.stdout)
        last_error = result.stderr.strip() or f"exit {result.returncode}"
    print(f"  ! kube ls failed for {child}: {last_error}", file=sys.stderr)
    return []


def list_kube_clusters_all(runner: Runner) -> list[KubeListing] | None:
    result = _run_kube_ls(runner, kube_ls_all_args())
    if result.returncode != 0:
        detail = result.stderr.strip() or f"exit {result.returncode}"
        print(f"  ! kube ls --all failed: {detail}", file=sys.stderr)
        return None
    if result.stderr.strip():
        for line in result.stderr.splitlines():
            text = line.strip()
            if text:
                print(f"  ! {text}", file=sys.stderr)
    return parse_kube_listings(result.stdout)


def current_contexts(runner: Runner) -> set[str]:
    return parse_contexts(runner.run(context_list_args()).stdout)


def _add_target(
    targets: list[KubeTarget],
    seen: set[tuple[str, str, str]],
    entry: ProxyEntry,
    child: str,
    kube_cluster: str,
) -> None:
    key = (entry.proxy, child, kube_cluster)
    if key in seen:
        return
    seen.add(key)
    targets.append(
        KubeTarget(
            proxy=entry.proxy,
            user=entry.user,
            child=child,
            kube_cluster=kube_cluster,
            auth=entry.auth,
            port=entry.port,
        )
    )


def collect_targets(
    entries: Sequence[ProxyEntry], runner: Runner
) -> list[KubeTarget]:
    targets: list[KubeTarget] = []
    seen: set[tuple[str, str, str]] = set()
    covered: set[tuple[str, str]] = set()
    print("\nListing kube clusters")

    listings = list_kube_clusters_all(runner)
    if listings:
        grouped: dict[str, list[str]] = {}
        for listing in listings:
            matched = match_listing(entries, listing)
            if matched is None:
                continue
            entry, child = matched
            covered.add((entry.proxy, child))
            _add_target(targets, seen, entry, child, listing.name)
            names = grouped.setdefault(child, [])
            if listing.name not in names:
                names.append(listing.name)
        for child, names in grouped.items():
            print(f"  {child}: {', '.join(names)}")

    for entry in entries:
        for child in entry.children:
            if (entry.proxy, child) in covered:
                continue
            clusters = list_kube_clusters(entry, child, runner)
            print(f"  {child}: {', '.join(clusters) or '(none)'}")
            if clusters:
                covered.add((entry.proxy, child))
            for kube_cluster in clusters:
                _add_target(targets, seen, entry, child, kube_cluster)
    return targets


def apply_action(
    action: Action, runner: Runner, *, dry_run: bool
) -> str:
    target = action.target
    desired = target.desired_context

    if action.kind == "skip":
        print(f"  skip  {desired}  ({action.reason})")
        return "skipped"

    if action.kind == "rename":
        source = action.source_context or target.tsh_context
        print(f"  rename  {source} -> {desired}")
        if not dry_run:
            runner.run(rename_args(source, desired))
        return "renamed"

    print(f"  login  {target.child}/{target.kube_cluster}")
    if dry_run:
        print(f"  rename  {target.tsh_context} -> {desired}")
        return "logged_in"

    runner.run(kube_login_args(target), interactive=True)
    contexts = current_contexts(runner)
    source = _context_to_rename(target, contexts)
    if source is None:
        if desired in contexts:
            print(f"  skip  {desired}  (already named after login)")
            return "logged_in"
        print(
            f"  ! {target.kube_cluster}: login succeeded but context not found",
            file=sys.stderr,
        )
        return "failed"

    if source == desired:
        print(f"  skip  {desired}  (already named after login)")
        return "logged_in"

    if desired in contexts:
        print(
            f"  skip  rename {source} -> {desired}  "
            "(desired name already exists)"
        )
        return "logged_in"

    print(f"  rename  {source} -> {desired}")
    runner.run(rename_args(source, desired))
    return "logged_in"


def _context_to_rename(target: KubeTarget, contexts: set[str]) -> str | None:
    if target.tsh_context in contexts:
        return target.tsh_context
    suffix = f"-{target.kube_cluster}"
    matches = [name for name in contexts if name.endswith(suffix)]
    if len(matches) == 1:
        return matches[0]
    if target.desired_context in contexts:
        return target.desired_context
    return None


def sync(
    config_path: Path,
    *,
    dry_run: bool = False,
    runner: Runner | None = None,
) -> int:
    require_binaries()
    entries = load_config(config_path)
    runner = runner or Runner()

    login_failures = 0
    if dry_run:
        print("Dry run: sessions will not be refreshed, contexts will not change\n")
    else:
        login_failures = refresh_sessions(entries, runner)

    contexts = current_contexts(runner)
    targets = collect_targets(entries, runner)
    if not targets:
        print("\nNo kube clusters found after login.")
        return 1

    actions = plan_actions(targets, contexts)
    pending = [action for action in actions if action.kind != "skip"]

    print("\nkubectl contexts")
    if not pending:
        print("  all expected clusters already present; nothing else to do")
        return 1 if login_failures else 0

    counts = {"skipped": 0, "renamed": 0, "logged_in": 0, "failed": 0}
    for action in actions:
        try:
            result = apply_action(action, runner, dry_run=dry_run)
        except CommandError as exc:
            print(f"  ! {exc}", file=sys.stderr)
            counts["failed"] += 1
            continue
        counts[result] += 1

    print(
        "\nDone. "
        f"login={counts['logged_in']} "
        f"rename={counts['renamed']} "
        f"skip={counts['skipped']} "
        f"fail={counts['failed']}"
    )
    return 1 if counts["failed"] or login_failures else 0
