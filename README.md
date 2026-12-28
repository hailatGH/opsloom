# Opsloom

Opsloom is a single command line entry point for day to day DevOps work. The
name combines *operations* with *loom*: small tools brought together in one
place.

> **Migration status:** this first Rust release adds the unified command and
> forwards each subcommand to the current Python implementation. The tool
> internals have not yet been ported to Rust. This keeps the existing behavior
> available while the migration is completed; Python and each tool's existing
> dependencies are still required for now.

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

The current migration bridge also needs Python 3 and the dependencies for the
selected tool. Follow the relevant tool README for setup. Since the bridge
locates these scripts in the checkout used to build Opsloom, keep that checkout
in place after installing the binary. The external tools used by those
integrations (such as `tsh`, `kubectl`, `infisical`, and AWS/GCP credentials)
must also be available as documented there. These checkout and Python
requirements will go away as each command is ported to Rust.

## Commands

Use a subcommand to select a tool. Arguments after the tool name are passed
through to that tool, including its existing flags:

```sh
opsloom tshctx --config ./conf.yaml
opsloom kfuse --append ~/.kube/new-cluster.yaml
opsloom isync --csv secrets.csv --project-id PROJECT_ID --dry-run
opsloom s3-clean bucket-one bucket-two --profile production
opsloom gcp-export --project-id PROJECT_ID --output secrets.json
opsloom gcp-labels --project-id PROJECT_ID --file secrets.json --dry-run
```

See `opsloom --help` and `opsloom <command> --help` for the command list. The
tool-specific docs remain useful for details:

| Opsloom command | Existing tool | Documentation |
| --- | --- | --- |
| `tshctx` | Teleport and Kubernetes context setup | [tshctx guide](docs/tools/tshctx/README.md) |
| `kfuse` | Kubeconfig merger | [kfuse guide](docs/tools/kfuse/README.md) |
| `isync` | Infisical CSV synchronization | [isync guide](docs/tools/isync/README.md) |
| `s3-clean` | S3-compatible bucket cleanup | [S3 guide](docs/tools/s3-clean/README.md) |
| `gcp-export` | Export Secret Manager labels | [GCP Secret Manager guide](docs/tools/gcp-secrets/README.md) |
| `gcp-labels` | Update Secret Manager labels | [GCP Secret Manager guide](docs/tools/gcp-secrets/README.md) |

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

The Rust command dispatcher lives in `src/main.rs`. The migration plan is to
port each tool's behavior into Rust subcommands and remove the Python bridge
once that command has feature parity.
