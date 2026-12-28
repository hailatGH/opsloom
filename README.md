# Opsloom

Opsloom is a single command line entry point for day to day DevOps work. The
name combines *operations* with *loom*: small tools brought together in one
place.

Opsloom is implemented in Rust. Cloud and infrastructure integrations invoke
their vendor CLIs so they can reuse the user's existing authentication and
profiles; Python is not required.

## Install

Install Rust with [rustup](https://rustup.rs/), clone this repository, then run
from the repository root:

```sh
cargo install --path .
```

Cargo puts the `opsloom` executable in `~/.cargo/bin`. Add that directory to
your `PATH` if needed. To install a local development build instead:

```sh
cargo install --path . --force
```

Install the vendor CLI required by a command and configure its credentials:
`tsh` and `kubectl` for Teleport, `infisical` for secret sync, `aws` for S3,
and `gcloud` for Google Secret Manager. Rust dependencies are included in the
Opsloom binary; Python and the source checkout are not needed at runtime.

## Commands

Use a subcommand to select a tool. Arguments after the tool name are passed
through to that tool, including its existing flags:

```sh
opsloom tshctx --config ./conf.yaml
opsloom kfuse --append ~/.kube/new-cluster.yaml
opsloom isync --csv secrets.csv --project-id PROJECT_ID --dry-run
opsloom s3-clean bucket-one bucket-two --profile production
opsloom gsm-export --project-id PROJECT_ID --output labels.json
opsloom gsm-labels --project-id PROJECT_ID --file labels.json --dry-run
```

See `opsloom --help` and `opsloom <command> --help` for the command list. The
tool-specific docs remain useful for details:

| Opsloom command | Existing tool | Documentation |
| --- | --- | --- |
| `tshctx` | Teleport and Kubernetes context setup | [tshctx guide](docs/tools/tshctx/README.md) |
| `kfuse` | Kubeconfig merger | [kfuse guide](docs/tools/kfuse/README.md) |
| `isync` | Infisical CSV synchronization | [isync guide](docs/tools/isync/README.md) |
| `s3-clean` | S3-compatible bucket cleanup | [S3 guide](docs/tools/s3-clean/README.md) |
| `gsm-export` | Export Secret Manager labels | [GSM guide](docs/tools/gsm/README.md) |
| `gsm-labels` | Update Secret Manager labels | [GSM guide](docs/tools/gsm/README.md) |

## Open source

Opsloom is released under the MIT License. Contributions are welcome; please
include a clear description of behavior changes and keep credentials out of
commits and example configs.

Platform docs: [docs/guid.md](docs/guid.md). For the documentation index, see
[docs/README.md](docs/README.md).

## Development

```sh
cargo run -- --help
cargo run -- tshctx --help
```

The CLI lives in `src/main.rs`; tool implementations live in `src/`. Run
`cargo check` after changes and keep command behavior documented in `docs/`.
