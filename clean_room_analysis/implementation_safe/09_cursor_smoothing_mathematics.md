# Cursor Smoothing Mathematics

## Selected model

Use a critically damped or lightly overdamped second-order response, chosen by a user-facing “smoothness” parameter. This is an independently proposed model, not a reconstruction of reference code.

For each axis, let `x` be the displayed coordinate and `r` the interpolated telemetry target:

`m x'' + c x' + k(x-r) = 0`

Define natural frequency `ω = sqrt(k/m)` and damping ratio `ζ = c/(2 sqrt(km))`. Default to `ζ = 1.0` for no overshoot. Allow a bounded `ζ > 1` mode for extra stability and a carefully tested `ζ < 1` cinematic mode only if the user explicitly selects it.

## Numerical requirements

- Use an analytic step or a stable semi-implicit integrator.
- Clamp a single step to 80 ms and subdivide larger gaps.
- Snap to target when displacement and velocity are below rest thresholds.
- Reset state on backward seeks, clip discontinuities, source changes, or invalid telemetry.
- Clamp output to the valid viewport after each step.
- Use the same implementation and parameters for preview and export.

## Parameterization

Expose normalized smoothness, maximum lag in milliseconds, and optional spring tuning. Derive `k`, `c`, and `m` from those controls and persist the resolved values in the render plan for reproducibility. Do not expose raw physics values until diagnostics are enabled.

## Quality metrics

Test step response settling time, overshoot percentage, RMS error against a target path, maximum lag, and determinism over repeated seeks. Include slow motion, abrupt jumps, missing samples, duplicate timestamps, and long pauses.
