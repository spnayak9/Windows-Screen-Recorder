# Security and Privacy

- Local-first processing; no mandatory cloud account.
- Explicit capture consent and visible recording indicator.
- Telemetry active only in the recording session.
- Restrict media reads to approved project/source paths and prevent path traversal.
- Invoke subprocesses with argument arrays and fixed working directories.
- Validate media before decoding and cap resource usage for malformed inputs.
- Treat project files as untrusted data.
- Use secure temporary names and permissions; clean up only after validation.
- Do not bypass protected content, secure desktops, DRM, or Windows restrictions.
- Sign the application and native binaries; verify update signatures.
- Provide a privacy settings page and a delete-local-data operation.
