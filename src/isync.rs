//! CSV and Infisical synchronization implemented in Rust around the Infisical CLI.

use std::{
    collections::{BTreeMap, BTreeSet, HashMap},
    ffi::OsString,
    fs,
    path::PathBuf,
    process::Command,
    time::{SystemTime, UNIX_EPOCH},
};

use anyhow::{Context, Result, bail};
use clap::Parser;
use serde_json::Value;

const PLACEHOLDER: &str = "CHANGE_ME";
const RESERVED: &[&str] = &[
    "secret key",
    "key",
    "secret path",
    "path",
    "secret comment",
    "comment",
    "comments",
    "description",
];

#[derive(Debug, Parser)]
#[command(
    name = "isync",
    about = "Bidirectionally sync secrets between a CSV and Infisical"
)]
struct Args {
    #[arg(long)]
    csv: PathBuf,
    #[arg(long, default_value = "")]
    project_id: String,
    #[arg(long, default_value = "https://app.infisical.com")]
    domain: String,
    #[arg(long, default_value = "")]
    token: String,
    #[arg(long)]
    skip_empty: bool,
    #[arg(long, default_value = PLACEHOLDER)]
    placeholder: String,
    #[arg(long)]
    dry_run: bool,
}

pub fn run(raw: &[OsString]) -> Result<u8> {
    let args =
        Args::try_parse_from(std::iter::once(OsString::from("isync")).chain(raw.iter().cloned()))?;
    if !args.csv.is_file() {
        bail!("CSV not found: {}", args.csv.display());
    }
    let project = if args.project_id.is_empty() {
        std::env::var("INFISICAL_PROJECT_ID").unwrap_or_default()
    } else {
        args.project_id.clone()
    };
    if project.is_empty() {
        bail!("pass --project-id or set INFISICAL_PROJECT_ID");
    }
    sync_csv(&args, &project)
}

#[derive(Clone)]
struct Row {
    values: Vec<String>,
}
#[derive(Clone, Copy)]
enum Action {
    Push,
    Pull,
    Skip,
}
struct Decision {
    action: Action,
    value: String,
    reason: &'static str,
}

