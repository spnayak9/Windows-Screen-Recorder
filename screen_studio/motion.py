from __future__ import annotations

from dataclasses import dataclass
import math

from .models import CursorSample


@dataclass
class Spring1D:
    value: float
    velocity: float = 0.0
    stiffness: float = 180.0
    damping: float = 2.0 * math.sqrt(180.0)
    mass: float = 1.0

    def _advance(self, target: float, dt: float) -> None:
        """Advance the damped oscillator analytically for one bounded step.

        This avoids frame-rate-dependent overshoot from an explicit Euler loop.
        The state is the displacement and velocity relative to the target, so
        changing the target does not require rebuilding the spring.
        """
        mass = max(1e-9, float(self.mass))
        omega = math.sqrt(max(1e-9, float(self.stiffness)) / mass)
        damping_ratio = float(self.damping) / (2.0 * math.sqrt(max(1e-9, float(self.stiffness) * mass)))
        displacement = self.value - target
        velocity = self.velocity
        if damping_ratio < 1.0 - 1e-6:
            damped = omega * math.sqrt(max(0.0, 1.0 - damping_ratio * damping_ratio))
            envelope = math.exp(-damping_ratio * omega * dt)
            cosine = math.cos(damped * dt)
            sine = math.sin(damped * dt)
            coefficient = (velocity + damping_ratio * omega * displacement) / max(1e-9, damped)
            next_displacement = envelope * (displacement * cosine + coefficient * sine)
            next_velocity = envelope * (
                velocity * (cosine - damping_ratio * omega * sine)
                - displacement * (omega * omega / max(1e-9, damped)) * sine
            )
        elif abs(damping_ratio - 1.0) <= 1e-6:
            envelope = math.exp(-omega * dt)
            next_displacement = envelope * (displacement + (velocity + omega * displacement) * dt)
            next_velocity = envelope * (velocity - omega * (velocity + omega * displacement) * dt)
        else:
            root = math.sqrt(max(0.0, damping_ratio * damping_ratio - 1.0))
            first = -omega * (damping_ratio - root)
            second = -omega * (damping_ratio + root)
            coefficient_first = (velocity - second * displacement) / max(1e-9, first - second)
            coefficient_second = displacement - coefficient_first
            first_term = coefficient_first * math.exp(first * dt)
            second_term = coefficient_second * math.exp(second * dt)
            next_displacement = first_term + second_term
            next_velocity = first * first_term + second * second_term
        next_value = target + next_displacement
        # A non-oscillating spring must not cross the target due to numerical
        # noise; this is also the stable behavior expected by the preview.
        if damping_ratio >= 1.0 and (self.value - target) * (next_value - target) < 0:
            next_value, next_velocity = target, 0.0
        self.value, self.velocity = next_value, next_velocity

    def step(self, target: float, delta_ms: float) -> float:
        remaining = max(0.0, float(delta_ms) / 1000.0)
        if remaining <= 0.0:
            return self.value
        steps = max(1, math.ceil(remaining / 0.08))
        sub_dt = remaining / steps
        for _ in range(steps):
            self._advance(target, sub_dt)
        if abs(target - self.value) < 0.0005 and abs(self.velocity) < 0.01:
            self.value, self.velocity = target, 0.0
        return self.value


def interpolate_cursor(samples: list[CursorSample], time_us: int) -> tuple[float, float] | None:
    if not samples:
        return None
    ordered = sorted((s.normalized() for s in samples), key=lambda s: s.time_us)
    if time_us <= ordered[0].time_us:
        return ordered[0].u, ordered[0].v
    if time_us >= ordered[-1].time_us:
        return ordered[-1].u, ordered[-1].v
    for left, right in zip(ordered, ordered[1:]):
        if left.time_us <= time_us <= right.time_us:
            span = max(1, right.time_us - left.time_us)
            t = (time_us - left.time_us) / span
            return left.u + (right.u - left.u) * t, left.v + (right.v - left.v) * t
    return None


def smooth_cursor(samples: list[CursorSample], *, stiffness: float = 180.0, damping: float | None = None) -> list[CursorSample]:
    if not samples:
        return []
    damping = damping if damping is not None else 2.0 * math.sqrt(stiffness)
    x = Spring1D(samples[0].u, stiffness=stiffness, damping=damping)
    y = Spring1D(samples[0].v, stiffness=stiffness, damping=damping)
    result = [samples[0].normalized()]
    previous = samples[0].time_us
    for sample in samples[1:]:
        current = sample.normalized()
        if current.time_us < previous:
            x.value, x.velocity = current.u, 0.0
            y.value, y.velocity = current.v, 0.0
        else:
            delta_ms = max(1.0, (current.time_us - previous) / 1000.0)
            x.step(current.u, delta_ms)
            y.step(current.v, delta_ms)
        result.append(CursorSample(current.time_us, x.value, y.value, current.event, current.button, current.visible, current.cursor_id))
        previous = current.time_us
    return result


