# Contributing

Contributions should preserve existing CLI behavior where practical, include
safe documentation, and avoid publishing organization-specific configuration.

## Development

```sh
cargo check
cargo run -- --help
```

The dispatcher is in `src/main.rs`; tool implementations are in `src/`. Keep
behavior in Rust and use vendor CLIs only for service authentication and API
operations that already rely on those clients.

## Rust port sequence

For each tool:

1. Record its command options, inputs, side effects, and required external
   services in its guide.
2. Implement the behavior in a focused Rust module and wire it to the parent
   command.
3. Keep dry-run behavior and safe credential handling where the tool supports
   them.
4. Use synthetic fixtures only. Do not copy real client names, endpoints,
   tokens, or cluster configuration into tests.
5. Validate the Rust build and behavior before publishing the change.
6. Update installation requirements and the tool guide to reflect the port.

## Pull requests

Use a focused change, explain user-visible behavior, and check the staged diff
for credentials and private infrastructure details before publishing.