fn sync_csv(args: &Args, project: &str) -> Result<u8> {
    let mut reader = csv::Reader::from_path(&args.csv)
        .with_context(|| format!("reading {}", args.csv.display()))?;
    let headers: Vec<String> = reader.headers()?.iter().map(str::to_owned).collect();
    let mut rows: Vec<Row> = reader
        .records()
        .map(|record| {
            record.map(|r| Row {
                values: r.iter().map(str::to_owned).collect(),
            })
        })
        .collect::<std::result::Result<_, _>>()?;
    if rows.is_empty() {
        bail!("no rows in {}", args.csv.display());
    }
    let env_cols: Vec<(usize, String)> = headers
        .iter()
        .enumerate()
        .filter_map(|(i, h)| {
            let trimmed = h.trim();
            if RESERVED.contains(&trimmed.to_ascii_lowercase().as_str()) {
                None
            } else {
                let slug = trimmed.to_ascii_lowercase().replace(' ', "-");
                (!slug.is_empty()).then_some((i, slug))
            }
        })
        .collect();
    if env_cols.is_empty() {
        bail!("CSV needs environment columns besides KEY/PATH/COMMENT (e.g. PREPROD, PRODUCTION)");
    }

    let common = vec![
        "--domain".to_owned(),
        args.domain.clone(),
        "--projectId".to_owned(),
        project.to_owned(),
    ];
    let mut common = common;
    if !args.token.is_empty() {
        common.extend(["--token".to_owned(), args.token.clone()]);
    }
    let cli = "infisical";
    let mut paths = BTreeSet::new();
    for row in &rows {
        paths.insert(secret_path(&headers, row));
    }

    let mut folder_cache: HashMap<(String, String), BTreeSet<String>> = HashMap::new();
    let mut created_folders = 0usize;
    let mut skipped_folders = 0usize;
    for (_, env) in &env_cols {
        let mut seen = BTreeSet::new();
        for path in &paths {
            for (parent, folder) in folders_for(path) {
                if !seen.insert((parent.clone(), folder.clone())) {
                    continue;
                }
                let key = (env.clone(), parent.clone());
                if !folder_cache.contains_key(&key) {
                    folder_cache.insert(key.clone(), list_folders(cli, &common, env, &parent));
                }
                let existing = folder_cache.get_mut(&key).expect("folder cache inserted");
                if existing.contains(&folder) {
                    skipped_folders += 1;
                    continue;
                }
                let command = vec![
                    "secrets".into(),
                    "folders".into(),
                    "create".into(),
                    format!("--path={parent}"),
                    format!("--name={folder}"),
                    format!("--env={env}"),
                ];
                run_cli(cli, &command, &common, args.dry_run, false)?;
                existing.insert(folder);
                created_folders += 1;
            }
        }
    }

    let mut secret_cache: HashMap<(String, String), HashMap<String, String>> = HashMap::new();
    let mut to_push: BTreeMap<(String, String), Vec<(String, String)>> = BTreeMap::new();
    let (mut created, mut updated, mut unchanged, mut placeholders, mut pulled) =
        (0usize, 0usize, 0usize, 0usize, 0usize);
    let mut csv_changed = false;
    for row in &mut rows {
        let key = cell(&headers, row, &["SECRET KEY", "KEY"]);
        let path = secret_path(&headers, row);
        if key.is_empty() {
            continue;
        }
        for (index, env) in &env_cols {
            let cache_key = (env.clone(), path.clone());
            if !secret_cache.contains_key(&cache_key) {
                secret_cache.insert(cache_key.clone(), list_secrets(cli, &common, env, &path));
            }
            let existing = secret_cache
                .get(&cache_key)
                .and_then(|map| map.get(&key))
                .cloned();
            let csv_value = row.values.get(*index).cloned().unwrap_or_default();
            let decision = decide(
                &csv_value,
                existing.as_deref(),
                args.skip_empty,
                &args.placeholder,
            );
            match decision.action {
                Action::Pull => {
                    if let Some(value) = row.values.get_mut(*index) {
                        *value = decision.value;
                    }
                    csv_changed = true;
                    pulled += 1;
                    println!("+ csv pull {key} {env} {path}");
                }
                Action::Skip => unchanged += 1,
                Action::Push => {
                    to_push
                        .entry((env.clone(), path.clone()))
                        .or_default()
                        .push((key.clone(), decision.value));
                    match decision.reason {
                        "create" => created += 1,
                        "update" => updated += 1,
                        "placeholder" => {
                            created += 1;
                            placeholders += 1;
                        }
                        _ => {}
                    }
                }
            }
        }
    }
    for ((env, path), pairs) in &to_push {
        if pairs.is_empty() {
            continue;
        }
        let stamp = SystemTime::now().duration_since(UNIX_EPOCH)?.as_nanos();
        let file = std::env::temp_dir().join(format!("opsloom-isync-{stamp}.yaml"));
        let mut data = String::new();
        for (key, value) in pairs {
            data.push_str(&format!("{key}: {}\n", yaml_quote(value)));
        }
        fs::write(&file, data)?;
        let command = vec![
            "secrets".into(),
            "set".into(),
            format!("--file={}", file.display()),
            format!("--env={env}"),
            format!("--path={path}"),
        ];
        let result = run_cli(cli, &command, &common, args.dry_run, true);
        let _ = fs::remove_file(file);
        result?;
    }
    if csv_changed {
        if args.dry_run {
            println!("+ would write {pulled} values into {}", args.csv.display());
        } else {
            write_csv(&args.csv, &headers, &rows)?;
            println!(
                "wrote {pulled} values from Infisical into {}",
                args.csv.display()
            );
        }
    }
    println!("folders: created {created_folders}, skipped {skipped_folders} existing");
    println!(
        "secrets: created {created}, updated {updated}, pulled {pulled}, skipped {unchanged} unchanged"
    );
    if placeholders > 0 {
        println!(
            "seeded {placeholders} missing Infisical secrets with {}",
            args.placeholder
        );
    }
    Ok(0)
}

fn decide(csv: &str, infisical: Option<&str>, skip_empty: bool, placeholder: &str) -> Decision {
    let csv_unset = csv.trim().is_empty() || csv.trim() == placeholder;
    let inf_missing = infisical.is_none();
    let inf_value = infisical.unwrap_or("");
    let inf_unset = inf_missing || inf_value.trim().is_empty() || inf_value.trim() == placeholder;
    if !csv_unset {
        if infisical == Some(csv) {
            return Decision {
                action: Action::Skip,
                value: csv.into(),
                reason: "unchanged",
            };
        }
        return Decision {
            action: Action::Push,
            value: csv.into(),
            reason: if inf_missing { "create" } else { "update" },
        };
    }
    if !inf_unset {
        return Decision {
            action: Action::Pull,
            value: inf_value.into(),
            reason: "pull",
        };
    }
    if csv.trim().is_empty() && skip_empty {
        return Decision {
            action: Action::Skip,
            value: csv.into(),
            reason: "skip-empty",
        };
    }
    if inf_missing {
        return Decision {
            action: Action::Push,
            value: placeholder.into(),
            reason: "placeholder",
        };
    }
    Decision {
        action: Action::Skip,
        value: inf_value.into(),
        reason: "unchanged",
    }
}

