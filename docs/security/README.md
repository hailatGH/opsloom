# Security and public repository policy

Opsloom may interact with infrastructure and secret-management services.
Public examples must be synthetic and must not identify a real customer,
organization, project, cluster, proxy, internal endpoint, or secret.

## Never commit

- API tokens, passwords, private keys, kubeconfig credentials, or secret values
- Real Teleport proxy names, cluster names, usernames, and client URLs
- Secret inventory exports, even when they contain metadata rather than values
- Personal cloud credential files or S3 endpoint and 1Password references
- Logs or command output containing account or infrastructure identifiers

## Safe handling

- Keep local service configuration in ignored files or outside the checkout.
- Use environment variables, credential helpers, and cloud profiles.
- Use `.example.invalid` placeholders in docs and examples.
- Review `git status` and the complete staged diff before a public push.
- If a credential was committed or pushed, revoke or rotate it. Removing it
  from the latest commit does not erase it from prior history.

The repository intentionally excludes local Teleport configuration, S3 secret
references, and exported Google Secret Manager metadata.
