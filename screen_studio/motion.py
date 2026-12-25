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
