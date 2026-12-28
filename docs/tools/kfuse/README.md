# `kfuse`

Combines clusters, contexts, and users from one or more kubeconfig files into
`~/.kube/config`. It can append to the existing file, create a backup, and
preview a merge without writing.

```sh
opsloom kfuse ./kubeconfig-a ./kubeconfig-b
opsloom kfuse --append ./new-cluster.yaml
opsloom kfuse --dry-run ./new-cluster.yaml
opsloom kfuse --no-backup ./new-cluster.yaml
```

Backups are kept outside `~/.kube` so Kubernetes tools do not interpret them
as additional configurations. Kubeconfig files can contain credentials and
private API endpoints; do not commit real files. This command is implemented
in Rust and does not require a vendor CLI.
