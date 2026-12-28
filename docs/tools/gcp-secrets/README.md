# Google Secret Manager labels

`gcp-export` writes secret IDs and their labels to a JSON file. `gcp-labels`
reads that file and applies labels to matching secrets. These commands handle
metadata only; the export does not retrieve secret payload values.

```sh
opsloom gcp-export --project-id YOUR_PROJECT_ID --output ./labels.json
opsloom gcp-labels --project-id YOUR_PROJECT_ID --file ./labels.json --dry-run
opsloom gcp-labels --project-id YOUR_PROJECT_ID --file ./labels.json --secret-id EXAMPLE_SECRET
```

Authenticate with Google Application Default Credentials before use. Treat
the JSON file as internal metadata: secret names and labels can still disclose
project structure. Do not commit exports from a real project. Use a scrubbed
example for documentation. The current implementation uses the Python Google
Cloud client behind the Rust dispatcher.
