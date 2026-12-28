//! Teleport and kubectl context bootstrap.

use std::{
    collections::{BTreeSet, HashSet},
    ffi::OsString,
    path::PathBuf,
    process::Command,
};

use anyhow::{Context, Result, bail};
use clap::Parser;
use serde_json::Value as JsonValue;
use serde_yaml::Value;

#[derive(Debug, Parser)]
#[command(
    name = "tshctx",
    about = "Refresh Teleport sessions and configure Kubernetes contexts"
)]
struct Args {
    #[arg(long, short = 'c', default_value = "conf.yaml")]
    config: PathBuf,
    #[arg(long)]
    dry_run: bool,
}

#[derive(Clone)]
struct Proxy {
    proxy: String,
    user: String,
    children: Vec<String>,
    auth: String,
    port: u16,
}
#[derive(Clone)]
struct Target {
    proxy: Proxy,
    child: String,
    cluster: String,
}

pub fn run(raw: &[OsString]) -> Result<u8> {
    let args =
        Args::try_parse_from(std::iter::once(OsString::from("tshctx")).chain(raw.iter().cloned()))?;
    for tool in ["tsh", "kubectl"] {
        if !available(tool) {
            bail!("required command not on PATH: {tool}");
        }
    }
    let proxies = load_config(&args.config)?;
    let mut login_failed = false;
    if args.dry_run {
        println!("Dry run: sessions will not be refreshed, contexts will not change\n");
    } else {
        println!("Refreshing Teleport sessions");
        for proxy in &proxies {
            println!("\n== {}  user={}", proxy.proxy, proxy.user);
            for child in &proxy.children {
                let status = Command::new("tsh")
                    .args([
                        "login",
                        &format!("--proxy={}:{}", proxy.proxy, proxy.port),
                        &format!("--auth={}", proxy.auth),
                        &format!("--user={}", proxy.user),
                        child,
                    ])
                    .status();
                if !status.is_ok_and(|s| s.success()) {
                    eprintln!("  ! login failed for {child}");
                    login_failed = true;
                }
            }
        }
    }
    let contexts = current_contexts()?;
    let targets = collect_targets(&proxies)?;
    if targets.is_empty() {
        println!("\nNo kube clusters found after login.");
        return Ok(1);
    }
    let mut seen = HashSet::new();
    let mut failed = 0usize;
    let mut logged_in = 0usize;
    let mut renamed = 0usize;
    let mut skipped = 0usize;
    println!("\nkubectl contexts");
    for target in targets {
        let desired = &target.cluster;
        let prefixed = format!("{}-{desired}", target.child);
        if !seen.insert(desired.clone()) {
            println!("  skip  {desired}  (desired context already used by another cluster)");
            skipped += 1;
            continue;
        }
        if contexts.contains(desired) {
            println!("  skip  {desired}  (already present)");
            skipped += 1;
            continue;
        }
        if contexts.contains(&prefixed) {
            println!("  rename  {prefixed} -> {desired}");
            if !args.dry_run {
                if !Command::new("kubectl")
                    .args(["config", "rename-context", &prefixed, desired])
                    .status()
                    .is_ok_and(|s| s.success())
                {
                    failed += 1;
                    continue;
                }
            }
            renamed += 1;
            continue;
        }
        println!("  login  {}/{}", target.child, target.cluster);
        if args.dry_run {
            println!("  rename  {prefixed} -> {desired}");
            logged_in += 1;
            continue;
        }
        let status = Command::new("tsh")
            .args([
                "kube",
                "login",
                &format!("--proxy={}:{}", target.proxy.proxy, target.proxy.port),
                &format!("--cluster={}", target.child),
                &target.cluster,
            ])
            .status();
        if !status.is_ok_and(|s| s.success()) {
            eprintln!("  ! kube login failed for {}", target.cluster);
            failed += 1;
            continue;
        }
        let updated_contexts = current_contexts()?;
        let source = if updated_contexts.contains(&prefixed) {
            Some(prefixed)
        } else {
            updated_contexts
                .iter()
                .find(|name| name.ends_with(&format!("-{}", target.cluster)))
                .cloned()
        };
        if let Some(source) =
            source.filter(|source| source != desired && !updated_contexts.contains(desired))
        {
            println!("  rename  {source} -> {desired}");
            if !Command::new("kubectl")
                .args(["config", "rename-context", &source, desired])
                .status()
                .is_ok_and(|s| s.success())
            {
                failed += 1;
                continue;
            }
        }
        logged_in += 1;
    }
    println!("\nDone. login={logged_in} rename={renamed} skip={skipped} fail={failed}");
    Ok(if failed > 0 || login_failed { 1 } else { 0 })
}

fn available(name: &str) -> bool {
    Command::new("sh")
        .args(["-c", "command -v \"$1\" >/dev/null 2>&1", "sh", name])
        .status()
        .is_ok_and(|s| s.success())
}

