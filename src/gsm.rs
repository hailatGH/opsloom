//! Google Secret Manager label commands, using the authenticated gcloud CLI.

use std::{collections::BTreeMap, ffi::OsString, fs, path::PathBuf, process::Command};

use anyhow::{Context, Result, bail};
use clap::Parser;
use serde_json::{Map, Value, json};

#[derive(Debug, Parser)]
#[command(
    name = "gsm-export",
    about = "Export Google Secret Manager labels to JSON"
)]
struct ExportArgs {
    #[arg(long)]
    project_id: String,
    #[arg(long, default_value = "gsm/secrets.json")]
    output: PathBuf,
}

#[derive(Debug, Parser)]
#[command(name = "gsm-labels", about = "Update Secret Manager labels from JSON")]
struct LabelsArgs {
    #[arg(long)]
    project_id: String,
    #[arg(long)]
    secret_id: Option<String>,
    #[arg(long, default_value = "gsm/secrets.json")]
    file: PathBuf,
    #[arg(long)]
    dry_run: bool,
}

pub fn export(raw: &[OsString]) -> Result<u8> {
    let args = ExportArgs::try_parse_from(
        std::iter::once(OsString::from("gsm-export")).chain(raw.iter().cloned()),
    )?;
    let output = gcloud_json(&[
        "secrets",
        "list",
        "--project",
        &args.project_id,
        "--format=json",
    ])?;
    let secrets = output
        .as_array()
        .context("gcloud returned an unexpected secret list")?;
    let payload: Vec<Value> = secrets
        .iter()
        .filter_map(|secret| {
            let name = secret.get("name")?.as_str()?;
            let id = name.rsplit('/').next()?;
            let labels = normalize_labels(secret.get("labels").and_then(Value::as_object));
            Some(json!({"key": id, "labels": labels}))
        })
        .collect();
    let path = if args.output.is_absolute() {
        args.output
    } else {
        std::env::current_dir()?.join(args.output)
    };
    fs::write(
        &path,
        format!("{}\n", serde_json::to_string_pretty(&payload)?),
    )
    .with_context(|| format!("writing {}", path.display()))?;
    println!("Saved {} secrets to {}", payload.len(), path.display());
    Ok(0)
}

pub fn labels(raw: &[OsString]) -> Result<u8> {
    let args = LabelsArgs::try_parse_from(
        std::iter::once(OsString::from("gsm-labels")).chain(raw.iter().cloned()),
    )?;
    let text = fs::read_to_string(&args.file)
        .with_context(|| format!("reading {}", args.file.display()))?;
    let payload: Value = serde_json::from_str(&text).context("parsing labels JSON")?;
    let definitions = payload
        .as_array()
        .context("definitions file must contain a JSON array")?;
    let mut desired = BTreeMap::new();
    for item in definitions {
        if let Some(key) = item.get("key").and_then(Value::as_str) {
            let labels = item
                .get("labels")
                .and_then(Value::as_object)
                .map(to_gcp_labels)
                .unwrap_or_default();
            if !key.is_empty() {
                desired.insert(key.to_owned(), labels);
            }
        }
    }
    let secrets: Vec<Value> = if let Some(secret_id) = args.secret_id.as_deref() {
        vec![gcloud_json(&[
            "secrets",
            "describe",
            secret_id,
            "--project",
            &args.project_id,
            "--format=json",
        ])?]
    } else {
        let result = gcloud_json(&[
            "secrets",
            "list",
            "--project",
            &args.project_id,
            "--format=json",
        ])?;
        result
            .as_array()
            .context("gcloud returned an unexpected secret list")?
            .clone()
    };

    println!(
        "Fetching {} secret(s) for project: {}",
        secrets.len(),
        args.project_id
    );
    for (index, secret) in secrets.iter().enumerate() {
        let Some(name) = secret.get("name").and_then(Value::as_str) else {
            continue;
        };
        let Some(id) = name.rsplit('/').next() else {
            continue;
        };
        println!("\n[{}] Processing secret: {id}", index + 1);
        let Some(target) = desired.get(id) else {
            println!(
                "  No local definition found in {} for {id}; skipping.",
                args.file.display()
            );
            continue;
        };
        if target.is_empty() {
            println!("  No local labels for {id}; skipping.");
            continue;
        }
        let current = secret
            .get("labels")
            .and_then(Value::as_object)
            .cloned()
            .unwrap_or_default();
        println!("  current labels: {}", Value::Object(current.clone()));
        println!("  target labels:  {}", Value::Object(target.clone()));
        print_diff(&current, target);
        if args.dry_run {
            println!("  [DRY RUN] No changes were applied.");
            continue;
        }
        let target_arg = labels_arg(target)?;
        let remove_arg = current
            .keys()
            .filter(|key| !target.contains_key(*key))
            .cloned()
            .collect::<Vec<_>>()
            .join(",");
        let mut command = Command::new("gcloud");
        command.args(["secrets", "update", id, "--project", &args.project_id]);
        if !target_arg.is_empty() {
            command.args(["--update-labels", &target_arg]);
        }
        if !remove_arg.is_empty() {
            command.args(["--remove-labels", &remove_arg]);
        }
        let status = command.status().context("could not start gcloud")?;
        if !status.success() {
            eprintln!("  Failed to update labels for {id}");
            continue;
        }
        println!("  Successfully updated labels for {id}");
    }
    println!("\nDone. Processed {} secrets.", secrets.len());
    Ok(0)
}

