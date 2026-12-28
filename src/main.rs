use std::{ffi::OsString, process::ExitCode};

use anyhow::Result;
use clap::{Parser, Subcommand};

mod gsm;
mod isync;
mod kfuse;
mod s3_clean;
mod tshctx;

#[derive(Debug, Parser)]
#[command(name = "opsloom", version, about = "A unified toolbox for everyday DevOps work", long_about = None)]
struct Cli {
    #[command(subcommand)]
    tool: Tool,
}

#[derive(Debug, Subcommand)]
enum Tool {
    /// Refresh Teleport sessions and configure Kubernetes contexts.
    Tshctx {
        #[arg(trailing_var_arg = true, allow_hyphen_values = true)]
        args: Vec<OsString>,
    },
    /// Merge kubeconfig files into ~/.kube/config.
    Kfuse {
        #[arg(trailing_var_arg = true, allow_hyphen_values = true)]
        args: Vec<OsString>,
    },
    /// Synchronize an Infisical project with a CSV file.
    Isync {
        #[arg(trailing_var_arg = true, allow_hyphen_values = true)]
        args: Vec<OsString>,
    },
    /// Delete objects from S3-compatible buckets.
    S3Clean {
        #[arg(trailing_var_arg = true, allow_hyphen_values = true)]
        args: Vec<OsString>,
    },
    /// Export Google Secret Manager secret labels to JSON.
    GsmExport {
        #[arg(trailing_var_arg = true, allow_hyphen_values = true)]
        args: Vec<OsString>,
    },
    /// Update Google Secret Manager labels from a JSON definitions file.
    GsmLabels {
        #[arg(trailing_var_arg = true, allow_hyphen_values = true)]
        args: Vec<OsString>,
    },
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
    match cli.tool {
        Tool::Tshctx { args } => return tshctx::run(&args),
        Tool::Kfuse { args } => return kfuse::run(&args),
        Tool::Isync { args } => return isync::run(&args),
        Tool::S3Clean { args } => return s3_clean::run(&args),
        Tool::GsmExport { args } => return gsm::export(&args),
        Tool::GsmLabels { args } => return gsm::labels(&args),
    }
}
