# `s3-clean`

Deletes all objects from one or more buckets in an S3-compatible object store.
This is destructive. Check the bucket names and endpoint before running it.

```sh
opsloom s3-clean test-bucket --profile development
opsloom s3-clean test-bucket --endpoint-url http://localhost:9000 --region us-east-1
```

The Rust command invokes the AWS CLI and accepts credentials through the AWS
environment variables, shared AWS config, or command-line options. Prefer
environment or profile credentials. Avoid putting access keys in shell
history. TLS verification is
enabled by default; only disable it for a trusted endpoint that requires it.