fn cell(headers: &[String], row: &Row, names: &[&str]) -> String {
    for name in names {
        if let Some(index) = headers
            .iter()
            .position(|header| header.trim().eq_ignore_ascii_case(name))
        {
            return row
                .values
                .get(index)
                .cloned()
                .unwrap_or_default()
                .trim()
                .to_owned();
        }
    }
    String::new()
}

fn secret_path(headers: &[String], row: &Row) -> String {
    let path = cell(headers, row, &["SECRET PATH", "PATH"]);
    if path.is_empty() {
        "/".into()
    } else if path.starts_with('/') {
        path
    } else {
        format!("/{path}")
    }
}

fn folders_for(path: &str) -> Vec<(String, String)> {
    let mut parent = "/".to_owned();
    let mut result = Vec::new();
    for part in path.split('/').filter(|part| !part.is_empty()) {
        result.push((parent.clone(), part.to_owned()));
        parent = if parent == "/" {
            format!("/{part}")
        } else {
            format!("{parent}/{part}")
        };
    }
    result
}

fn list_folders(cli: &str, common: &[String], env: &str, path: &str) -> BTreeSet<String> {
    let args = vec![
        "secrets".into(),
        "folders".into(),
        "get".into(),
        format!("--path={path}"),
        format!("--env={env}"),
        "--output=json".into(),
        "--silent".into(),
    ];
    parse_json(&capture(cli, &args, common))
        .and_then(|v| v.as_array().cloned())
        .unwrap_or_default()
        .into_iter()
        .filter_map(|item| {
            item.get("folderName")
                .and_then(Value::as_str)
                .map(str::to_owned)
        })
        .collect()
}

fn list_secrets(cli: &str, common: &[String], env: &str, path: &str) -> HashMap<String, String> {
    let args = vec![
        "export".into(),
        "--format=json".into(),
        format!("--path={path}"),
        format!("--env={env}"),
        "--expand=false".into(),
        "--include-imports=false".into(),
        "--silent".into(),
    ];
    let Some(value) = parse_json(&capture(cli, &args, common)) else {
        return HashMap::new();
    };
    if let Some(map) = value.as_object() {
        return map
            .iter()
            .map(|(key, item)| {
                (
                    key.clone(),
                    item.get("secretValue")
                        .or_else(|| item.get("value"))
                        .or_else(|| item.get("Value"))
                        .and_then(Value::as_str)
                        .unwrap_or("")
                        .to_owned(),
                )
            })
            .collect();
    }
    value
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|item| {
            let key = item
                .get("secretKey")
                .or_else(|| item.get("key"))
                .or_else(|| item.get("Key"))?
                .as_str()?;
            let value = item
                .get("secretValue")
                .or_else(|| item.get("value"))
                .or_else(|| item.get("Value"))
                .and_then(Value::as_str)
                .unwrap_or("");
            Some((key.to_owned(), value.to_owned()))
        })
        .collect()
}

fn capture(cli: &str, args: &[String], common: &[String]) -> String {
    let output = Command::new(cli).args(args).args(common).output();
    output
        .ok()
        .filter(|o| o.status.success())
        .map(|o| String::from_utf8_lossy(&o.stdout).into_owned())
        .unwrap_or_default()
}

fn parse_json(raw: &str) -> Option<Value> {
    let text = raw.trim();
    if text.is_empty() || text == "null" {
        None
    } else {
        serde_json::from_str(text).ok()
    }
}

fn run_cli(
    cli: &str,
    args: &[String],
    common: &[String],
    dry_run: bool,
    check: bool,
) -> Result<()> {
    let all: Vec<String> = args.iter().chain(common).cloned().collect();
    let mut printable = Vec::new();
    let mut hide = false;
    for arg in &all {
        if hide {
            printable.push("***");
            hide = false;
            continue;
        }
        printable.push(arg);
        if arg == "--token" {
            hide = true;
        }
    }
    println!("+ {cli} {}", printable.join(" "));
    if dry_run {
        return Ok(());
    }
    let status = Command::new(cli)
        .args(args)
        .args(common)
        .status()
        .with_context(|| {
            format!("could not start {cli}; install Infisical CLI and ensure it is on PATH")
        })?;
    if check && !status.success() {
        bail!("{cli} exited with {}", status.code().unwrap_or(1));
    }
    Ok(())
}

fn yaml_quote(value: &str) -> String {
    format!(
        "\"{}\"",
        value
            .replace('\\', "\\\\")
            .replace('"', "\\\"")
            .replace('\n', "\\n")
    )
}

fn write_csv(path: &PathBuf, headers: &[String], rows: &[Row]) -> Result<()> {
    let mut writer = csv::Writer::from_path(path)?;
    writer.write_record(headers)?;
    for row in rows {
        writer.write_record(
            headers
                .iter()
                .enumerate()
                .map(|(i, _)| row.values.get(i).map(String::as_str).unwrap_or("")),
        )?;
    }
    writer.flush()?;
    Ok(())
}