def smoothstep(t: float) -> float:
    t = min(1.0, max(0.0, t))
    return t * t * (3.0 - 2.0 * t)


def camera_transform(u: float, v: float, scale: float) -> tuple[float, float, float]:
    scale = max(1.0, float(scale))
    half = 1.0 / (2.0 * scale)
    return min(1.0 - half, max(half, u)), min(1.0 - half, max(half, v)), scale


def _interpolate_camera(
    left: tuple[float, float, float],
    right: tuple[float, float, float],
    amount: float,
) -> tuple[float, float, float]:
    t = smoothstep(amount)
    return (
        left[0] + (right[0] - left[0]) * t,
        left[1] + (right[1] - left[1]) * t,
        left[2] + (right[2] - left[2]) * t,
    )


def camera_state_at_time(
    regions: list[object],
    time_us: int,
    keyframes: list[dict] | None = None,
) -> tuple[float, float, float]:
    """Resolve the animated camera state shared by preview and export.

    Regions are readable zoom blocks. Each block eases from the neutral camera
    into its focus and eases toward the next focus (or neutral) before leaving.
    Optional keyframes take precedence and are interpolated monotonically.
    """

    if keyframes:
        ordered = sorted(keyframes, key=lambda item: int(item.get("time_us", 0)))
        points = [
            (
                int(item.get("time_us", 0)),
                camera_transform(float(item.get("u", 0.5)), float(item.get("v", 0.5)), float(item.get("scale", 1.0))),
            )
            for item in ordered
        ]
        if points:
            if time_us <= points[0][0]:
                return points[0][1]
            if time_us >= points[-1][0]:
                return points[-1][1]
            for (left_time, left), (right_time, right) in zip(points, points[1:]):
                if left_time <= time_us <= right_time:
                    span = max(1, right_time - left_time)
                    return _interpolate_camera(left, right, (time_us - left_time) / span)

    normalized = [region.normalized() for region in regions if hasattr(region, "normalized")]
    normalized.sort(key=lambda item: item.start_us)
    if not normalized:
        return 0.5, 0.5, 1.0

    neutral = (0.5, 0.5, 1.0)
    for index, region in enumerate(normalized):
        if time_us < region.start_us:
            return neutral
        if region.start_us <= time_us <= region.end_us:
            target = camera_transform(region.u, region.v, region.scale)
            duration = max(1, region.end_us - region.start_us)
            entry = min(350_000, max(60_000, duration // 4))
            exit_span = min(450_000, max(80_000, duration // 4))
            next_target = neutral
            if index + 1 < len(normalized):
                next_region = normalized[index + 1]
                if next_region.start_us - region.end_us <= 900_000:
                    next_target = camera_transform(next_region.u, next_region.v, next_region.scale)
            if time_us < region.start_us + entry:
                return _interpolate_camera(neutral, target, (time_us - region.start_us) / entry)
            if time_us > region.end_us - exit_span:
                return _interpolate_camera(target, next_target, (time_us - (region.end_us - exit_span)) / exit_span)
            return target
    return neutral


def camera_crop_rect(u: float, v: float, scale: float) -> tuple[float, float, float, float]:
    """Return the normalized source crop rectangle for a camera state."""

    u, v, scale = camera_transform(u, v, scale)
    half_x = 0.5 / scale
    half_y = 0.5 / scale
    return u - half_x, v - half_y, u + half_x, v + half_y


def camera_state_for_cursor_mode(
    regions: list[object],
    cursor: list[CursorSample],
    time_us: int,
    keyframes: list[dict] | None = None,
    mode: str = "free",
) -> tuple[float, float, float]:
    """Resolve the camera with the optional still-cursor presentation mode."""
    state = camera_state_at_time(regions, time_us, keyframes)
    if str(mode).casefold() not in {"still", "follow", "cursor-follow"}:
        return state
    point = interpolate_cursor(smooth_cursor(cursor), time_us)
    if point is None:
        return state
    # A follow camera needs a visible crop even when no explicit zoom block is
    # active; 1.25 is the subtle default and remains user-adjustable through
    # explicit zoom keyframes/regions.
    return camera_transform(point[0], point[1], max(state[2], 1.25))
