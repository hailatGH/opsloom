# Installation

## Requirements

- Rust stable via [rustup](https://rustup.rs/)
- The relevant vendor CLI and credentials: `tsh` and `kubectl`, `infisical`,
  `aws`, or `gcloud`

## Build and install

From the repository root:

```sh
cargo install --path .
```

Cargo installs the `opsloom` executable in `~/.cargo/bin`. Add that directory
to `PATH` if your shell does not already include it. To replace an existing
local install after changing the code:

```sh
cargo install --path . --force
```

For development without installing:

```sh
cargo run -- --help
cargo run -- tshctx --help
```

The binary contains the Rust implementations. Python and the source checkout
are not required at runtime.

## Verify the command list

```sh
opsloom --help
opsloom <tool> --help
```
