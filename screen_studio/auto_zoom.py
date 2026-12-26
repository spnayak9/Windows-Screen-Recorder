from __future__ import annotations

from dataclasses import dataclass
import math

from .models import CameraRegion, CursorSample


@dataclass(frozen=True)
class ZoomPolicy:
    merge_gap_us: int = 2_500_000
    spatial_radius: float = 0.08
    lead_us: int = 1_000_000
    min_lead_us: int = 500_000
    delay_us: int = 500_000
    zoom_in_us: int = 285_714
    exit_us: int = 408_160
    scale: float = 1.8
    dwell_us: int = 900_000
    dwell_radius: float = 0.025


def _clicks(samples: list[CursorSample]) -> list[CursorSample]:
    return [s.normalized() for s in sorted(samples, key=lambda x: x.time_us) if s.event in {"click", "double-click", "right-click", "middle-click"}]


def _interaction_candidates(samples: list[CursorSample], policy: ZoomPolicy) -> list[CursorSample]:
    ordered = [sample.normalized() for sample in sorted(samples, key=lambda item: item.time_us)]
    explicit = _clicks(ordered)
    candidates = list(explicit)
    if len(ordered) < 2:
        return candidates
    anchor = ordered[0]
    for sample in ordered[1:]:
        near_anchor = math.hypot(sample.u - anchor.u, sample.v - anchor.v) <= policy.dwell_radius
        if not near_anchor:
            anchor = sample
            continue
        if sample.time_us - anchor.time_us < policy.dwell_us:
            continue
        blocked = any(
            abs(click.time_us - sample.time_us) <= policy.merge_gap_us
            and math.hypot(click.u - sample.u, click.v - sample.v) <= policy.spatial_radius
            for click in explicit
        )
        if not blocked:
            candidates.append(CursorSample(sample.time_us, anchor.u, anchor.v, "dwell"))
        anchor = sample
    return sorted(candidates, key=lambda item: item.time_us)


def suggest_zoom_regions(samples: list[CursorSample], duration_us: int, policy: ZoomPolicy | None = None) -> list[CameraRegion]:
    policy = policy or ZoomPolicy()
    clicks = _interaction_candidates(samples, policy)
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
    for index, group in enumerate(groups):
        # Keep the most informative interaction as the camera focus. A
        # double-click is stronger than a regular click; the latest event wins
        # ties so repeated clicks feel responsive.
        anchor = max(group, key=lambda item: (2 if item.event == "double-click" else 1 if item.event != "dwell" else 0, item.time_us))
        u, v = anchor.u, anchor.v
        first_click = min(item.time_us for item in group)
        last_click = max(item.time_us for item in group)
        requested_lead = policy.lead_us
        if first_click > 0:
            requested_lead = min(requested_lead, max(policy.min_lead_us, first_click))
        start = max(0, first_click - requested_lead)
        hold_until = max(last_click + policy.delay_us, anchor.time_us + policy.zoom_in_us)
        end = min(duration_us, hold_until + policy.exit_us)
        if index + 1 < len(groups):
            next_start = max(0, min(item.time_us for item in groups[index + 1]) - policy.lead_us)
            end = min(end, next_start)
        if end > start:
            regions.append(CameraRegion(start, end, u, v, policy.scale, "auto").normalized())
    return regions
