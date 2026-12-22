# Logging and Diagnostics

Use Python `logging` with structured JSON output and a commercially compatible C++ logger or a small internal adapter. Each record includes UTC timestamp, severity, component, thread ID, session/job ID, event code, and safe parameters.

Record capture source type, device IDs hashed or user-approved, selected encoder, frame counters, audio packet counters, queue watermarks, HRESULTs, and recovery decisions. Never log screen pixels, audio samples, keyboard text, clipboard contents, credentials, or full file paths unless the user explicitly includes a reviewed diagnostic report.

Maintain rotating logs with a bounded retention policy. A diagnostic bundle should include version, OS/build, hardware summary, settings summary, sanitized logs, and validation results; show the contents before export or sharing.
