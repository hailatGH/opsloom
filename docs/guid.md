# Opsloom platform guide

Opsloom is a single command line entry point for a collection of DevOps
utilities. Its interface is organized as `opsloom <tool> [tool options]`.

## Current status

The root binary is Rust and provides command routing. The tool implementations
are currently the original Python programs launched by that Rust dispatcher.
They are not yet Rust implementations. Python and the selected tool's
dependencies are still required. The dispatcher also resolves these scripts
from the checkout used at build time, so the checkout must remain available
after `cargo install`.

The intended migration path is to port one command at a time, preserve its
documented behavior, and remove its Python implementation only after parity is
established. See [Contributing](contributing/README.md).

## Install and run

Install Rust using rustup, clone the repository, then run:

```sh
cargo install --path .
opsloom --help
```

See [Installation](installation/README.md) for prerequisites and current
limitations. Tool flags are passed through after the subcommand:

```sh
opsloom tshctx --config ./conf.yaml --dry-run
opsloom kfuse --append ./cluster-kubeconfig.yaml
opsloom isync --csv ./secrets.csv --project-id PROJECT_ID --dry-run
opsloom s3-clean bucket-a bucket-b --profile dev
opsloom gcp-export --project-id PROJECT_ID --output ./labels.json
opsloom gcp-labels --project-id PROJECT_ID --file ./labels.json --dry-run
```

## Tool map

| Command | Purpose | Guide |
| --- | --- | --- |
| `tshctx` | Refresh Teleport sessions and prepare Kubernetes contexts | [tshctx](tools/tshctx/README.md) |
| `kfuse` | Merge kubeconfig files | [kfuse](tools/kfuse/README.md) |
| `isync` | Synchronize Infisical secrets with a CSV | [isync](tools/isync/README.md) |
| `s3-clean` | Delete objects from S3-compatible buckets | [s3-clean](tools/s3-clean/README.md) |
| `gcp-export` | Export Google Secret Manager labels | [GCP Secret Manager](tools/gcp-secrets/README.md) |
| `gcp-labels` | Update Google Secret Manager labels from JSON | [GCP Secret Manager](tools/gcp-secrets/README.md) |

## Repository layout

```text
src/main.rs          Rust CLI and subcommand dispatcher
docs/guid.md         This platform guide
docs/installation/   Build and installation notes
docs/commands/       CLI conventions and command index
docs/tools/          Tool guides and safe generic examples
docs/security/       Public repository and credential handling
docs/contributing/   Development and porting workflow
```

## Configuration and credentials

Use local config files and environment variables for service-specific values.
Do not commit access tokens, secret values, client names, internal service
addresses, or real cluster names. Keep local configuration out of version
control. Start with the safe templates in each tool guide and replace the
placeholders on your machine.

See [Security](security/README.md) for the public repository rules.
