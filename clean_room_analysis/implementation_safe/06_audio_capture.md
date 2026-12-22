# WASAPI Audio Capture

## Independent pipelines

Create one event-driven shared-mode loopback client for the default render endpoint and one input client for the selected microphone. Keep them as separately editable assets even if a final export later mixes them.

## Requirements

- Enumerate endpoints with stable device identifiers and user-facing names.
- Negotiate format and convert to the project sample format in native code.
- Timestamp packets against QPC and record discontinuities.
- Use bounded buffers with explicit overflow policy.
- Detect endpoint removal/default-device changes and surface a recoverable warning.
- Fill short gaps with timestamped silence only when the policy says doing so is preferable to desynchronization.
- Persist format, channel count, sample rate, clock source, packet count, and gap statistics.

## Editing contract

The project treats system audio and mic audio as source tracks with gain, mute, trim, and optional normalization. Mixing happens in the export renderer, not during capture, so users can rebalance narration and application sound.
