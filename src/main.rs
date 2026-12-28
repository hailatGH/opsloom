use std::{ffi::OsString, process::{Command, ExitCode}};

use anyhow::{Context, Result};
use clap::{Parser, Subcommand};

const REPO_ROOT: &str = env!("CARGO_MANIFEST_DIR");

#[derive(Debug, Parser)]
#[command(name = "opsloom", version, about = "A unified toolbox for everyday DevOps work", long_about = None)]
struct Cli {
    #[command(subcommand)]
    tool: Tool,
}

#[derive(Debug, Subcommand)]
enum Tool {
    /// Refresh Teleport sessions and configure Kubernetes contexts.
    Tshctx { #[arg(trailing_var_arg = true, allow_hyphen_values = true)] args: Vec<OsString> },
    /// Merge kubeconfig files into ~/.kube/config.
    Kfuse { #[arg(trailing_var_arg = true, allow_hyphen_values = true)] args: Vec<OsString> },
    /// Synchronize an Infisical project with a CSV file.
    Isync { #[arg(trailing_var_arg = true, allow_hyphen_values = true)] args: Vec<OsString> },
    /// Delete objects from S3-compatible buckets.
    S3Clean { #[arg(trailing_var_arg = true, allow_hyphen_values = true)] args: Vec<OsString> },
    /// Export Google Secret Manager secret labels to JSON.
    GcpExport { #[arg(trailing_var_arg = true, allow_hyphen_values = true)] args: Vec<OsString> },
    /// Update Google Secret Manager labels from a JSON definitions file.
    GcpLabels { #[arg(trailing_var_arg = true, allow_hyphen_values = true)] args: Vec<OsString> },
}

fn main() -> ExitCode {
    match run(Cli::parse()) {
        Ok(code) => ExitCode::from(code),
        Err(error) => {
            eprintln!("opsloom: {error:#}");
            ExitCode::FAILURE
        }
    }
}

fn run(cli: Cli) -> Result<u8> {
    let (script, args) = match cli.tool {
        Tool::Tshctx { args } => ("tshctx/tshctx/__main__.py", args),
        Tool::Kfuse { args } => ("kfuse/kfuse/__main__.py", args),
        Tool::Isync { args } => ("isync/isync/__main__.py", args),
        Tool::S3Clean { args } => ("s3/cleanup.py", args),
        Tool::GcpExport { args } => ("gcp-secret-mamanger/get-secrets.py", args),
        Tool::GcpLabels { args } => ("gcp-secret-mamanger/update_secret_labels.py", args),
    };

    let script_path = std::path::Path::new(REPO_ROOT).join(script);
    let status = Command::new("python3")
        .arg(script_path)
        .args(args)
        .current_dir(REPO_ROOT)
        .status()
        .with_context(|| format!("could not start Python for {script}"))?;
    Ok(status.code().unwrap_or(1).clamp(0, 255) as u8)
}
