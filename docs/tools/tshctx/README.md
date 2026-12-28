# `tshctx`

Refreshes Teleport sessions, discovers Kubernetes clusters, logs in to missing
clusters, and renames Teleport-generated kubectl contexts to shorter names.
The operation is designed to be safe to repeat. `--dry-run` previews the
Kubernetes context work.

## Configuration

Create a local YAML file such as `conf.yaml`:

```yaml
- proxy: teleport.example.invalid
  user: YOUR_TELEPORT_USER
  children:
    - teleport.example.invalid
    - leaf.example.invalid
  auth: local
  port: 443
```

`childs` is also accepted for compatibility. If omitted, `children` defaults
to the proxy. Keep this file local; it may reveal organization infrastructure.

## Run

```sh
opsloom tshctx --config ./conf.yaml
opsloom tshctx --config ./conf.yaml --dry-run
```

Requires `tsh` and `kubectl` on `PATH`. Teleport authentication prompts use the
terminal. Context planning and configuration parsing are implemented in Rust.