fn load_config(path: &PathBuf) -> Result<Vec<Proxy>> {
    let text = std::fs::read_to_string(path)
        .with_context(|| format!("config not found: {}", path.display()))?;
    let value: Value = serde_yaml::from_str(&text).context("parsing Teleport config YAML")?;
    let list = if let Some(proxies) = value.get("proxies") {
        proxies.as_sequence()
    } else {
        value.as_sequence()
    }
    .context("conf.yaml must be a non-empty list of proxy entries")?;
    if list.is_empty() {
        bail!("conf.yaml must be a non-empty list of proxy entries");
    }
    list.iter()
        .enumerate()
        .map(|(index, item)| {
            let proxy = item
                .get("proxy")
                .and_then(Value::as_str)
                .unwrap_or("")
                .trim()
                .to_owned();
            let user = item
                .get("user")
                .and_then(Value::as_str)
                .unwrap_or("")
                .trim()
                .to_owned();
            if proxy.is_empty() {
                bail!("entry {} is missing proxy", index + 1);
            }
            if user.is_empty() {
                bail!("entry {} is missing user", index + 1);
            }
            let child_value = item.get("childs").or_else(|| item.get("children"));
            let mut children = if let Some(value) = child_value {
                if let Some(child) = value.as_str() {
                    vec![child.to_owned()]
                } else {
                    value
                        .as_sequence()
                        .context("childs must be a non-empty list")?
                        .iter()
                        .filter_map(Value::as_str)
                        .map(str::to_owned)
                        .collect()
                }
            } else {
                vec![proxy.clone()]
            };
            children.retain(|child| !child.trim().is_empty());
            children.dedup();
            if children.is_empty() {
                bail!("{proxy}: childs must be a non-empty list");
            }
            let port = item.get("port").and_then(Value::as_u64).unwrap_or(443) as u16;
            let auth = item
                .get("auth")
                .and_then(Value::as_str)
                .filter(|s| !s.is_empty())
                .unwrap_or("local")
                .to_owned();
            Ok(Proxy {
                proxy,
                user,
                children,
                auth,
                port,
            })
        })
        .collect()
}

fn current_contexts() -> Result<BTreeSet<String>> {
    let output = Command::new("kubectl")
        .args(["config", "get-contexts", "-o", "name"])
        .output()
        .context("could not start kubectl")?;
    if !output.status.success() {
        bail!(
            "kubectl config get-contexts failed: {}",
            String::from_utf8_lossy(&output.stderr).trim()
        );
    }
    Ok(String::from_utf8_lossy(&output.stdout)
        .lines()
        .map(strip_ansi)
        .map(|line| line.trim().to_owned())
        .filter(|line| !line.is_empty())
        .collect())
}

fn collect_targets(proxies: &[Proxy]) -> Result<Vec<Target>> {
    println!("\nListing kube clusters");
    let all = Command::new("tsh")
        .args(["kube", "ls", "--all", "--format=json"])
        .output();
    let mut result = Vec::new();
    let mut covered = HashSet::new();
    if let Ok(output) = all {
        if output.status.success() {
            if let Ok(value) = serde_json::from_slice::<JsonValue>(&output.stdout) {
                let items = value
                    .as_array()
                    .or_else(|| value.get("items").and_then(JsonValue::as_array))
                    .or_else(|| value.get("clusters").and_then(JsonValue::as_array));
                if let Some(items) = items {
                    for item in items {
                        let name = item
                            .get("kube_cluster_name")
                            .and_then(JsonValue::as_str)
                            .or_else(|| {
                                item.get("kube_cluster")
                                    .and_then(|v| v.get("name"))
                                    .and_then(JsonValue::as_str)
                            })
                            .or_else(|| item.get("name").and_then(JsonValue::as_str));
                        let child = item
                            .get("cluster")
                            .or_else(|| item.get("teleport_cluster"))
                            .and_then(JsonValue::as_str);
                        let proxy_host = item.get("proxy").and_then(JsonValue::as_str).map(host);
                        if let (Some(name), Some(child)) = (name, child) {
                            if let Some(proxy) = proxies.iter().find(|p| {
                                p.children.iter().any(|c| c == child)
                                    && proxy_host.as_deref().is_none_or(|h| h == host(&p.proxy))
                            }) {
                                result.push(Target {
                                    proxy: proxy.clone(),
                                    child: child.to_owned(),
                                    cluster: name.to_owned(),
                                });
                                covered.insert((proxy.proxy.clone(), child.to_owned()));
                            }
                        }
                    }
                }
            }
        }
    }
    for proxy in proxies {
        for child in &proxy.children {
            if covered.contains(&(proxy.proxy.clone(), child.clone())) {
                continue;
            }
            let output = Command::new("tsh")
                .args([
                    "kube",
                    "ls",
                    &format!("--proxy={}:{}", proxy.proxy, proxy.port),
                    &format!("--cluster={child}"),
                    "--format=json",
                ])
                .output();
            if let Ok(output) = output {
                let clusters: Vec<String> = if output.status.success() {
                    serde_json::from_slice::<JsonValue>(&output.stdout)
                        .ok()
                        .and_then(|v| v.as_array().cloned())
                        .unwrap_or_default()
                        .iter()
                        .filter_map(|v| {
                            v.as_str()
                                .or_else(|| v.get("kube_cluster_name").and_then(JsonValue::as_str))
                                .or_else(|| v.get("name").and_then(JsonValue::as_str))
                                .map(str::to_owned)
                        })
                        .collect()
                } else {
                    Vec::new()
                };
                println!(
                    "  {child}: {}",
                    if clusters.is_empty() {
                        "(none)".to_owned()
                    } else {
                        clusters.join(", ")
                    }
                );
                for cluster in clusters {
                    result.push(Target {
                        proxy: proxy.clone(),
                        child: child.clone(),
                        cluster,
                    });
                }
            }
        }
    }
    Ok(result)
}

fn host(value: &str) -> String {
    value
        .trim()
        .trim_start_matches("https://")
        .trim_start_matches("http://")
        .split('/')
        .next()
        .unwrap_or("")
        .split(':')
        .next()
        .unwrap_or("")
        .to_ascii_lowercase()
}
fn strip_ansi(line: &str) -> String {
    let mut output = String::new();
    let mut escape = false;
    for ch in line.chars() {
        if escape {
            if ch.is_ascii_alphabetic() {
                escape = false;
            }
            continue;
        }
        if ch == '\u{1b}' {
            escape = true;
            continue;
        }
        output.push(ch);
    }
    output
}
