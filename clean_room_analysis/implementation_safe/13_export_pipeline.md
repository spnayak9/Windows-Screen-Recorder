# Export Pipeline

## Stages

1. Validate project and resolve approved media paths.
2. Freeze a render plan and record its hash.
3. Probe source streams and selected encoder.
4. Decode only the needed source time ranges.
5. Composite through GPU/native code or a controlled FFmpeg filter graph.
6. Mix system/mic/imported audio according to the plan.
7. Encode and mux to a temporary output.
8. Probe duration, streams, dimensions, codec, and seekability.
9. Atomically move the validated file to the destination.

## Formats

The first release requires MP4/H.264/AAC. WebM/VP9 or AV1, HEVC, GIF, and Opus are optional only after capability and licensing gates pass.

## Process safety

Invoke FFmpeg with an argument array, never a shell string. Validate executable identity, working directory, output path, and cancellation. Drain stdout/stderr without deadlock. Delete temporary files only after job completion or an explicit user-approved cleanup.

## Progress

Progress is based on rendered timeline duration, with separate phases for decode, composition, encode, mux, and validation. ETA is labeled as an estimate and is not displayed when the sample is unstable.