fn gcloud_json(args: &[&str]) -> Result<Value> {
    let output = Command::new("gcloud")
        .args(args)
        .output()
        .context("could not start gcloud; install Google Cloud CLI and authenticate with gcloud")?;
    if !output.status.success() {
        bail!(
            "gcloud failed: {}",
            String::from_utf8_lossy(&output.stderr).trim()
        );
    }
    serde_json::from_slice(&output.stdout).context("parsing gcloud JSON output")
}

fn normalize_labels(labels: Option<&Map<String, Value>>) -> Map<String, Value> {
    labels
        .map(|values| {
            values
                .iter()
                .map(|(key, value)| {
                    let converted = match value
                        .as_str()
                        .map(str::trim)
                        .map(str::to_ascii_lowercase)
                        .as_deref()
                    {
                        Some("true") => Value::Bool(true),
                        Some("false") => Value::Bool(false),
                        _ => value.clone(),
                    };
                    (key.clone(), converted)
                })
                .collect()
        })
        .unwrap_or_default()
}

fn to_gcp_labels(labels: &Map<String, Value>) -> Map<String, Value> {
    labels
        .iter()
        .filter_map(|(key, value)| {
            let key = key.trim();
            if key.is_empty() {
                return None;
            }
            let value = match value {
                Value::Bool(v) => {
                    if *v {
                        "true".to_owned()
                    } else {
                        "false".to_owned()
                    }
                }
                Value::String(v) if v.trim().eq_ignore_ascii_case("true") => "true".to_owned(),
                Value::String(v) if v.trim().eq_ignore_ascii_case("false") => "false".to_owned(),
                Value::String(v) => v.clone(),
                other => other.to_string(),
            };
            Some((key.to_owned(), Value::String(value)))
        })
        .collect()
}

fn labels_arg(labels: &Map<String, Value>) -> Result<String> {
    let mut values = Vec::new();
    for (key, value) in labels {
        let value = value.as_str().unwrap_or_default();
        if key.chars().any(|c| c == ',' || c == '=') || value.chars().any(|c| c == ',' || c == '=')
        {
            bail!("GCP label keys and values cannot contain ',' or '=': {key}");
        }
        values.push(format!("{key}={value}"));
    }
    Ok(values.join(","))
}

fn print_diff(current: &Map<String, Value>, target: &Map<String, Value>) {
    let added: Vec<_> = target
        .keys()
        .filter(|key| !current.contains_key(*key))
        .cloned()
        .collect();
    let removed: Vec<_> = current
        .keys()
        .filter(|key| !target.contains_key(*key))
        .cloned()
        .collect();
    let changed: Vec<_> = target
        .keys()
        .filter(|key| current.get(*key).is_some_and(|v| v != &target[*key]))
        .cloned()
        .collect();
    if added.is_empty() && removed.is_empty() && changed.is_empty() {
        println!("  labels unchanged");
        return;
    }
    if !added.is_empty() {
        println!(
            "  + added: {}",
            added
                .iter()
                .map(|k| format!("{k}={}", target[k].as_str().unwrap_or_default()))
                .collect::<Vec<_>>()
                .join(", ")
        );
    }
    if !removed.is_empty() {
        println!(
            "  - removed: {}",
            removed
                .iter()
                .map(|k| format!("{k}={}", current[k].as_str().unwrap_or_default()))
                .collect::<Vec<_>>()
                .join(", ")
        );
    }
    if !changed.is_empty() {
        println!(
            "  ~ changed: {}",
            changed
                .iter()
                .map(|k| format!(
                    "{k}:{}->{}",
                    current[k].as_str().unwrap_or_default(),
                    target[k].as_str().unwrap_or_default()
                ))
                .collect::<Vec<_>>()
                .join(", ")
        );
    }
}
