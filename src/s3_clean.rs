//! S3 compatible bucket cleanup through the AWS CLI.

use std::{ffi::OsString, process::Command};

use anyhow::{Context, Result};
use clap::Parser;

#[derive(Debug, Parser)]
#[command(
    name = "s3-clean",
    about = "Delete all objects from S3-compatible buckets"
)]
struct Args {
    /// Bucket names to empty.
    #[arg(required = true)]
    buckets: Vec<String>,
    #[arg(long)]
    endpoint_url: Option<String>,
    #[arg(long)]
    region: Option<String>,
    #[arg(long)]
    profile: Option<String>,
    #[arg(long)]
    access_key: Option<String>,
    #[arg(long)]
    secret_key: Option<String>,
    #[arg(long)]
    session_token: Option<String>,
    #[arg(long)]
    no_verify_ssl: bool,
}

pub fn run(raw: &[OsString]) -> Result<u8> {
    let mut args = Args::try_parse_from(
        std::iter::once(OsString::from("s3-clean")).chain(raw.iter().cloned()),
    )?;
    if args.buckets.first().is_some_and(|value| value == "buckets") && args.buckets.len() > 1 {
        args.buckets.remove(0);
    }
    let endpoint = args
        .endpoint_url
        .clone()
        .or_else(|| env_value(&["AWS_ENDPOINT_URL", "S3_ENDPOINT_URL"]))
        .unwrap_or_else(|| "default AWS endpoint".to_owned());
    println!(
        "Starting cleanup of {} bucket(s) at {endpoint}",
        args.buckets.len()
    );
    let mut failed = Vec::new();
    let mut deleted = 0_u64;
    for (index, bucket) in args.buckets.iter().enumerate() {
        println!("[{}/{}] {bucket}: cleaning", index + 1, args.buckets.len());
        let endpoint_opt = args
            .endpoint_url
            .clone()
            .or_else(|| env_value(&["AWS_ENDPOINT_URL", "S3_ENDPOINT_URL"]));
        let region_opt = args
            .region
            .clone()
            .or_else(|| env_value(&["AWS_REGION", "AWS_DEFAULT_REGION"]));
        let profile_opt = args.profile.clone().or_else(|| env_value(&["AWS_PROFILE"]));
        let mut command = Command::new("aws");
        command.args(["s3", "rm", &format!("s3://{bucket}"), "--recursive"]);
        if let Some(value) = endpoint_opt.as_deref() {
            command.args(["--endpoint-url", value]);
        }
        if let Some(value) = region_opt.as_deref() {
            command.args(["--region", value]);
        }
        if let Some(value) = profile_opt.as_deref() {
            command.args(["--profile", value]);
        }
        if args.no_verify_ssl {
            command.arg("--no-verify-ssl");
        }
        if let Some(value) = args.access_key.as_deref() {
            command.env("AWS_ACCESS_KEY_ID", value);
        }
        if let Some(value) = args.secret_key.as_deref() {
            command.env("AWS_SECRET_ACCESS_KEY", value);
        }
        if let Some(value) = args.session_token.as_deref() {
            command.env("AWS_SESSION_TOKEN", value);
        }
        let output = command.output().with_context(
            || "could not start AWS CLI (install awscli v2 and ensure `aws` is on PATH)",
        )?;
        if !output.status.success() {
            let detail = String::from_utf8_lossy(&output.stderr);
            eprintln!("{bucket}: could not clean bucket: {}", detail.trim());
            failed.push(bucket.clone());
        } else {
            let stdout = String::from_utf8_lossy(&output.stdout);
            let count = stdout
                .lines()
                .filter(|line| line.trim_start().starts_with("delete:"))
                .count() as u64;
            deleted += count;
            println!("{bucket}: finished, deleted {count}");
        }
    }
    if !failed.is_empty() {
        eprintln!(
            "Finished with errors. Deleted {deleted} object(s). Failed buckets: {}",
            failed.join(", ")
        );
        return Ok(1);
    }
    println!(
        "Done. Deleted {deleted} object(s) across {} bucket(s)",
        args.buckets.len()
    );
    Ok(0)
}

fn env_value(names: &[&str]) -> Option<String> {
    names
        .iter()
        .find_map(|name| std::env::var(name).ok().filter(|value| !value.is_empty()))
}
