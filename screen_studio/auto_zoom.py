from __future__ import annotations

from dataclasses import dataclass
import math

from .models import CameraRegion, CursorSample


@dataclass(frozen=True)
class ZoomPolicy:
    merge_gap_us: int = 2_500_000
    spatial_radius: float = 0.08
    lead_us: int = 700_000
    hold_us: int = 900_000
    exit_us: int = 600_000
    scale: float = 1.8


def _clicks(samples: list[CursorSample]) -> list[CursorSample]:
    return [s.normalized() for s in sorted(samples, key=lambda x: x.time_us) if s.event in {"click", "double-click", "right-click", "middle-click"}]


def suggest_zoom_regions(samples: list[CursorSample], duration_us: int, policy: ZoomPolicy | None = None) -> list[CameraRegion]:
    policy = policy or ZoomPolicy()
    clicks = _clicks(samples)
    if not clicks or duration_us <= 0:
        return []
    groups: list[list[CursorSample]] = [[clicks[0]]]
    for click in clicks[1:]:
        previous = groups[-1][-1]
        if click.time_us - previous.time_us <= policy.merge_gap_us and math.hypot(click.u - previous.u, click.v - previous.v) <= policy.spatial_radius:
            groups[-1].append(click)
        else:
            groups.append([click])
    regions: list[CameraRegion] = []
    for group in groups:
        anchor = max(group, key=lambda item: 2 if item.event == "double-click" else 1)
        u = sum(item.u for item in group) / len(group)
        v = sum(item.v for item in group) / len(group)
        start = max(0, anchor.time_us - policy.lead_us)
        end = min(duration_us, max(item.time_us for item in group) + policy.hold_us + policy.exit_us)
        if end > start:
            regions.append(CameraRegion(start, end, u, v, policy.scale, "auto").normalized())
    return regions
