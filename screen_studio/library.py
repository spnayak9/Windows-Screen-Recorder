"""Local project library used by the browser page.

The library deliberately stores only project metadata and paths. Media remains
owned by the project and is never copied during a browser scan.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable

from .models import Project


@dataclass(frozen=True, slots=True)
class ProjectCard:
    path: Path
    project_id: str
    name: str
    duration_us: int
    modified_at: datetime
    media_count: int

    @property
    def duration_label(self) -> str:
        seconds = max(0, self.duration_us) / 1_000_000
        minutes, remainder = divmod(int(seconds), 60)
        return f"{minutes}:{remainder:02d}"


def default_library_root(root: str | Path | None = None) -> Path:
    return Path(root or (Path.cwd() / "build" / "projects"))


def scan_projects(root: str | Path | None = None) -> list[ProjectCard]:
    directory = default_library_root(root)
    if not directory.exists():
        return []
    cards: list[ProjectCard] = []
    for path in directory.rglob("*.screenstudio"):
        try:
            project = Project.load(path)
            cards.append(
                ProjectCard(
                    path=path,
                    project_id=project.project_id,
                    name=project.name or path.stem,
                    duration_us=project.duration_us,
                    modified_at=datetime.fromtimestamp(path.stat().st_mtime),
                    media_count=len(project.media),
                )
            )
        except (OSError, ValueError, TypeError):
            continue
    return sorted(cards, key=lambda card: card.modified_at, reverse=True)


def create_project(root: str | Path | None = None, name: str = "Untitled recording") -> tuple[Project, Path]:
    directory = default_library_root(root)
    directory.mkdir(parents=True, exist_ok=True)
    project = Project(name=name, duration_us=10_000_000)
    project_folder = directory / project.project_id
    project_folder.mkdir(parents=True, exist_ok=True)
    project_path = project_folder / f"{project.project_id}.screenstudio"
    project.save_atomic(project_path)
    return project, project_path


def filter_projects(cards: Iterable[ProjectCard], query: str) -> list[ProjectCard]:
    query = query.strip().casefold()
    if not query:
        return list(cards)
    return [card for card in cards if query in card.name.casefold() or query in card.path.name.casefold()]
