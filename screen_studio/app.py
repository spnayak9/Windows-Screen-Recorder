from __future__ import annotations

from pathlib import Path
import tempfile

from .auto_zoom import suggest_zoom_regions
from .capture import CaptureRequest, SyntheticCaptureEngine
from .models import Clip, CursorSample, Project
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
        from PySide6.QtWidgets import QApplication, QLabel, QMainWindow, QPushButton, QVBoxLayout, QWidget
    except ImportError:
        import tkinter as tk

        root = tk.Tk()
        root.title("Screen Studio MVP")
        label = tk.Label(root, text="Screen Studio MVP\nPySide6 is not installed; headless demo is available.")
        label.pack(padx=24, pady=24)
        tk.Button(root, text="Create demo project", command=lambda: run_demo(Path(tempfile.gettempdir()) / "screen-studio-demo")).pack(pady=8)
        root.mainloop()
        return

    app = QApplication([])
    window = QMainWindow()
    window.setWindowTitle("Screen Studio MVP")
    button = QPushButton("Create demo project and render plan")
    button.clicked.connect(lambda: run_demo(Path(tempfile.gettempdir()) / "screen-studio-demo"))
    root = QWidget()
    layout = QVBoxLayout(root)
    layout.addWidget(QLabel("Clean-room screen recording/editor MVP"))
    layout.addWidget(button)
    window.setCentralWidget(root)
    window.resize(520, 180)
    window.show()
    app.exec()
