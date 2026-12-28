# Installation

## Requirements

- Rust stable via [rustup](https://rustup.rs/)
- Python 3 for the current compatibility bridge
- Dependencies documented by the selected tool
- The relevant vendor CLI or credentials when a tool uses them (for example,
  Teleport's `tsh`, `kubectl`, or the Infisical CLI)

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

## Important current limitation

Opsloom currently routes each command to a Python script in the source
checkout. The scripts and their Python dependencies must be present, and the
checkout must stay at the same path used when the binary was built. Rust
subcommands will replace this bridge as their ports are completed.

## Verify the command list

```sh
opsloom --help
opsloom <tool> --help
```
