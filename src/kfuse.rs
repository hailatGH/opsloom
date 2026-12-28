//! Rust implementation of the kubeconfig merger.

use std::{
    collections::HashSet,
    ffi::OsString,
    fs,
    path::{Path, PathBuf},
    time::{SystemTime, UNIX_EPOCH},
};

use anyhow::{Context, Result, bail};
use clap::Parser;
use serde_yaml::{Mapping, Value};

#[derive(Debug, Parser)]
#[command(name = "kfuse", about = "Fuse kubeconfig files into ~/.kube/config")]
struct Args {
    /// Kubeconfig files to merge.
    #[arg(required = true)]
    kubeconfig: Vec<PathBuf>,
    /// Keep existing entries and add or update entries from the inputs.
    #[arg(long)]
    append: bool,
    /// Show the merged config without writing it.
    #[arg(long)]
    dry_run: bool,
    /// Create a backup before writing (the default).
    #[arg(long, conflicts_with = "no_backup")]
    backup: bool,
    /// Do not create a backup before writing.
    #[arg(long, conflicts_with = "backup")]
    no_backup: bool,
}

pub fn run(raw: &[OsString]) -> Result<u8> {
    let args =
        Args::try_parse_from(std::iter::once(OsString::from("kfuse")).chain(raw.iter().cloned()))?;
    let home = std::env::var_os("HOME").context("HOME is not set")?;
    let kube_dir = PathBuf::from(&home).join(".kube");
    let config_path = kube_dir.join("config");
    let backup_dir = PathBuf::from(home).join(".local/share/kfuse/backups");

    let mut merged = if args.append {
        read_existing(&config_path).unwrap_or_else(empty_config)
    } else {
        empty_config()
    };
    for key in ["clusters", "contexts", "users"] {
        merged
            .entry(s(key))
            .or_insert_with(|| Value::Sequence(Vec::new()));
    }

    for path in &args.kubeconfig {
        println!("Loading kubeconfig from: {}", path.display());
        let config = load_config(path)?;
        for key in ["clusters", "contexts", "users"] {
            let incoming = sequence(&config, key);
            let entries = if key == "contexts" && incoming.is_empty() {
                synthesize_contexts(&config)
            } else {
                incoming.to_vec()
            };
            for item in entries {
                upsert(&mut merged, key, item, args.append)?;
            }
        }
        let current = config
            .get(s("current-context"))
            .cloned()
            .unwrap_or(Value::Null);
        if !current.is_null() && merged.get(s("current-context")).is_none_or(Value::is_null) {
            merged.insert(s("current-context"), current);
        }
    }

    summary(&merged);
    if args.dry_run {
        println!("\n[DRY RUN MODE] - No changes will be written to disk\n");
        println!("{}", serde_yaml::to_string(&merged)?);
        return Ok(0);
    }

    fs::create_dir_all(&kube_dir).with_context(|| format!("creating {}", kube_dir.display()))?;
    migrate_backups(&kube_dir, &backup_dir)?;
    if (args.backup || !args.no_backup) && config_path.exists() {
        fs::create_dir_all(&backup_dir)?;
        set_dir_mode(&backup_dir, 0o700)?;
        let stamp = SystemTime::now().duration_since(UNIX_EPOCH)?;
        let backup = backup_dir.join(format!(
            "config.{}.{:09}",
            stamp.as_secs(),
            stamp.subsec_nanos()
        ));
        fs::copy(&config_path, &backup)
            .with_context(|| format!("backing up {}", config_path.display()))?;
        set_file_mode(&backup, 0o600)?;
        println!("✓ Backup created: {}", backup.display());
    }
    let output = serde_yaml::to_string(&merged)?;
    fs::write(&config_path, output)
        .with_context(|| format!("writing {}", config_path.display()))?;
    set_file_mode(&config_path, 0o600)?;
    println!("\n✓ Merged kubeconfig saved to: {}", config_path.display());
    Ok(0)
}

fn s(value: &str) -> Value {
    Value::String(value.to_owned())
}

