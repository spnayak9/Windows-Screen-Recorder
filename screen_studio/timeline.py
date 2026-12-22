from __future__ import annotations

from dataclasses import replace

from .models import Clip, Project


class TimelineModel:
    def __init__(self, project: Project):
        self.project = project
        self._history: list[list[Clip]] = []
        self._future: list[list[Clip]] = []

    def _checkpoint(self) -> None:
        self._history.append([replace(c) for c in self.project.clips])
        self._future.clear()

    def undo(self) -> bool:
        if not self._history:
            return False
        self._future.append([replace(c) for c in self.project.clips])
        self.project.clips = self._history.pop()
        return True

    def redo(self) -> bool:
        if not self._future:
            return False
        self._history.append([replace(c) for c in self.project.clips])
        self.project.clips = self._future.pop()
        return True

    def split(self, index: int, at_us: int) -> tuple[Clip, Clip]:
        clip = self.project.clips[index].normalized()
        if not clip.timeline_in_us < at_us < clip.timeline_out_us:
            raise ValueError("split point must be inside clip")
        self._checkpoint()
        source_at = clip.source_time(at_us)
        left = Clip(clip.asset_id, clip.timeline_in_us, at_us, clip.source_in_us, source_at, clip.rate)
        right = Clip(clip.asset_id, at_us, clip.timeline_out_us, source_at, clip.source_out_us, clip.rate)
        self.project.clips[index:index + 1] = [left.normalized(), right.normalized()]
        return left, right

    def trim(self, index: int, new_in_us: int, new_out_us: int) -> None:
        clip = self.project.clips[index].normalized()
        if not clip.timeline_in_us <= new_in_us < new_out_us <= clip.timeline_out_us:
            raise ValueError("trim range must stay inside clip")
        self._checkpoint()
        source_in = clip.source_time(new_in_us)
        source_out = clip.source_time(new_out_us)
        self.project.clips[index] = Clip(clip.asset_id, new_in_us, new_out_us, source_in, source_out, clip.rate).normalized()

    def source_time_at(self, timeline_us: int) -> int:
        for clip in sorted(self.project.clips, key=lambda c: c.timeline_in_us):
            if clip.timeline_in_us <= timeline_us <= clip.timeline_out_us:
                return clip.source_time(timeline_us)
        raise ValueError("timeline time is outside the primary sequence")
