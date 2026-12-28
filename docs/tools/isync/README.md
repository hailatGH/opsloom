# `isync`

Synchronizes secret values and folder structure between a CSV and an
Infisical project. Real CSV values are pushed. Blank or placeholder cells are
filled from Infisical when a value exists. A dry run prints planned changes.

CSV columns include `SECRET KEY`, one column per environment, and optional
`SECRET COMMENT` and `SECRET PATH` fields. Example header:

```csv
SECRET KEY,DEVELOPMENT,PRODUCTION,SECRET COMMENT,SECRET PATH
API_KEY,,,service key,/api
```

Run with a project ID and, for a self-hosted service, its domain:

```sh
opsloom isync --csv ./secrets.csv --project-id YOUR_PROJECT_ID --dry-run
opsloom isync --csv ./secrets.csv --project-id YOUR_PROJECT_ID --domain https://infisical.example.invalid
```

The Infisical CLI must be installed and authenticated. Use a machine identity
token only through a secure local mechanism; never place it in a committed
command transcript or file. The current implementation is Python behind the
Rust dispatcher.