fn empty_config() -> Mapping {
    let mut map = Mapping::new();
    map.insert(s("apiVersion"), s("v1"));
    map.insert(s("kind"), s("Config"));
    for key in ["clusters", "contexts", "users"] {
        map.insert(s(key), Value::Sequence(Vec::new()));
    }
    map.insert(s("current-context"), Value::Null);
    map
}

fn load_config(path: &Path) -> Result<Mapping> {
    let expanded = expand_home(path);
    let text =
        fs::read_to_string(&expanded).with_context(|| format!("reading {}", expanded.display()))?;
    let value: Value = serde_yaml::from_str(&text)
        .with_context(|| format!("parsing YAML in {}", expanded.display()))?;
    let map = value
        .as_mapping()
        .context("kubeconfig root must be a mapping")?
        .clone();
    for key in ["clusters", "contexts", "users"] {
        if !map.contains_key(s(key)) {
            bail!("{} is missing required key '{key}'", expanded.display());
        }
    }
    Ok(map)
}

fn read_existing(path: &Path) -> Option<Mapping> {
    let text = fs::read_to_string(path).ok()?;
    match serde_yaml::from_str::<Value>(&text).ok()? {
        Value::Mapping(map) => Some(map),
        Value::Null => None,
        _ => {
            eprintln!("Warning: existing kubeconfig root is not a mapping; starting fresh");
            None
        }
    }
}

fn sequence<'a>(map: &'a Mapping, key: &str) -> &'a [Value] {
    map.get(s(key))
        .and_then(Value::as_sequence)
        .map(Vec::as_slice)
        .unwrap_or(&[])
}

fn named(item: &Value) -> Option<&str> {
    item.as_mapping()?
        .get(s("name"))?
        .as_str()
        .filter(|name| !name.is_empty())
}

fn synthesize_contexts(config: &Mapping) -> Vec<Value> {
    let clusters: Vec<_> = sequence(config, "clusters")
        .iter()
        .filter(|v| named(v).is_some())
        .collect();
    let users: Vec<_> = sequence(config, "users")
        .iter()
        .filter(|v| named(v).is_some())
        .collect();
    if clusters.is_empty() || users.is_empty() {
        eprintln!("  ⚠ No contexts found and cannot synthesize (need cluster + user)");
        return Vec::new();
    }
    let pairs: Vec<_> = if users.len() == 1 {
        clusters.iter().map(|c| (*c, users[0])).collect()
    } else {
        if clusters.len() != users.len() {
            eprintln!(
                "  ⚠ Cluster/user count mismatch ({} vs {}); pairing {}",
                clusters.len(),
                users.len(),
                clusters.len().min(users.len())
            );
        }
        clusters
            .iter()
            .zip(users.iter())
            .map(|(c, u)| (*c, *u))
            .collect()
    };
    let current = config
        .get(s("current-context"))
        .and_then(Value::as_str)
        .unwrap_or("");
    let mut seen = HashSet::new();
    pairs
        .into_iter()
        .enumerate()
        .map(|(index, (cluster, user))| {
            let cluster_name = named(cluster).unwrap_or_default();
            let user_name = named(user).unwrap_or_default();
            let base = if index == 0 && !current.is_empty() {
                current.to_owned()
            } else {
                cluster_name
                    .strip_suffix("-cluster")
                    .filter(|x| !x.is_empty())
                    .unwrap_or(cluster_name)
                    .to_owned()
            };
            let mut name = base.clone();
            let mut suffix = 2;
            while !seen.insert(name.clone()) {
                name = format!("{base}-{suffix}");
                suffix += 1;
            }
            let mut context = Mapping::new();
            context.insert(s("cluster"), s(cluster_name));
            context.insert(s("user"), s(user_name));
            let mut entry = Mapping::new();
            entry.insert(s("name"), s(&name));
            entry.insert(s("context"), Value::Mapping(context));
            println!("  ⚠ Synthesized missing context: {name} ({cluster_name} + {user_name})");
            Value::Mapping(entry)
        })
        .collect()
}

