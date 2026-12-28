# Command reference

Opsloom uses the form:

```text
opsloom <tool> [options]
```

The selected tool receives its arguments. Run `opsloom <tool> --help` for the
complete options supported by the current implementation.

| Command | Purpose | Common arguments |
| --- | --- | --- |
| `tshctx` | Teleport login and Kubernetes context setup | `--config`, `--dry-run` |
| `kfuse` | Merge kubeconfig files | file paths, `--append`, `--dry-run`, `--no-backup` |
| `isync` | CSV and Infisical sync | `--csv`, `--project-id`, `--domain`, `--dry-run` |
| `s3-clean` | Remove bucket objects | bucket names, `--endpoint-url`, `--profile`, `--no-verify-ssl` |
| `gcp-export` | Save secret labels to JSON | `--project-id`, `--output` |
| `gcp-labels` | Apply labels from JSON | `--project-id`, `--file`, `--secret-id`, `--dry-run` |

Examples:

```sh
opsloom tshctx --config ./conf.yaml --dry-run
opsloom kfuse --append ./cluster.yaml
opsloom isync --csv ./secrets.csv --project-id example-project --dry-run
opsloom s3-clean test-bucket --endpoint-url http://localhost:9000
opsloom gcp-export --project-id example-project --output ./secret-labels.json
opsloom gcp-labels --project-id example-project --file ./secret-labels.json --dry-run
```

For behavior and prerequisites, see [the tool guides](../tools/README.md).
