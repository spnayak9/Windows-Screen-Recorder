from __future__ import annotations

from pathlib import Path
import tempfile
import argparse

from .auto_zoom import suggest_zoom_regions
from .capture import CaptureRequest, SyntheticCaptureEngine
from .models import Clip, CursorSample, Project
from .export import export_project
from .render_plan import write_render_plan


def demo_project() -> Project:
    project = Project(duration_us=12_000_000)
    project.media = [{"id": "screen-1", "kind": "screen", "path": "synthetic://screen"}]
    project.clips = [Clip("screen-1", 0, project.duration_us, 0, project.duration_us)]
    project.cursor = [
        CursorSample(700_000, 0.30, 0.35, "move"),
        CursorSample(2_200_000, 0.32, 0.36, "click", 1),
        CursorSample(5_800_000, 0.70, 0.55, "click", 1),
    ]
    project.cameras = suggest_zoom_regions(project.cursor, project.duration_us)
    return project


def run_demo(output_dir: str | Path) -> Path:
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    project = demo_project()
    project_path = out / "demo.screenstudio"
    project.save_atomic(project_path)
    return write_render_plan(project, out / "demo.render-plan.json")


def launch() -> None:
    try:
        from PySide6.QtWidgets import QApplication
        from .ui import ScreenStudioWindow
    except ImportError:
        import tkinter as tk

        root = tk.Tk()
        root.title("Screen Studio")
        label = tk.Label(root, text="Screen Studio\nPySide6 is not installed; use --demo for a headless project.")
        label.pack(padx=24, pady=24)
        tk.Button(root, text="Create demo project", command=lambda: run_demo(Path(tempfile.gettempdir()) / "screen-studio-demo")).pack(pady=8)
        root.mainloop()
        return

    app = QApplication([])
    window = ScreenStudioWindow(demo_project())
    window.show()
    app.exec()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Screen Studio clean-room recorder/editor")
    parser.add_argument("--demo", action="store_true", help="create a deterministic demo project and render plan")
    parser.add_argument("--project", type=Path, help="open a .screenstudio project")
    parser.add_argument("--output", type=Path, help="output directory for --demo or output file for --export-plan")
    parser.add_argument("--export-plan", action="store_true", help="write a render plan for --project without opening the UI")
    parser.add_argument("--no-ui", action="store_true", help="never start the desktop UI")
    args = parser.parse_args(argv)

    if args.demo:
        destination = args.output or (Path.cwd() / "build" / "demo-output")
        plan = run_demo(destination)
        print(f"Project: {destination / 'demo.screenstudio'}")
        print(f"Render plan: {plan}")
        return 0

    if args.export_plan:
        if not args.project:
            parser.error("--export-plan requires --project")
        project = Project.load(args.project)
        destination = args.output or args.project.with_suffix(".render-plan.json")
        print(write_render_plan(project, destination))
        return 0

    if args.no_ui:
        parser.error("--no-ui requires --demo or --export-plan")
    if args.project:
        try:
            from PySide6.QtWidgets import QApplication
            from .ui import ScreenStudioWindow
        except ImportError:
            parser.error("PySide6 is required to open a project")
        app = QApplication([])
        window = ScreenStudioWindow(Project.load(args.project), args.project)
        window.show()
        return app.exec()
    launch()
    return 0