fn upsert(merged: &mut Mapping, key: &str, item: Value, append: bool) -> Result<()> {
    let Some(name) = named(&item).map(str::to_owned) else {
        return Ok(());
    };
    let list = merged
        .entry(s(key))
        .or_insert_with(|| Value::Sequence(Vec::new()));
    if !list.is_sequence() {
        *list = Value::Sequence(Vec::new());
    }
    let values = list.as_sequence_mut().expect("sequence initialized");
    if let Some(index) = values.iter().position(|v| named(v) == Some(name.as_str())) {
        if append && values[index] == item {
            println!("  ⊘ Skipping duplicate {}: {name}", label(key));
            return Ok(());
        }
        println!("  ↻ Updated {}: {name}", label(key));
        values.remove(index);
    } else {
        println!("  ✓ Added {}: {name}", label(key));
    }
    values.push(item);
    Ok(())
}

fn label(key: &str) -> &'static str {
    match key {
        "clusters" => "cluster",
        "contexts" => "context",
        _ => "user",
    }
}

fn migrate_backups(kube_dir: &Path, backup_dir: &Path) -> Result<()> {
    let Ok(entries) = fs::read_dir(kube_dir) else {
        return Ok(());
    };
    let mut old = entries
        .filter_map(|entry| entry.ok().map(|e| e.path()))
        .filter(|p| {
            p.is_file()
                && p.file_name()
                    .and_then(|n| n.to_str())
                    .is_some_and(|n| n.starts_with("config.backup."))
        })
        .collect::<Vec<_>>();
    old.sort();
    if old.is_empty() {
        return Ok(());
    }
    fs::create_dir_all(backup_dir)?;
    set_dir_mode(backup_dir, 0o700)?;
    for source in old {
        let destination =
            backup_dir.join(source.file_name().context("backup path has no filename")?);
        fs::rename(&source, &destination)
            .with_context(|| format!("moving {}", source.display()))?;
        set_file_mode(&destination, 0o600)?;
        println!(
            "✓ Moved leftover backup out of ~/.kube: {}",
            destination.display()
        );
    }
    Ok(())
}

fn summary(config: &Mapping) {
    println!(
        "\n============================================================\nMERGED KUBECONFIG SUMMARY\n============================================================"
    );
    for key in ["clusters", "contexts", "users"] {
        let entries = sequence(config, key);
        println!("\n{} ({}):", label_plural(key), entries.len());
        for entry in entries {
            if let Some(name) = named(entry) {
                println!("  - {name}");
            }
        }
    }
    match config.get(s("current-context")).and_then(Value::as_str) {
        Some(current) => println!("\nCurrent Context: {current}"),
        None => println!("\nCurrent Context: None (you may need to set one)"),
    }
    println!("============================================================");
}

fn label_plural(key: &str) -> &'static str {
    match key {
        "clusters" => "Clusters",
        "contexts" => "Contexts",
        _ => "Users",
    }
}

fn expand_home(path: &Path) -> PathBuf {
    if path == Path::new("~") {
        return std::env::var_os("HOME")
            .map(PathBuf::from)
            .unwrap_or_else(|| path.to_path_buf());
    }
    if let Ok(rest) = path.strip_prefix("~/") {
        if let Some(home) = std::env::var_os("HOME") {
            return PathBuf::from(home).join(rest);
        }
    }
    path.to_path_buf()
}

#[cfg(unix)]
fn set_file_mode(path: &Path, mode: u32) -> Result<()> {
    use std::os::unix::fs::PermissionsExt;
    fs::set_permissions(path, fs::Permissions::from_mode(mode))?;
    Ok(())
}
#[cfg(not(unix))]
fn set_file_mode(_: &Path, _: u32) -> Result<()> {
    Ok(())
}
#[cfg(unix)]
fn set_dir_mode(path: &Path, mode: u32) -> Result<()> {
    set_file_mode(path, mode)
}
#[cfg(not(unix))]
fn set_dir_mode(_: &Path, _: u32) -> Result<()> {
    Ok(())
}
