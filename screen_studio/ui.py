from __future__ import annotations

from array import array
from datetime import datetime, timezone
import io
import os
from pathlib import Path
import json
import shutil
import tempfile
import time
import wave
from uuid import uuid4

from PySide6.QtCore import QObject, QPoint, QRectF, QRunnable, QThread, QThreadPool, QTimer, Qt, Signal, Slot
from PySide6.QtGui import QAction, QCursor, QFont, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QFrame,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QComboBox,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QTextEdit,
    QSizePolicy,
    QStackedWidget,
    QSpinBox,
    QDoubleSpinBox,
    QDialog,
    QDialogButtonBox,
    QMenu,
    QProgressBar,
    QProgressDialog,
    QSplitter,
    QStatusBar,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

try:  # Native WinMM playback for WAV asset inspection; no Qt Multimedia.
    import winsound
except ImportError:  # pragma: no cover - non-Windows development
    winsound = None

from .auto_zoom import suggest_zoom_regions
from .capture import CaptureRequest, create_engine
from .export import export_project
from .models import CameraRegion, Clip, CursorSample, Project
from .preview import PreviewWidget
from .render_plan import write_render_plan
from .library import ProjectCard, create_project, filter_projects, scan_projects
from .layers import ensure_elements, kind_for_path, make_element, normalize_element, track_for_kind
from .native_media import enumerate_sources
from .screen_capture import cursor_position, enumerate_monitors, enumerate_windows, window_rect
from .timeline import TimelineModel
from .sync import auto_sync_project, write_capture_manifest


class DeviceDiscoveryWorker(QObject):
    """Run native Media Foundation/WASAPI enumeration away from the UI thread."""

    finished = Signal(object)
    failed = Signal(str)

    @Slot()
    def run(self) -> None:
        try:
            self.finished.emit(enumerate_sources())
        except (ImportError, OSError, RuntimeError, ValueError) as exc:
            self.failed.emit(str(exc))


def _build_preview_audio_bytes(project: Project) -> bytes | None:
    """Mix placed PCM WAV assets for the editor's native WinMM preview."""
    media_by_id = {str(item.get("id")): item for item in project.media}
    sources: list[tuple[Path, int]] = []
    for element in project.elements:
        kind = str(element.get("kind", "")).casefold()
        track = str(element.get("track", "")).casefold()
        if kind not in {"audio", "system", "microphone"} and track != "audio":
            continue
        media = media_by_id.get(str(element.get("asset_id", "")))
        path = Path(str(media.get("path", ""))) if media and media.get("path") else None
        if path is not None and path.suffix.casefold() == ".wav" and path.is_file():
            sources.append((path, int(element.get("start_us", 0))))
    if not sources or project.duration_us <= 0:
        return None
    sample_rate = 48_000
    frame_count = max(1, round(project.duration_us * sample_rate / 1_000_000))
    mixed = array("h", [0]) * (frame_count * 2)
    added = False
    for path, start_us in sources:
        try:
            with wave.open(str(path), "rb") as handle:
                if handle.getsampwidth() != 2 or handle.getframerate() != sample_rate or handle.getnchannels() not in {1, 2}:
                    continue
                channels = handle.getnchannels()
                raw = handle.readframes(handle.getnframes())
        except (OSError, wave.Error):
            continue
        samples = array("h")
        samples.frombytes(raw)
        start_frame = max(0, round(start_us * sample_rate / 1_000_000))
        for index in range(len(samples) // channels):
            output_frame = start_frame + index
            if output_frame >= frame_count:
                break
            left = samples[index * channels]
            right = samples[index * channels + 1] if channels == 2 else left
            out_index = output_frame * 2
            mixed[out_index] = max(-32768, min(32767, mixed[out_index] + left))
            mixed[out_index + 1] = max(-32768, min(32767, mixed[out_index + 1] + right))
        added = True
    if not added:
        return None
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(mixed.tobytes())
    return buffer.getvalue()


class PreviewAudioWorker(QRunnable):
    class Signals(QObject):
        finished = Signal(object)

    def __init__(self, project: Project) -> None:
        super().__init__()
        self.project = Project.from_dict(project.to_dict())
        self.signals = self.Signals()

    def run(self) -> None:  # noqa: D401 - QRunnable API
        try:
            self.signals.finished.emit(_build_preview_audio_bytes(self.project))
        except (OSError, ValueError, TypeError, wave.Error):
            self.signals.finished.emit(None)


class ExportWorker(QObject):
    """Run the native Media Foundation export without freezing the editor."""

    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, project: Project, output: Path) -> None:
        super().__init__()
        self.project = project
        self.output = output

    @Slot()
    def run(self) -> None:
        try:
            self.finished.emit(export_project(self.project, self.output))
        except Exception as exc:  # noqa: BLE001 - report native errors to the UI
            self.failed.emit(str(exc))


class TimelineWidget(QWidget):
    playheadChanged = Signal(int)
    elementSelected = Signal(str)
    contextAction = Signal(str, str)
    addRequested = Signal(str, int)
    elementMoved = Signal(str, int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.project: Project | None = None
        self.time_us = 0
        self.selected_element_id = ""
        self._drag_element_id = ""
        self._drag_offset_us = 0
        self._dragging = False
        self._element_rects: dict[str, QRectF] = {}
        self.setMinimumHeight(220)
        self.setMouseTracking(True)

    def set_project(self, project: Project | None) -> None:
        self.project = project
        self.update()

    @staticmethod
    def _track_rows() -> dict[str, int]:
        return {"video": 42, "camera": 76, "audio": 110, "zoom": 144, "captions": 178}

    def _timeline_bounds(self) -> tuple[float, float]:
        return 38.0, float(max(40, self.width() - 34))

    def _time_at_x(self, x: float) -> int:
        if not self.project or self.project.duration_us <= 0:
            return 0
        left, right = self._timeline_bounds()
        ratio = min(1.0, max(0.0, (x - left) / max(1.0, right - left)))
        return round(ratio * self.project.duration_us)

    def set_time(self, time_us: int) -> None:
        self.time_us = max(0, int(time_us))
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API name
        from PySide6.QtGui import QColor, QPainter, QPen

        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#151a21"))
        project = self.project
        if not project or project.duration_us <= 0:
            painter.setPen(QColor("#9aa5b1"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Timeline is empty")
            return
        left, right = self._timeline_bounds()
        ruler_y = 22.0
        painter.setPen(QPen(QColor("#697586"), 1))
        duration = float(project.duration_us)
        for i in range(0, 11):
            x = left + (right - left) * i / 10
            painter.drawLine(x, ruler_y - 5, x, ruler_y + 5)
            painter.drawText(x - 20, 14, 40, 16, Qt.AlignmentFlag.AlignCenter, f"{duration * i / 10 / 1_000_000:.1f}")
        painter.setPen(Qt.PenStyle.NoPen)
        track_y = {"VIDEO": 42, "CAMERA": 76, "AUDIO": 110, "ZOOM": 144, "CAPTIONS": 178}
        track_color = {"VIDEO": "#2f80ed", "CAMERA": "#a66cff", "AUDIO": "#2dd4a7", "ZOOM": "#f59e0b", "CAPTIONS": "#e879f9"}
        elements = project.elements
        if elements:
            track_y_by_name = {"video": track_y["VIDEO"], "camera": track_y["CAMERA"], "audio": track_y["AUDIO"], "zoom": track_y["ZOOM"], "captions": track_y["CAPTIONS"]}
            colors = {"video": "#2f80ed", "camera": "#a66cff", "audio": "#2dd4a7", "zoom": "#f59e0b", "captions": "#e879f9"}
            self._element_rects = {}
            for element in elements:
                item = normalize_element(element)
                track = str(item.get("track", "video"))
                if track not in track_y_by_name:
                    continue
                start = left + (right - left) * int(item["start_us"]) / duration
                end = left + (right - left) * int(item["end_us"]) / duration
                element_rect = QRectF(start, track_y_by_name[track], max(4.0, end - start), 24)
                self._element_rects[str(item["id"])] = element_rect
                painter.setBrush(QColor(colors[track]))
                painter.drawRoundedRect(element_rect, 4, 4)
                if str(item["id"]) == self.selected_element_id:
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.setPen(QPen(QColor("#ffffff"), 2))
                    painter.drawRoundedRect(element_rect.adjusted(1, 1, -1, -1), 4, 4)
                    painter.setPen(Qt.PenStyle.NoPen)
                painter.setPen(QColor("#f4f7fb"))
                painter.drawText(element_rect.adjusted(6, 0, -4, 0), Qt.AlignmentFlag.AlignVCenter, str(item.get("label", item.get("kind", "media")))[:28])
                painter.setPen(Qt.PenStyle.NoPen)
        else:
            self._element_rects = {}
        # Every track exposes explicit insertion controls. They never mutate
        # the project by themselves; the editor opens a category-aware menu.
        for label, y in track_y.items():
            for x in (8.0, float(self.width() - 30)):
                button_rect = QRectF(x, y + 3, 22, 18)
                painter.setBrush(QColor("#242c36"))
                painter.setPen(QPen(QColor("#465466"), 1))
                painter.drawRoundedRect(button_rect, 4, 4)
                painter.setPen(QColor("#c7d0db"))
                painter.drawText(button_rect, Qt.AlignmentFlag.AlignCenter, "+")
                painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#ef4444"))
        playhead_x = left + (right - left) * min(duration, self.time_us) / duration
        painter.drawRect(playhead_x - 1, 28, 2, 180)
        painter.setPen(QColor("#c7d0db"))
        for label, y in track_y.items():
            painter.drawText(36, y + 18, label)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API name
        if event.button() == Qt.MouseButton.RightButton:
            element_id = self._element_at(event.position().x(), event.position().y())
            if element_id:
                self.selected_element_id = element_id
                self.elementSelected.emit(element_id)
                self.update()
            menu = QMenu(self)
            add_action = menu.addAction("Add media to timeline…")
            if element_id:
                menu.addSeparator()
                edit_action = menu.addAction("Edit element settings…")
                remove_action = menu.addAction("Remove element")
                move_left_action = menu.addAction("Move earlier")
                move_right_action = menu.addAction("Move later")
                bring_front_action = menu.addAction("Bring to front")
                send_back_action = menu.addAction("Send to back")
            else:
                edit_action = remove_action = move_left_action = move_right_action = bring_front_action = send_back_action = None
            chosen = menu.exec(event.globalPosition().toPoint())
            if chosen is add_action:
                self.contextAction.emit("add", "")
            elif element_id and chosen is edit_action:
                self.contextAction.emit("edit", element_id)
            elif element_id and chosen is remove_action:
                self.contextAction.emit("remove", element_id)
            elif element_id and chosen is move_left_action:
                self.contextAction.emit("left", element_id)
            elif element_id and chosen is move_right_action:
                self.contextAction.emit("right", element_id)
            elif element_id and chosen is bring_front_action:
                self.contextAction.emit("front", element_id)
            elif element_id and chosen is send_back_action:
                self.contextAction.emit("back", element_id)
            return
        if self.project and self.project.duration_us > 0 and event.button() == Qt.MouseButton.LeftButton:
            track_rows = self._track_rows()
            for track, y in track_rows.items():
                if QRectF(8, y + 3, 22, 18).contains(event.position()):
                    self.addRequested.emit(track, 0)
                    return
                if QRectF(self.width() - 30, y + 3, 22, 18).contains(event.position()):
                    self.addRequested.emit(track, self.project.duration_us)
                    return
            element_id = self._element_at(event.position().x(), event.position().y())
            if element_id:
                self.selected_element_id = element_id
                self.elementSelected.emit(element_id)
                element = next((item for item in self.project.elements if str(item.get("id")) == element_id), None)
                if element is not None:
                    self._drag_element_id = element_id
                    self._drag_offset_us = self._time_at_x(event.position().x()) - int(element.get("start_us", 0))
                    self._dragging = False
                self.update()
            else:
                self.playheadChanged.emit(self._time_at_x(event.position().x()))
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt API name
        if self.project and self._drag_element_id:
            element = next((item for item in self.project.elements if str(item.get("id")) == self._drag_element_id), None)
            if element is not None and event.buttons() & Qt.MouseButton.LeftButton:
                start = max(0, self._time_at_x(event.position().x()) - self._drag_offset_us)
                duration = max(1, int(element.get("end_us", start + 1)) - int(element.get("start_us", 0)))
                element["start_us"] = start
                element["end_us"] = start + duration
                self._dragging = True
                self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt API name
        if event.button() == Qt.MouseButton.LeftButton and self._drag_element_id:
            element = next((item for item in (self.project.elements if self.project else []) if str(item.get("id")) == self._drag_element_id), None)
            if element is not None and self._dragging:
                self.elementMoved.emit(self._drag_element_id, int(element.get("start_us", 0)))
            self._drag_element_id = ""
            self._dragging = False
        super().mouseReleaseEvent(event)

    def _element_at(self, x: float, y: float) -> str | None:
        for element_id, rect in getattr(self, "_element_rects", {}).items():
            if rect.contains(x, y):
                return element_id
        return None


class ProjectBrowserWidget(QWidget):
    """Local project library with a compact home screen for recent work."""

    new_project_requested = Signal()
    open_project_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.cards: list[ProjectCard] = []
        self.setObjectName("projectBrowser")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(16)

        header = QHBoxLayout()
        brand = QLabel("Screen Studio")
        brand.setObjectName("brandLabel")
        header.addWidget(brand)
        header.addStretch(1)
        new_button = QPushButton("＋  New project")
        new_button.setObjectName("primaryButton")
        new_button.clicked.connect(self.new_project_requested)
        header.addWidget(new_button)
        layout.addLayout(header)

        body = QHBoxLayout()
        body.setSpacing(20)
        navigation = QVBoxLayout()
        home = QPushButton("⌂  Home")
        home.setObjectName("navButtonActive")
        navigation.addWidget(home)
        navigation.addWidget(QPushButton("☁  Shared"))
        navigation.addWidget(QPushButton("▣  Raw recordings"))
        navigation.addSpacing(24)
        folders = QLabel("FOLDERS")
        folders.setObjectName("mutedLabel")
        navigation.addWidget(folders)
        navigation.addWidget(QPushButton("▰  Tutorials"))
        navigation.addStretch(1)
        navigation.addWidget(QPushButton("⚙  Settings"))
        body.addLayout(navigation, 0)

        content = QVBoxLayout()
        search_row = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search projects…")
        self.search.textChanged.connect(self._filter)
        search_row.addWidget(self.search, 1)
        import_button = QPushButton("Import project")
        import_button.clicked.connect(self._import)
        search_row.addWidget(import_button)
        content.addLayout(search_row)

        filters = QHBoxLayout()
        for label in ("All", "Last 7 days", "Last 30 days"):
            button = QPushButton(label)
            button.setCheckable(True)
            button.setChecked(label == "All")
            filters.addWidget(button)
        filters.addStretch(1)
        filters.addWidget(QLabel("Sort: Recently edited"))
        content.addLayout(filters)

        self.project_list = QListWidget()
        self.project_list.setObjectName("projectCards")
        self.project_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.project_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.project_list.setMovement(QListWidget.Movement.Static)
        self.project_list.setSpacing(16)
        self.project_list.setMinimumHeight(360)
        self.project_list.itemDoubleClicked.connect(self._open_item)
        content.addWidget(self.project_list, 1)
        body.addLayout(content, 1)
        layout.addLayout(body, 1)
        self.reload()

    def reload(self) -> None:
        self.cards = scan_projects()
        self._filter(self.search.text() if hasattr(self, "search") else "")

    def _filter(self, query: str) -> None:
        self.project_list.clear()
        for card in filter_projects(self.cards, query):
            item = QListWidgetItem(
                f"{card.name}\n{card.duration_label}  •  {card.modified_at.strftime('%b %d')}\n{card.media_count} media"
            )
            item.setData(Qt.ItemDataRole.UserRole, card)
            item.setSizeHint(item.sizeHint().expandedTo(item.sizeHint()))
            self.project_list.addItem(item)
        if not self.project_list.count():
            empty = QListWidgetItem("No projects yet\n\nCreate a recording to start editing")
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            self.project_list.addItem(empty)

    def _open_item(self, item: QListWidgetItem) -> None:
        card = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(card, ProjectCard):
            self.open_project_requested.emit(str(card.path))

    def _import(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(self, "Import Screen Studio project", "", "Screen Studio project (*.screenstudio)")
        if filename:
            self.open_project_requested.emit(filename)


class AssetPreviewWindow(QDialog):
    """Open a project asset without invoking Qt Multimedia or FFmpeg."""

    VIDEO_SUFFIXES = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}
    AUDIO_SUFFIXES = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg"}

    def __init__(self, path: Path, *, text: str | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.path = path
        self.player = None
        self.video_label = None
        self.play_button = None
        self.position_slider = None
        self._preview: PreviewWidget | None = None
        self._playing = False
        self._asset_time_us = 0
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._advance_video)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle(f"Asset preview — {path.name}")
        self.resize(760, 480)
        layout = QVBoxLayout(self)
        header = QLabel(str(path))
        header.setWordWrap(True)
        layout.addWidget(header)

        suffix = path.suffix.casefold()
        if text is not None or suffix in {".json", ".txt", ".log", ".csv", ".bin"}:
            editor = QTextEdit()
            editor.setReadOnly(True)
            if text is None:
                try:
                    text = path.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    text = path.read_bytes().hex(" ") if path.is_file() else f"File is unavailable:\n{path}"
            editor.setPlainText(text)
            layout.addWidget(editor, 1)
            return

        if suffix in self.VIDEO_SUFFIXES:
            self._preview = PreviewWidget()
            self._preview.setMinimumSize(480, 270)
            media_id = f"asset:{path.resolve()}"
            preview_project = Project(
                duration_us=300_000_000,
                media=[{"id": media_id, "kind": "screen", "path": str(path.resolve())}],
                elements=[make_element(media_id, "screen", 0, 300_000_000, track="video", label=path.name)],
            )
            self._preview.set_project(preview_project)
            layout.addWidget(self._preview, 1)
            controls = QHBoxLayout()
            self.play_button = QPushButton("Play")
            self.play_button.clicked.connect(self._toggle_play)
            self.position_slider = QSlider(Qt.Orientation.Horizontal)
            self.position_slider.setRange(0, 300_000_000)
            self.position_slider.sliderMoved.connect(self._seek_video)
            controls.addWidget(self.play_button)
            controls.addWidget(self.position_slider, 1)
            layout.addLayout(controls)
            self._seek_video(0)
            return

        if suffix in self.AUDIO_SUFFIXES:
            label = QLabel("Audio ready — press Play")
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(label, 1)
            controls = QHBoxLayout()
            self.play_button = QPushButton("Play")
            self.play_button.clicked.connect(self._toggle_play)
            controls.addWidget(self.play_button)
            layout.addLayout(controls)
            return

        layout.addWidget(QLabel(f"Cannot preview this asset type in the native viewer:\n{path}"), 1)

    def _toggle_play(self) -> None:
        if self.play_button is None:
            return
        if self._preview is not None:
            self._playing = not self._playing
            if self._playing:
                self._timer.start()
            else:
                self._timer.stop()
            self.play_button.setText("Pause" if self._playing else "Play")
            return
        if winsound is not None and self.path.suffix.casefold() == ".wav" and self.path.is_file():
            if self._playing:
                winsound.PlaySound(None, winsound.SND_PURGE)
                self._playing = False
            else:
                winsound.PlaySound(str(self.path), winsound.SND_FILENAME | winsound.SND_ASYNC)
                self._playing = True
            self.play_button.setText("Stop" if self._playing else "Play")

    def _seek_video(self, value: int) -> None:
        self._asset_time_us = max(0, int(value))
        if self.position_slider is not None and self.position_slider.value() != self._asset_time_us:
            self.position_slider.blockSignals(True)
            self.position_slider.setValue(self._asset_time_us)
            self.position_slider.blockSignals(False)
        if self._preview is not None:
            self._preview.set_time(self._asset_time_us)

    def _advance_video(self) -> None:
        if self._preview is None:
            return
        next_time = self._asset_time_us + 33_000
        if next_time >= 300_000_000:
            self._playing = False
            self._timer.stop()
            if self.play_button is not None:
                self.play_button.setText("Play")
            next_time = 0
        self._seek_video(next_time)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API name
        if winsound is not None and self.path.suffix.casefold() == ".wav":
            winsound.PlaySound(None, winsound.SND_PURGE)
        self._timer.stop()
        super().closeEvent(event)

    def _start_playback(self) -> None:
        # Kept as a compatibility hook for callers from older project files.
        if self.play_button is not None:
            self._toggle_play()


class RecordingSettingsDialog(QDialog):
    """Capture/export settings kept out of the editing inspector."""

    def __init__(self, window: "ScreenStudioWindow", parent: QWidget | None = None) -> None:
        super().__init__(parent or window)
        self.setWindowTitle("Recording and export settings")
        self.setMinimumSize(480, 420)
        self.setSizeGripEnabled(True)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.source = QComboBox()
        self.source.addItem("Entire display", "monitor")
        self.source.addItem("Application window", "window")
        self.source.setCurrentIndex(max(0, self.source.findData(window.source_combo.currentData())))
        self.width = QSpinBox()
        self.width.setRange(320, 7680)
        self.width.setValue(int(window.capture_settings.get("width", 1920)))
        self.height = QSpinBox()
        self.height.setRange(240, 4320)
        self.height.setValue(int(window.capture_settings.get("height", 1080)))
        self.fps = QSpinBox()
        self.fps.setRange(1, 240)
        self.fps.setValue(int(window.capture_settings.get("fps", 60)))
        self.video_format = QComboBox()
        self.video_format.addItem("MP4 / H.264 (native Media Foundation)", "mp4_h264")
        self.video_format.setCurrentIndex(max(0, self.video_format.findData(window.capture_settings.get("video_format", "mp4_h264"))))
        self.decoder_mode = QComboBox()
        self.decoder_mode.addItem("Automatic native transforms", "auto")
        self.decoder_mode.addItem("Software transforms", "software")
        self.decoder_mode.setCurrentIndex(max(0, self.decoder_mode.findData(window.capture_settings.get("decoder_mode", "auto"))))
        self.decoder_mode.setToolTip("WGC frames are already decoded. This choice controls Media Foundation camera transforms.")
        self.codec = QComboBox()
        for index in range(window.codec_combo.count()):
            self.codec.addItem(window.codec_combo.itemText(index), window.codec_combo.itemData(index))
        self.codec.setCurrentIndex(max(0, self.codec.findData(window.codec_combo.currentData())))
        self.quality = QComboBox()
        for index in range(window.quality_combo.count()):
            self.quality.addItem(window.quality_combo.itemText(index), window.quality_combo.itemData(index))
        self.quality.setCurrentIndex(max(0, self.quality.findData(window.quality_combo.currentData())))
        self.container = QComboBox()
        self.container.addItems(["MP4", "MKV", "WebM"])
        self.system_audio = QCheckBox("Windows system audio (WASAPI loopback)")
        self.system_audio.setChecked(window.system_audio_checkbox.isChecked())
        self.microphone = QCheckBox("Microphone (WASAPI)")
        self.microphone.setChecked(window.microphone_checkbox.isChecked())
        self.camera = QCheckBox("Camera feed")
        self.camera.setChecked(window.webcam_enabled.isChecked())
        self.camera_frame = QComboBox()
        for index in range(window.webcam_frame_combo.count()):
            self.camera_frame.addItem(window.webcam_frame_combo.itemText(index), window.webcam_frame_combo.itemData(index))
        self.camera_frame.setCurrentIndex(max(0, self.camera_frame.findData(window.webcam_frame_combo.currentData())))
        self.camera_fit = QComboBox()
        for index in range(window.webcam_fit_combo.count()):
            self.camera_fit.addItem(window.webcam_fit_combo.itemText(index), window.webcam_fit_combo.itemData(index))
        self.camera_fit.setCurrentIndex(max(0, self.camera_fit.findData(window.webcam_fit_combo.currentData())))
        self.camera_mirror = QCheckBox("Mirror camera feed")
        self.camera_mirror.setChecked(window.webcam_mirror.isChecked())
        self.camera_rotation = QComboBox()
        for angle in (0, 90, 180, 270):
            self.camera_rotation.addItem(f"{angle}°", angle)
        self.camera_rotation.setCurrentIndex(max(0, self.camera_rotation.findData(int(window.capture_settings.get("camera_rotation", 0)))))
        self.camera_flip_vertical = QCheckBox("Flip camera vertically")
        self.camera_flip_vertical.setChecked(bool(window.capture_settings.get("camera_flip_vertical", False)))
        self.camera_mode = QComboBox()
        for index in range(window.camera_mode_combo.count()):
            self.camera_mode.addItem(window.camera_mode_combo.itemText(index), window.camera_mode_combo.itemData(index))
        current_mode = window.camera_mode_combo.currentData()
        mode_index = self.camera_mode.findData(current_mode)
        if mode_index >= 0:
            self.camera_mode.setCurrentIndex(mode_index)
        self.camera_format = QComboBox()
        camera_data = window.camera_combo.currentData()
        formats = {"auto"}
        if isinstance(camera_data, dict):
            formats.update(str(item.get("format", "auto")).casefold() for item in camera_data.get("capabilities", []) if isinstance(item, dict))
        for value in sorted(formats):
            self.camera_format.addItem("Automatic" if value == "auto" else value.upper(), value)
        selected_format = str(window.capture_settings.get("camera_format", "auto"))
        format_index = self.camera_format.findData(selected_format)
        if format_index >= 0:
            self.camera_format.setCurrentIndex(format_index)
        self.camera_decoder = QComboBox()
        self.camera_decoder.addItem("Automatic hardware transforms", "auto")
        self.camera_decoder.addItem("Software transforms", "software")
        self.microphone_rate = QComboBox()
        self.microphone_rate.addItem("44.1 kHz", 44100)
        self.microphone_rate.addItem("48 kHz", 48000)
        self.microphone_rate.setCurrentIndex(max(0, self.microphone_rate.findData(int(window.capture_settings.get("microphone_sample_rate", 48000)))))
        self.microphone_channels = QComboBox()
        self.microphone_channels.addItem("Mono", 1)
        self.microphone_channels.addItem("Stereo", 2)
        self.microphone_channels.setCurrentIndex(max(0, self.microphone_channels.findData(int(window.capture_settings.get("microphone_channels", 2)))))
        self.microphone_bits = QComboBox()
        self.microphone_bits.addItem("16-bit PCM", 16)
        self.microphone_bits.addItem("24-bit PCM", 24)
        self.microphone_bits.setCurrentIndex(max(0, self.microphone_bits.findData(int(window.capture_settings.get("microphone_bits", 16)))))
        self.microphone_format = QComboBox()
        self.microphone_format.addItem("WAV / PCM (native)", "wav_pcm")
        form.addRow("Capture source", self.source)
        form.addRow("Width", self.width)
        form.addRow("Height", self.height)
        form.addRow("Frame rate", self.fps)
        form.addRow("Video format", self.video_format)
        form.addRow("Native encoder", self.codec)
        form.addRow("Quality", self.quality)
        form.addRow("Decoder transforms", self.decoder_mode)
        form.addRow(self.camera)
        form.addRow("Camera mode", self.camera_mode)
        form.addRow("Camera input format", self.camera_format)
        form.addRow("Camera decoder", self.camera_decoder)
        form.addRow("Camera frame", self.camera_frame)
        form.addRow("Camera framing", self.camera_fit)
        form.addRow(self.camera_mirror)
        form.addRow("Camera rotation", self.camera_rotation)
        form.addRow(self.camera_flip_vertical)
        form.addRow(self.system_audio)
        form.addRow(self.microphone)
        form.addRow("Microphone sample rate", self.microphone_rate)
        form.addRow("Microphone channels", self.microphone_channels)
        form.addRow("Microphone depth", self.microphone_bits)
        form.addRow("Microphone format", self.microphone_format)
        form_panel = QWidget()
        form_panel.setLayout(form)
        form_panel.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        scroll = QScrollArea()
        scroll.setObjectName("recordingSettingsScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setWidget(form_panel)
        layout.addWidget(scroll, 1)
        help_label = QLabel("Screen capture uses native WGC/D3D11. Camera and audio use native Media Foundation/WASAPI. The screen has no decoder stage; the decoder choice applies to camera transforms.")
        help_label.setWordWrap(True)
        help_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        layout.addWidget(help_label, 0)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons, 0)
        available = (self.screen() or QApplication.primaryScreen()).availableGeometry() if (self.screen() or QApplication.primaryScreen()) else None
        if available is not None:
            self.setMaximumHeight(max(480, available.height() - 64))
            self.resize(min(820, max(520, available.width() - 120)), min(860, max(520, available.height() - 96)))
        else:
            self.resize(680, 760)

    def apply(self, window: "ScreenStudioWindow") -> None:
        source_index = window.source_combo.findData(self.source.currentData())
        if source_index >= 0:
            window.source_combo.setCurrentIndex(source_index)
        window.codec_combo.setCurrentIndex(max(0, window.codec_combo.findData(self.codec.currentData())))
        window.quality_combo.setCurrentIndex(max(0, window.quality_combo.findData(self.quality.currentData())))
        window.webcam_enabled.setChecked(self.camera.isChecked())
        window.system_audio_checkbox.setChecked(self.system_audio.isChecked())
        window.microphone_checkbox.setChecked(self.microphone.isChecked())
        mode_index = window.camera_mode_combo.findData(self.camera_mode.currentData())
        if mode_index >= 0:
            window.camera_mode_combo.setCurrentIndex(mode_index)
        frame_index = window.webcam_frame_combo.findData(self.camera_frame.currentData())
        if frame_index >= 0:
            window.webcam_frame_combo.setCurrentIndex(frame_index)
        fit_index = window.webcam_fit_combo.findData(self.camera_fit.currentData())
        if fit_index >= 0:
            window.webcam_fit_combo.setCurrentIndex(fit_index)
        window.webcam_mirror.setChecked(self.camera_mirror.isChecked())
        rotation_index = window.webcam_rotation_combo.findData(self.camera_rotation.currentData())
        if rotation_index >= 0:
            window.webcam_rotation_combo.setCurrentIndex(rotation_index)
        window.webcam_flip_vertical.setChecked(self.camera_flip_vertical.isChecked())
        window.capture_settings = {
            "width": self.width.value(),
            "height": self.height.value(),
            "fps": self.fps.value(),
            "container": "mp4",
            "video_format": str(self.video_format.currentData() or "mp4_h264"),
            "decoder_mode": str(self.decoder_mode.currentData() or "auto"),
            "camera_frame": str(self.camera_frame.currentData() or "rounded"),
            "camera_fit": str(self.camera_fit.currentData() or "fit"),
            "camera_mirror": self.camera_mirror.isChecked(),
            "camera_rotation": int(self.camera_rotation.currentData() or 0),
            "camera_flip_vertical": self.camera_flip_vertical.isChecked(),
            "camera_format": str(self.camera_format.currentData() or "auto"),
            "camera_decoder_mode": str(self.camera_decoder.currentData() or "auto"),
            "microphone_sample_rate": int(self.microphone_rate.currentData() or 48000),
            "microphone_channels": int(self.microphone_channels.currentData() or 2),
            "microphone_bits": int(self.microphone_bits.currentData() or 16),
            "microphone_format": str(self.microphone_format.currentData() or "wav_pcm"),
        }


class RecordingHud(QWidget):
    """User-visible recording controls excluded from Windows capture."""

    pauseRequested = Signal()
    stopRequested = Signal()
    settingsRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet("QWidget#recordingHud { background:#161b22; border:1px solid #3b4654; border-radius:10px; } QPushButton { padding:5px 9px; }")
        self.setObjectName("recordingHud")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        self.duration_label = QLabel("00:00")
        self.duration_label.setMinimumWidth(52)
        self.pause_button = QPushButton("Pause")
        stop_button = QPushButton("Stop")
        settings_button = QPushButton("⚙")
        self.pause_button.clicked.connect(self.pauseRequested)
        stop_button.clicked.connect(self.stopRequested)
        settings_button.clicked.connect(self.settingsRequested)
        layout.addWidget(QLabel("● Recording"))
        layout.addWidget(self.duration_label)
        layout.addWidget(self.pause_button)
        layout.addWidget(settings_button)
        layout.addWidget(stop_button)
        self._started_ns = 0
        self._paused_ns = 0
        self._pause_started_ns = 0
        self._drag_offset: QPoint | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._update_duration)

    def start_recording(self) -> None:
        self._started_ns = time.perf_counter_ns()
        self._paused_ns = 0
        self._pause_started_ns = 0
        self.pause_button.setText("Pause")
        self._timer.start()
        self.show()
        self.raise_()
        self._exclude_from_capture()

    def set_paused(self, paused: bool) -> None:
        now = time.perf_counter_ns()
        if paused and not self._pause_started_ns:
            self._pause_started_ns = now
            self.pause_button.setText("Resume")
        elif not paused and self._pause_started_ns:
            self._paused_ns += now - self._pause_started_ns
            self._pause_started_ns = 0
            self.pause_button.setText("Pause")

    def _update_duration(self) -> None:
        now = self._pause_started_ns or time.perf_counter_ns()
        elapsed = max(0, (now - self._started_ns - self._paused_ns) // 1_000_000_000)
        self.duration_label.setText(f"{elapsed // 60:02d}:{elapsed % 60:02d}")

    def _exclude_from_capture(self) -> None:
        if not hasattr(self, "winId"):
            return
        try:
            import ctypes
            # WDA_EXCLUDEFROMCAPTURE is supported by Windows 10 2004+.
            ctypes.windll.user32.SetWindowDisplayAffinity(int(self.winId()), 0x11)
        except (AttributeError, OSError):
            pass

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API name
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt API name
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt API name
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = None
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API name
        self._timer.stop()
        super().closeEvent(event)


class ScreenStudioWindow(QMainWindow):
    def __init__(self, project: Project | None = None, project_path: Path | None = None) -> None:
        super().__init__()
        self._opened_with_project = project is not None
        self.project = project or Project(duration_us=10_000_000)
        self.project_path = project_path
        self.timeline = TimelineModel(self.project)
        self.capture_engine = None
        self.capture_request: CaptureRequest | None = None
        self.capture_started_ns = 0
        self.capture_started_utc: datetime | None = None
        self.capture_id = ""
        self.capture_index = 0
        self.capture_settings: dict[str, object] = {
            "width": 1920,
            "height": 1080,
            "fps": 60,
            "container": "mp4",
            "video_format": "mp4_h264",
            "decoder_mode": "auto",
            "camera_frame": "rounded",
            "camera_fit": "fit",
            "camera_mirror": False,
            "camera_rotation": 0,
            "camera_flip_vertical": False,
            "camera_format": "auto",
            "camera_decoder_mode": "auto",
            "microphone_sample_rate": 48000,
            "microphone_channels": 2,
            "microphone_bits": 16,
            "microphone_format": "wav_pcm",
        }
        self._capture_paused = False
        self._cursor_capture_rect: tuple[int, int, int, int] | None = None
        self.capture_manifest_path: Path | None = None
        self.playing = False
        self._discovery_thread: QThread | None = None
        self._discovery_worker: DeviceDiscoveryWorker | None = None
        self._discovered_sources: dict[str, list[dict]] = {}
        self._asset_windows: list[AssetPreviewWindow] = []
        self._export_thread: QThread | None = None
        self._export_worker: ExportWorker | None = None
        self._export_progress: QProgressDialog | None = None
        self._preview_audio_bytes: bytes | None = None
        self._preview_audio_temp: Path | None = None
        self._preview_audio_pool = QThreadPool(self)
        self._preview_audio_worker: PreviewAudioWorker | None = None
        self._preview_audio_generation = 0
        self._build_ui()
        self.hud = RecordingHud(self)
        self.hud.pauseRequested.connect(self._toggle_capture_pause)
        self.hud.stopRequested.connect(self._stop_capture)
        self.hud.settingsRequested.connect(self._open_recording_settings)
        self._toggle_webcam_overlay(True)
        self._refresh_ui()
        if not self._opened_with_project:
            self._show_browser()
        else:
            self._show_editor()

    def _build_ui(self) -> None:
        self.setWindowTitle(self.project.name or "Screen Studio")
        self.setStyleSheet(
            """
            QMainWindow, QWidget { background: #0d0f12; color: #e8edf3; }
            QLabel { color: #e8edf3; }
            QLabel#brandLabel { font-size: 20px; font-weight: 700; }
            QLabel#mutedLabel { color: #7f8997; font-size: 11px; font-weight: 600; }
            QPushButton { background: #1b2027; border: 1px solid #303844; border-radius: 7px; padding: 7px 11px; color: #e8edf3; }
            QPushButton:hover { background: #262e39; border-color: #4e5d70; }
            QPushButton:checked, QPushButton#navButtonActive { background: #202832; border-color: #2f80ed; }
            QPushButton#primaryButton { background: #1683f8; border-color: #1683f8; color: white; font-weight: 700; }
            QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox { background: #15191f; border: 1px solid #303844; border-radius: 6px; padding: 6px; color: #e8edf3; }
            QListWidget, QTabWidget::pane, QGroupBox { background: #15191f; border: 1px solid #303844; border-radius: 8px; }
            QListWidget#projectCards { background: #15191f; border: 0; }
            QListWidget#projectCards::item { background: #20242b; border-radius: 8px; padding: 14px; margin: 4px; min-width: 210px; min-height: 94px; }
            QListWidget#projectCards::item:hover { background: #29313c; }
            QTabBar::tab { background: #15191f; color: #9da8b7; padding: 9px 12px; border: 0; }
            QTabBar::tab:selected { color: #ffffff; border-bottom: 2px solid #2f80ed; }
            QSlider::groove:horizontal { height: 4px; background: #303844; }
            QSlider::handle:horizontal { width: 14px; margin: -5px 0; background: #2f80ed; border-radius: 7px; }
            QStatusBar { background: #11151a; color: #9da8b7; }
            QToolTip { background: #20242b; color: white; border: 1px solid #4e5d70; }
            """
        )
        self.setMinimumSize(900, 650)
        self.resize(1280, 800)
        self.setStatusBar(QStatusBar(self))
        self.export_progress_bar = QProgressBar(self)
        self.export_progress_bar.setRange(0, 0)
        self.export_progress_bar.setMaximumWidth(180)
        self.export_progress_bar.hide()
        self.statusBar().addPermanentWidget(self.export_progress_bar)
        self._build_menu()

        self.preview = PreviewWidget()
        self.preview.setMinimumSize(320, 220)
        self.preview.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.preview.clicked.connect(self._preview_clicked)
        self.timeline_view = TimelineWidget()
        self.timeline_view.playheadChanged.connect(self._set_time)
        self.timeline_view.contextAction.connect(self._timeline_context_action)
        self.timeline_view.addRequested.connect(self._timeline_add_at)
        self.timeline_view.elementMoved.connect(self._timeline_element_moved)
        self.timeline_view.elementSelected.connect(self._select_element)
        self.time_slider = QSlider(Qt.Orientation.Horizontal)
        self.time_slider.setRange(0, 10_000_000)
        self.time_slider.valueChanged.connect(self._set_time)

        self.info_label = QLabel()
        self.info_label.setWordWrap(True)
        self.zoom_list = QListWidget()
        self.zoom_list.setMinimumHeight(100)
        self.zoom_list.setMaximumHeight(180)
        self.zoom_scale = QDoubleSpinBox()
        self.zoom_scale.setRange(1.0, 4.0)
        self.zoom_scale.setSingleStep(0.1)
        self.zoom_scale.setValue(1.8)
        self.split_button = QPushButton("Split at playhead")
        self.split_button.clicked.connect(self._split_at_playhead)
        self.trim_button = QPushButton("Trim clip to playhead")
        self.trim_button.clicked.connect(self._trim_at_playhead)
        self.keyframe_button = QPushButton("Add zoom keyframe")
        self.keyframe_button.clicked.connect(self._add_zoom_keyframe)
        zoom_group = QGroupBox("Timeline tools")
        zoom_form = QFormLayout(zoom_group)
        zoom_form.addRow("Zoom scale", self.zoom_scale)
        zoom_form.addRow(self.keyframe_button)
        zoom_form.addRow(self.split_button)
        zoom_form.addRow(self.trim_button)

        self.source_combo = QComboBox()
        self.source_combo.addItem("Display", "monitor")
        self.source_combo.addItem("Window", "window")
        self.source_combo.currentIndexChanged.connect(self._refresh_capture_targets)
        self.capture_target = QComboBox()
        self.capture_target.addItem("Primary display (automatic)", 0)
        refresh_targets = QPushButton("Refresh targets")
        refresh_targets.clicked.connect(self._refresh_capture_targets)
        self.codec_combo = QComboBox()
        self.codec_combo.addItem("Native H.264 — automatic hardware", "native_h264_auto")
        self.codec_combo.addItem("Native H.264 — software", "native_h264_software")
        self.codec_combo.addItem("Native H.264 — maximum quality", "native_h264_auto_max")
        self.quality_combo = QComboBox()
        self.quality_combo.addItem("High quality", "high")
        self.quality_combo.addItem("Maximum quality", "maximum")
        capture_group = QGroupBox("Capture source")
        capture_form = QFormLayout(capture_group)
        capture_form.addRow("Source", self.source_combo)
        capture_form.addRow("Target", self.capture_target)
        capture_form.addRow(refresh_targets)
        capture_form.addRow("Encoder", self.codec_combo)
        capture_form.addRow("Quality", self.quality_combo)

        self.camera_combo = QComboBox()
        self.camera_mode_combo = QComboBox()
        self.camera_combo.currentIndexChanged.connect(self._refresh_camera_modes)
        self.microphone_combo = QComboBox()
        self.system_audio_checkbox = QCheckBox("System audio track (WASAPI)")
        self.microphone_checkbox = QCheckBox("Microphone track (WASAPI)")
        self.system_audio_checkbox.setToolTip("Record the Windows loopback endpoint as a separate timeline track.")
        self.microphone_checkbox.setToolTip("Record the selected microphone as a separate timeline track.")
        self.device_status_label = QLabel()
        self.device_status_label.setWordWrap(True)
        self.camera_combo.addItem("Discovering cameras…", None)
        self.camera_mode_combo.addItem("Waiting for camera inventory", {"width": 0, "height": 0, "fps": 0, "format": "auto"})
        self.microphone_combo.addItem("Discovering microphones…", None)
        refresh_devices = QPushButton("Refresh native devices")
        refresh_devices.clicked.connect(self._refresh_capture_devices)
        devices_group = QGroupBox("Native device discovery (tracks next)")
        devices_form = QFormLayout(devices_group)
        devices_form.addRow("Camera", self.camera_combo)
        devices_form.addRow("Camera mode", self.camera_mode_combo)
        devices_form.addRow("Microphone", self.microphone_combo)
        devices_form.addRow(self.system_audio_checkbox)
        devices_form.addRow(self.microphone_checkbox)
        devices_form.addRow(refresh_devices)
        devices_form.addRow(self.device_status_label)

        for form in (zoom_form, capture_form, devices_form):
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        self.cursor_size_slider = QSlider(Qt.Orientation.Horizontal)
        self.cursor_size_slider.setRange(50, 200)
        self.cursor_size_slider.setValue(100)
        self.cursor_effect_combo = QComboBox()
        self.cursor_effect_combo.addItems(["None", "Ripple", "Spotlight", "Burst"])
        self.cursor_effect_combo.currentTextChanged.connect(self._update_cursor_style)
        self.cursor_size_slider.valueChanged.connect(self._update_cursor_style)
        self.cursor_mode_combo = QComboBox()
        self.cursor_mode_combo.addItem("Free cursor", "free")
        self.cursor_mode_combo.addItem("Still cursor · camera follows", "still")
        self.cursor_mode_combo.currentIndexChanged.connect(self._cursor_mode_changed)
        cursor_form = QFormLayout()
        cursor_form.addRow("Presentation", self.cursor_mode_combo)
        cursor_form.addRow("Cursor size", self.cursor_size_slider)
        cursor_form.addRow("Click effect", self.cursor_effect_combo)
        cursor_form.addRow(QCheckBox("Scale cursor on click"))
        cursor_form.addRow(QCheckBox("Hide cursor when idle"))
        cursor_tab = QWidget()
        cursor_tab.setLayout(cursor_form)

        self.webcam_enabled = QCheckBox("Show webcam overlay")
        self.webcam_enabled.setChecked(True)
        self.webcam_enabled.toggled.connect(self._toggle_webcam_overlay)
        self.webcam_frame_combo = QComboBox()
        self.webcam_frame_combo.addItem("Rectangle", "rectangle")
        self.webcam_frame_combo.addItem("Rounded rectangle", "rounded")
        self.webcam_frame_combo.addItem("Circle", "circle")
        self.webcam_frame_combo.addItem("Pill", "pill")
        self.webcam_frame_combo.addItem("Hexagon", "hexagon")
        self.webcam_frame_combo.addItem("Custom octagon", "custom")
        self.webcam_frame_combo.currentIndexChanged.connect(self._update_webcam_overlay)
        self.webcam_fit_combo = QComboBox()
        self.webcam_fit_combo.addItem("Fit / contain", "fit")
        self.webcam_fit_combo.addItem("Center / cover", "center")
        self.webcam_fit_combo.addItem("Stretch", "stretch")
        self.webcam_fit_combo.currentIndexChanged.connect(self._update_webcam_overlay)
        self.webcam_mirror = QCheckBox("Mirror camera")
        self.webcam_mirror.toggled.connect(self._update_webcam_overlay)
        self.webcam_rotation_combo = QComboBox()
        for angle in (0, 90, 180, 270):
            self.webcam_rotation_combo.addItem(f"{angle}°", angle)
        self.webcam_rotation_combo.currentIndexChanged.connect(self._update_webcam_overlay)
        self.webcam_flip_vertical = QCheckBox("Flip camera vertically")
        self.webcam_flip_vertical.toggled.connect(self._update_webcam_overlay)
        self.webcam_scale = QDoubleSpinBox()
        self.webcam_scale.setRange(0.1, 0.6)
        self.webcam_scale.setSingleStep(0.01)
        self.webcam_scale.setValue(0.22)
        self.webcam_scale.valueChanged.connect(self._update_webcam_overlay)
        camera_form = QFormLayout()
        camera_form.addRow(self.webcam_enabled)
        camera_form.addRow("Frame", self.webcam_frame_combo)
        camera_form.addRow("Framing", self.webcam_fit_combo)
        camera_form.addRow("Size", self.webcam_scale)
        camera_form.addRow(self.webcam_mirror)
        camera_form.addRow("Rotation", self.webcam_rotation_combo)
        camera_form.addRow(self.webcam_flip_vertical)
        camera_tab = QWidget()
        camera_tab.setLayout(camera_form)

        audio_form = QFormLayout()
        audio_form.addRow("Microphone", self.microphone_combo)
        audio_form.addRow(self.microphone_checkbox)
        audio_form.addRow(self.system_audio_checkbox)
        audio_form.addRow(QLabel("Audio tracks remain independently editable in the timeline."))
        audio_tab = QWidget()
        audio_tab.setLayout(audio_form)

        captions_form = QFormLayout()
        self.captions_enabled = QCheckBox("Show captions")
        self.captions_enabled.setChecked(bool(self.project.captions))
        captions_form.addRow(self.captions_enabled)
        captions_form.addRow(QLabel("Local transcription keeps speech on this machine."))
        transcribe_button = QPushButton("Transcribe locally")
        transcribe_button.clicked.connect(self._transcribe_locally)
        captions_form.addRow(transcribe_button)
        captions_tab = QWidget()
        captions_tab.setLayout(captions_form)

        self.background_combo = QComboBox()
        self.background_combo.addItems(["Solid", "Gradient", "Image", "Wallpaper"])
        self.padding_spin = QSpinBox()
        self.padding_spin.setRange(0, 400)
        self.padding_spin.setValue(int(self.project.style.get("padding", 48)))
        self.corner_spin = QSpinBox()
        self.corner_spin.setRange(0, 120)
        self.corner_spin.setValue(int(self.project.style.get("corner_radius", 16)))
        self.canvas_combo = QComboBox()
        self.canvas_combo.addItems(["1920 × 1080", "1080 × 1920", "1080 × 1080", "1280 × 720"])
        canvas_form = QFormLayout()
        canvas_form.addRow("Canvas", self.canvas_combo)
        canvas_form.addRow("Background", self.background_combo)
        canvas_form.addRow("Padding", self.padding_spin)
        canvas_form.addRow("Corners", self.corner_spin)
        canvas_tab = QWidget()
        canvas_tab.setLayout(canvas_form)

        self.export_format_combo = QComboBox()
        self.export_format_combo.addItems(["MP4 · H.264", "MP4 · HEVC", "WebM · VP9", "GIF"])
        self.export_resolution_combo = QComboBox()
        self.export_resolution_combo.addItems(["Project resolution", "1080p", "720p", "Vertical 1080p"])
        export_form = QFormLayout()
        export_form.addRow("Format", self.export_format_combo)
        export_form.addRow("Resolution", self.export_resolution_combo)
        export_form.addRow(QLabel("Exports use the same render plan as the preview."))
        export_tab = QWidget()
        export_tab.setLayout(export_form)

        overview = QWidget()
        overview_layout = QVBoxLayout(overview)
        overview_layout.addWidget(QLabel("Project"))
        overview_layout.addWidget(self.info_label)
        overview_layout.addWidget(QLabel("Camera regions"))
        overview_layout.addWidget(self.zoom_list)
        overview_layout.addWidget(zoom_group)
        overview_layout.addStretch(1)

        capture_tab = QWidget()
        capture_layout = QVBoxLayout(capture_tab)
        capture_layout.addWidget(capture_group)
        capture_layout.addWidget(devices_group)
        capture_layout.addStretch(1)

        inspector_tabs = QTabWidget()
        inspector_tabs.addTab(overview, "Overview")
        inspector_tabs.addTab(capture_tab, "Capture")
        inspector_tabs.addTab(cursor_tab, "Cursor")
        inspector_tabs.addTab(camera_tab, "Camera")
        inspector_tabs.addTab(audio_tab, "Audio")
        inspector_tabs.addTab(captions_tab, "Captions")
        inspector_tabs.addTab(canvas_tab, "Canvas")
        inspector_tabs.addTab(export_tab, "Export")
        self.inspector_tabs = inspector_tabs

        self.settings_dialog = QDialog(self)
        self.settings_dialog.setWindowTitle("Screen Studio settings")
        self.settings_dialog.setMinimumSize(620, 560)
        settings_layout = QVBoxLayout(self.settings_dialog)
        settings_layout.addWidget(inspector_tabs)
        close_settings = QPushButton("Close")
        close_settings.clicked.connect(self.settings_dialog.close)
        settings_layout.addWidget(close_settings)

        right = QWidget()
        right.setMinimumWidth(360)
        right.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(8, 8, 8, 8)
        right_layout.setSpacing(8)
        files_title = QLabel("PROJECT FILES")
        files_title.setObjectName("mutedLabel")
        right_layout.addWidget(files_title)
        project_label = QLabel("Recorded media and imported assets")
        project_label.setWordWrap(True)
        right_layout.addWidget(project_label)
        self.project_files = QTreeWidget()
        self.project_files.setObjectName("projectFilesPane")
        self.project_files.setMinimumHeight(240)
        self.project_files.setHeaderHidden(True)
        self.project_files.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.project_files.customContextMenuRequested.connect(self._project_files_context_menu)
        self.project_files.itemClicked.connect(self._project_file_clicked)
        self.project_files.itemDoubleClicked.connect(lambda item, _column: self._place_project_file(item, self.time_slider.value()))
        right_layout.addWidget(self.project_files, 1)
        add_file_button = QPushButton("＋ Add external file")
        add_file_button.clicked.connect(self._add_external_file)
        add_timeline_button = QPushButton("Add selected to timeline")
        add_timeline_button.clicked.connect(self._add_selected_file_to_timeline)
        sync_button = QPushButton("Auto-sync capture files")
        sync_button.clicked.connect(self._auto_sync_capture)
        right_layout.addWidget(add_file_button)
        right_layout.addWidget(add_timeline_button)
        right_layout.addWidget(sync_button)
        open_settings_button = QPushButton("Open settings")
        open_settings_button.clicked.connect(self._open_settings_tab)
        right_layout.addWidget(open_settings_button)
        right_layout.addWidget(self.info_label)

        project_files_scroll = QScrollArea()
        project_files_scroll.setMinimumWidth(380)
        project_files_scroll.setWidgetResizable(True)
        project_files_scroll.setFrameShape(QFrame.Shape.NoFrame)
        project_files_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        project_files_scroll.setWidget(right)

        top = QSplitter(Qt.Orientation.Horizontal)
        top.addWidget(self.preview)
        top.addWidget(project_files_scroll)
        top.setChildrenCollapsible(False)
        top.setStretchFactor(0, 1)
        top.setStretchFactor(1, 0)
        top.setSizes([760, 420])

        controls = QGridLayout()
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setHorizontalSpacing(6)
        controls.setVerticalSpacing(6)
        self.new_button = QPushButton("New")
        self.home_button = QPushButton("Home")
        self.open_button = QPushButton("Open")
        self.save_button = QPushButton("Save")
        self.capture_button = QPushButton("Start capture")
        self.stop_button = QPushButton("Stop")
        self.auto_zoom_button = QPushButton("Auto-zoom")
        self.export_button = QPushButton("Export plan")
        self.media_export_button = QPushButton("Export media")
        self.settings_button = QPushButton("⚙ Settings")
        self.play_button = QPushButton("Play")
        self.new_button.clicked.connect(self._new_project)
        self.home_button.clicked.connect(self._show_browser)
        self.open_button.clicked.connect(self._open_project)
        self.save_button.clicked.connect(self._save_project)
        self.capture_button.clicked.connect(self._start_capture)
        self.stop_button.clicked.connect(self._stop_capture)
        self.auto_zoom_button.clicked.connect(self._auto_zoom)
        self.export_button.clicked.connect(self._export_plan)
        self.media_export_button.clicked.connect(self._export_media)
        self.settings_button.clicked.connect(self._open_recording_settings)
        self.play_button.clicked.connect(self._toggle_play)
        buttons = (self.home_button, self.new_button, self.open_button, self.save_button, self.capture_button,
                   self.stop_button, self.auto_zoom_button, self.export_button, self.media_export_button, self.play_button)
        for index, button in enumerate(buttons):
            button.setMinimumHeight(30)
            controls.addWidget(button, index // 5, index % 5)
        for column in range(5):
            controls.setColumnStretch(column, 1)
        controls.addWidget(self.settings_button, 2, 0, 1, 5)

        timeline_box = QWidget()
        timeline_layout = QVBoxLayout(timeline_box)
        timeline_layout.setContentsMargins(0, 0, 0, 0)
        timeline_layout.addWidget(self.timeline_view)
        self.time_slider.setMinimumHeight(24)
        timeline_layout.addWidget(self.time_slider)
        timeline_box.setMinimumHeight(255)

        editor_content = QWidget()
        editor_content_layout = QVBoxLayout(editor_content)
        editor_content_layout.setContentsMargins(8, 8, 8, 8)
        editor_content_layout.setSpacing(8)
        editor_content_layout.addWidget(top, 1)
        editor_content_layout.addLayout(controls)
        editor_content_layout.addWidget(timeline_box)

        editor_navigation = QWidget()
        editor_navigation.setFixedWidth(96)
        navigation_layout = QVBoxLayout(editor_navigation)
        navigation_layout.setContentsMargins(6, 8, 6, 8)
        navigation_layout.setSpacing(6)
        navigation_layout.addWidget(QLabel("STUDIO"))
        navigation_items = (("Home", -1), ("Capture", 1), ("Zoom", 0), ("Cursor", 2), ("Camera", 3), ("Audio", 4), ("Captions", 5), ("Canvas", 6), ("Export", 7))
        for label, tab_index in navigation_items:
            button = QPushButton(label)
            button.setMinimumHeight(32)
            if tab_index >= 0:
                button.clicked.connect(lambda _checked=False, index=tab_index: self._open_settings_tab(index))
            else:
                button.clicked.connect(self._show_browser)
            navigation_layout.addWidget(button)
        navigation_layout.addStretch(1)

        root = QWidget()
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.addWidget(editor_navigation)
        root_layout.addWidget(editor_content, 1)
        self.editor_page = root
        self.browser = ProjectBrowserWidget()
        self.browser.new_project_requested.connect(self._new_from_browser)
        self.browser.open_project_requested.connect(self._open_from_browser)
        self.page_stack = QStackedWidget()
        self.page_stack.addWidget(self.browser)
        self.page_stack.addWidget(self.editor_page)
        self.setCentralWidget(self.page_stack)

        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self._tick)
        self.device_status_label.setText("Ready. Refresh native devices when you need camera or audio inventory.")

    def _show_browser(self) -> None:
        if hasattr(self, "page_stack"):
            self.browser.reload()
            self.page_stack.setCurrentWidget(self.browser)
            self.setWindowTitle("Screen Studio · Projects")

    def _show_editor(self) -> None:
        self.page_stack.setCurrentWidget(self.editor_page)
        self.setWindowTitle(self.project.name or "Screen Studio")

    def _open_settings_tab(self, index: int = 0) -> None:
        self.inspector_tabs.setCurrentIndex(max(0, min(int(index), self.inspector_tabs.count() - 1)))
        self.settings_dialog.show()
        self.settings_dialog.raise_()
        self.settings_dialog.activateWindow()

    def _new_from_browser(self) -> None:
        project, path = create_project()
        self.project = project
        self.project_path = path
        self.project.clips = [Clip("screen-1", 0, self.project.duration_us, 0, self.project.duration_us)]
        self.timeline = TimelineModel(self.project)
        self._toggle_webcam_overlay(True)
        self.project.save_atomic(path)
        self._refresh_ui()
        self._show_editor()
        self.statusBar().showMessage("Created a new recording project")

    def _open_from_browser(self, filename: str) -> None:
        try:
            self.project = Project.load(filename)
            self.project_path = Path(filename)
            self.timeline = TimelineModel(self.project)
            self._refresh_ui()
            self._show_editor()
            self.statusBar().showMessage(f"Opened {filename}")
        except Exception as exc:  # noqa: BLE001 - surface file errors in UI
            QMessageBox.critical(self, "Open failed", str(exc))

    def _toggle_webcam_overlay(self, enabled: bool) -> None:
        overlay = next((item for item in self.project.overlays if item.get("kind") == "webcam"), None)
        if overlay is None and enabled:
            overlay = {
                "id": "webcam-1",
                "kind": "webcam",
                "x": 0.72,
                "y": 0.66,
                "width": float(self.webcam_scale.value()),
                "height": float(self.webcam_scale.value()) * 0.75,
                "start_us": 0,
                "end_us": self.project.duration_us,
                "visible": True,
                "frame": str(self.webcam_frame_combo.currentData() or "rounded"),
                "fit": str(self.webcam_fit_combo.currentData() or "fit"),
                "mirror": self.webcam_mirror.isChecked(),
                "rotation": int(self.webcam_rotation_combo.currentData() or 0),
                "flip_vertical": self.webcam_flip_vertical.isChecked(),
            }
            self.project.overlays.append(overlay)
        elif overlay is not None:
            overlay["visible"] = bool(enabled)
            self._update_webcam_overlay(self.webcam_scale.value())
        self.preview.update()

    def _update_webcam_overlay(self, value: float) -> None:
        overlay = next((item for item in self.project.overlays if item.get("kind") == "webcam"), None)
        if overlay is not None:
            overlay["width"] = float(value)
            overlay["height"] = float(value) * 0.75
            overlay["frame"] = str(self.webcam_frame_combo.currentData() or overlay.get("frame", "rounded"))
            overlay["fit"] = str(self.webcam_fit_combo.currentData() or overlay.get("fit", "fit"))
            overlay["mirror"] = self.webcam_mirror.isChecked()
            overlay["rotation"] = int(self.webcam_rotation_combo.currentData() or overlay.get("rotation", 0))
            overlay["flip_vertical"] = self.webcam_flip_vertical.isChecked()
            self.preview.update()

    def _update_cursor_style(self, _value: object = None) -> None:
        cursor = self.project.style.setdefault("cursor", {})
        cursor["effect"] = self.cursor_effect_combo.currentText().casefold()
        cursor["size"] = self.cursor_size_slider.value() / 100.0
        self.preview.update()

    def _build_menu(self) -> None:
        file_menu = self.menuBar().addMenu("File")
        for title, callback, shortcut in (("New", self._new_project, "Ctrl+N"), ("Open", self._open_project, "Ctrl+O"), ("Save", self._save_project, "Ctrl+S"), ("Quit", self.close, "Ctrl+Q")):
            action = QAction(title, self)
            action.triggered.connect(callback)
            action.setShortcut(shortcut)
            file_menu.addAction(action)
        file_menu.addSeparator()
        project_settings = QAction("Project settings…", self)
        project_settings.triggered.connect(lambda: self._open_settings_tab(0))
        file_menu.addAction(project_settings)
        capture_menu = self.menuBar().addMenu("Capture")
        action = QAction("Start capture", self)
        action.triggered.connect(self._start_capture)
        capture_menu.addAction(action)
        action = QAction("Stop capture", self)
        action.triggered.connect(self._stop_capture)
        capture_menu.addAction(action)
        capture_menu.addSeparator()
        settings_action = QAction("Recording settings…", self)
        settings_action.triggered.connect(self._open_recording_settings)
        capture_menu.addAction(settings_action)
        pause_action = QAction("Pause / resume recording", self)
        pause_action.triggered.connect(self._toggle_capture_pause)
        capture_menu.addAction(pause_action)
        settings_menu = self.menuBar().addMenu("Settings")
        for title, index in (("Capture", 1), ("Cursor effects", 2), ("Camera overlay", 3), ("Audio", 4), ("Captions", 5), ("Canvas", 6), ("Export", 7)):
            settings_tab = QAction(title, self)
            settings_tab.triggered.connect(lambda _checked=False, tab=index: self._open_settings_tab(tab))
            settings_menu.addAction(settings_tab)

    def _refresh_ui(self) -> None:
        self.preview.set_project(self.project)
        self.timeline_view.set_project(self.project)
        self.time_slider.setRange(0, max(1, self.project.duration_us))
        self.info_label.setText(
            f"{self.project.name}\n"
            f"Duration: {self.project.duration_us / 1_000_000:.2f}s\n"
            f"Clips: {len(self.project.clips)}\nCursor samples: {len(self.project.cursor)}\n"
            f"Zoom blocks: {len(self.project.cameras)}  |  Keyframes: {len(self.project.zoom_keyframes)}\n"
            f"Overlays: {len(self.project.overlays)}  |  Audio tracks: {len(self.project.audio_tracks)}\n"
            f"Backend: {'recording' if self.capture_engine else 'idle'}"
        )
        self.zoom_list.clear()
        for index, region in enumerate(self.project.cameras, 1):
            item = QListWidgetItem(f"{index}. {region.start_us / 1e6:.2f}s–{region.end_us / 1e6:.2f}s  ×{region.scale:.1f}  ({region.mode})")
            self.zoom_list.addItem(item)
        for index, keyframe in enumerate(self.project.zoom_keyframes, 1):
            self.zoom_list.addItem(
                QListWidgetItem(
                    f"K{index}. {int(keyframe.get('time_us', 0)) / 1e6:.2f}s  x{float(keyframe.get('scale', 1.0)):.1f}  (manual)"
                )
            )
        self.project_files.clear()
        self._populate_project_files()
        overlay = next((item for item in self.project.overlays if item.get("kind") == "webcam"), None)
        if overlay is not None:
            self.webcam_enabled.blockSignals(True)
            self.webcam_enabled.setChecked(bool(overlay.get("visible", True)))
            self.webcam_enabled.blockSignals(False)
            frame_index = self.webcam_frame_combo.findData(str(overlay.get("frame", "rounded")))
            if frame_index >= 0:
                self.webcam_frame_combo.blockSignals(True)
                self.webcam_frame_combo.setCurrentIndex(frame_index)
                self.webcam_frame_combo.blockSignals(False)
            fit_index = self.webcam_fit_combo.findData(str(overlay.get("fit", "fit")))
            if fit_index >= 0:
                self.webcam_fit_combo.blockSignals(True)
                self.webcam_fit_combo.setCurrentIndex(fit_index)
                self.webcam_fit_combo.blockSignals(False)
            self.webcam_mirror.blockSignals(True)
            self.webcam_mirror.setChecked(bool(overlay.get("mirror", False)))
            self.webcam_mirror.blockSignals(False)
            rotation_index = self.webcam_rotation_combo.findData(int(overlay.get("rotation", 0) or 0))
            if rotation_index >= 0:
                self.webcam_rotation_combo.blockSignals(True)
                self.webcam_rotation_combo.setCurrentIndex(rotation_index)
                self.webcam_rotation_combo.blockSignals(False)
            self.webcam_flip_vertical.blockSignals(True)
            self.webcam_flip_vertical.setChecked(bool(overlay.get("flip_vertical", False)))
            self.webcam_flip_vertical.blockSignals(False)
            self.webcam_scale.blockSignals(True)
            self.webcam_scale.setValue(float(overlay.get("width", self.webcam_scale.value())))
            self.webcam_scale.blockSignals(False)
        cursor_style = self.project.style.get("cursor", {})
        effect_index = self.cursor_effect_combo.findText(str(cursor_style.get("effect", "none")).title())
        if effect_index >= 0:
            self.cursor_effect_combo.blockSignals(True)
            self.cursor_effect_combo.setCurrentIndex(effect_index)
            self.cursor_effect_combo.blockSignals(False)
        self.cursor_size_slider.blockSignals(True)
        self.cursor_size_slider.setValue(round(float(cursor_style.get("size", 1.0)) * 100))
        self.cursor_size_slider.blockSignals(False)
        if hasattr(self, "cursor_mode_combo"):
            index = self.cursor_mode_combo.findData(self.project.cursor_mode)
            if index >= 0:
                self.cursor_mode_combo.blockSignals(True)
                self.cursor_mode_combo.setCurrentIndex(index)
                self.cursor_mode_combo.blockSignals(False)
        self.stop_button.setEnabled(self.capture_engine is not None)
        self.capture_button.setEnabled(self.capture_engine is None)

    def _cursor_mode_changed(self) -> None:
        self.project.cursor_mode = str(self.cursor_mode_combo.currentData() or "free")
        self.preview.update()
        self.statusBar().showMessage("Cursor follows the source camera" if self.project.cursor_mode == "still" else "Cursor follows its recorded position")

    def _select_element(self, element_id: str) -> None:
        element = next((item for item in self.project.elements if str(item.get("id")) == element_id), None)
        if element:
            self.statusBar().showMessage(f"Selected {element.get('label', element.get('kind', 'element'))}")

    def _timeline_context_action(self, action: str, element_id: str) -> None:
        if action == "add":
            self._add_external_file(add_to_timeline=False)
            return
        element = next((item for item in self.project.elements if str(item.get("id")) == element_id), None)
        if element is None:
            return
        if action == "remove":
            self.project.elements = [item for item in self.project.elements if str(item.get("id")) != element_id]
        elif action in {"left", "right"}:
            delta = -100_000 if action == "left" else 100_000
            start = max(0, int(element.get("start_us", 0)) + delta)
            end = max(start + 1, int(element.get("end_us", start + 1)) + delta)
            element["start_us"], element["end_us"] = start, end
        elif action == "front":
            top = max((int(item.get("z_index", 0)) for item in self.project.elements if item.get("track") == element.get("track")), default=0)
            element["z_index"] = top + 1
        elif action == "back":
            bottom = min((int(item.get("z_index", 0)) for item in self.project.elements if item.get("track") == element.get("track")), default=0)
            element["z_index"] = bottom - 1
        elif action == "edit":
            dialog = QDialog(self)
            dialog.setWindowTitle("Element settings")
            form = QFormLayout(dialog)
            label = QLineEdit(str(element.get("label", "Media")))
            # QSpinBox is signed 32-bit on Windows; edit seconds here and
            # convert back to the model's microsecond representation.
            start = QDoubleSpinBox(); start.setRange(0.0, 86_400.0); start.setDecimals(3); start.setSingleStep(0.1)
            start.setValue(max(0.0, int(element.get("start_us", 0)) / 1_000_000.0))
            end = QDoubleSpinBox(); end.setRange(0.001, 86_400.0); end.setDecimals(3); end.setSingleStep(0.1)
            end.setValue(max(0.001, int(element.get("end_us", 1)) / 1_000_000.0))
            z_index = QSpinBox(); z_index.setRange(-9999, 9999); z_index.setValue(int(element.get("z_index", 0)))
            form.addRow("Label", label); form.addRow("Start (s)", start); form.addRow("End (s)", end); form.addRow("Z order", z_index)
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
            buttons.accepted.connect(dialog.accept); buttons.rejected.connect(dialog.reject); form.addRow(buttons)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                element["label"] = label.text().strip() or "Media"
                start_us = max(0, round(start.value() * 1_000_000))
                end_us = max(start_us + 1, round(end.value() * 1_000_000))
                element["start_us"] = start_us
                element["end_us"] = end_us
                element["z_index"] = z_index.value()
        self.project.duration_us = max(self.project.duration_us, max((int(item.get("end_us", 0)) for item in self.project.elements), default=1))
        self._refresh_ui()

    def _timeline_element_moved(self, element_id: str, start_us: int) -> None:
        element = next((item for item in self.project.elements if str(item.get("id")) == element_id), None)
        if element is not None:
            self.statusBar().showMessage(f"Moved {element.get('label', 'element')} to {start_us / 1_000_000:.2f}s")
            self._refresh_ui()

    @staticmethod
    def _media_category(media: dict) -> str:
        kind = str(media.get("kind", "media")).casefold()
        if kind == "auto-sync":
            return "Auto-sync"
        if kind in {"cursor", "cursor-events", "telemetry"}:
            return "Cursor movement"
        if kind in {"autozoom", "zoom"}:
            return "Auto-zoom"
        if kind in {"camera", "webcam"}:
            return "Camera"
        if kind in {"audio", "system", "microphone"}:
            return "Audio"
        if kind in {"screen", "video"}:
            return "Screen record"
        return "Imported files"

    @staticmethod
    def _is_project_file_visible(media: dict) -> bool:
        """Keep editor metadata out of the addable project-file library."""
        kind = str(media.get("kind", "media")).casefold()
        return kind not in {"cursor", "cursor-events", "telemetry", "capture-manifest"}

    @classmethod
    def _is_timeline_addable(cls, media: dict) -> bool:
        if not cls._is_project_file_visible(media):
            return False
        kind = str(media.get("kind", "media")).casefold()
        return kind != "auto-sync"

    @staticmethod
    def _media_capture_label(media: dict) -> str:
        label = str(media.get("capture_label", "")).strip()
        if label:
            return label
        index = media.get("capture_index")
        if index is not None:
            return f"Capture {index}"
        raw_path = str(media.get("path", ""))
        if raw_path and not raw_path.startswith(("native://", "synthetic://")):
            for parent in Path(raw_path).parents:
                if parent.name.casefold().startswith("capture "):
                    return parent.name
        return "Imported files"

    def _populate_project_files(self) -> None:
        capture_groups: dict[str, QTreeWidgetItem] = {}
        categories: dict[tuple[str, str], QTreeWidgetItem] = {}
        for media in self.project.media:
            if not self._is_project_file_visible(media):
                continue
            group_name = self._media_capture_label(media)
            group = capture_groups.get(group_name)
            if group is None:
                group = QTreeWidgetItem([group_name])
                group.setData(0, Qt.ItemDataRole.UserRole, None)
                group.setFont(0, QFont("Segoe UI", 10, QFont.Weight.DemiBold))
                self.project_files.addTopLevelItem(group)
                capture_groups[group_name] = group
            category_name = self._media_category(media)
            category_key = (group_name, category_name)
            category = categories.get(category_key)
            if category is None:
                category = QTreeWidgetItem([category_name])
                category.setData(0, Qt.ItemDataRole.UserRole, None)
                group.addChild(category)
                categories[category_key] = category
            media_path = str(media.get("path", ""))
            available = media_path.startswith(("native://", "synthetic://")) or Path(media_path).is_file()
            state = "✓" if available else "requested / missing"
            name = Path(media_path).name if media_path else str(media.get("kind", "media"))
            item = QTreeWidgetItem([f"{name}  [{state}]"])
            item.setData(0, Qt.ItemDataRole.UserRole, media.get("id"))
            item.setToolTip(0, media_path)
            category.addChild(item)
        self.project_files.expandAll()

    def _project_file_clicked(self, item: QTreeWidgetItem, _column: int) -> None:
        media = self._media_from_tree_item(item)
        if media is not None:
            self._open_asset_preview(media)

    def _open_asset_preview(self, media: dict) -> None:
        raw_path = str(media.get("path", ""))
        path = Path(raw_path)
        if raw_path.startswith(("native://", "synthetic://")):
            text = json.dumps(media, indent=2, sort_keys=True)
            window = AssetPreviewWindow(path, text=text, parent=self)
        else:
            window = AssetPreviewWindow(path, parent=self)
        self._asset_windows.append(window)
        window.destroyed.connect(lambda _object=None, value=window: self._asset_windows.remove(value) if value in self._asset_windows else None)
        window.show()

    def _media_from_tree_item(self, item: QTreeWidgetItem | None) -> dict | None:
        if item is None:
            return None
        asset_id = item.data(0, Qt.ItemDataRole.UserRole)
        if not asset_id:
            return None
        return next((media for media in self.project.media if str(media.get("id")) == str(asset_id)), None)

    def _project_files_context_menu(self, position) -> None:
        item = self.project_files.itemAt(position)
        media = self._media_from_tree_item(item)
        if media is None:
            return
        menu = QMenu(self)
        add_playhead = menu.addAction("Add at playhead")
        add_start = menu.addAction("Add at timeline start")
        add_end = menu.addAction("Add at timeline end")
        menu.addSeparator()
        if str(media.get("kind", "")).casefold() == "auto-sync":
            sync_action = menu.addAction("Auto-sync this capture")
        else:
            sync_action = None
        chosen = menu.exec(self.project_files.viewport().mapToGlobal(position))
        if chosen is add_playhead:
            self._place_project_file(item, self.time_slider.value())
        elif chosen is add_start:
            self._place_project_file(item, 0)
        elif chosen is add_end:
            self._place_project_file(item, self.project.duration_us)
        elif sync_action is not None and chosen is sync_action:
            self._auto_sync_manifest(Path(str(media.get("path", ""))))

    def _add_external_file(self, add_to_timeline: bool = False) -> None:
        filename, _ = QFileDialog.getOpenFileName(self, "Add media to project", "", "Media files (*.mp4 *.mov *.mkv *.webm *.wav *.mp3 *.m4a *.png *.jpg);;All files (*.*)")
        if filename:
            self._add_media_path(Path(filename), add_to_timeline, self.time_slider.value())

    def _add_media_path(self, path: Path, add_to_timeline: bool = False, start_us: int | None = None) -> None:
        resolved = str(path.resolve())
        asset_id = resolved
        kind = kind_for_path(path)
        if not any(str(item.get("path")) == resolved for item in self.project.media):
            self.project.media.append({"id": asset_id, "kind": kind, "path": resolved, "capture_label": "Imported files"})
        if add_to_timeline:
            self._place_media_on_timeline(asset_id, self.time_slider.value() if start_us is None else start_us)
        self._refresh_ui()
        self.statusBar().showMessage(f"Added {path.name} to project files; timeline placement is explicit")

    def _add_selected_file_to_timeline(self) -> None:
        item = self.project_files.currentItem()
        self._place_project_file(item, self.time_slider.value())

    def _media_duration_us(self, media: dict) -> int:
        start = int(media.get("start_us", 0) or 0)
        end = int(media.get("end_us", 0) or 0)
        if end > start:
            return end - start
        return max(1_000_000, min(max(1, self.project.duration_us), 5_000_000))

    def _place_media_on_timeline(self, asset_id: str, start_us: int, track: str | None = None) -> bool:
        media = next((entry for entry in self.project.media if str(entry.get("id")) == str(asset_id)), None)
        if media is None:
            return False
        kind = str(media.get("kind", "video")).casefold()
        if kind == "auto-sync":
            return False
        path = str(media.get("path", ""))
        if path and not path.startswith(("native://", "synthetic://")) and not Path(path).is_file():
            self.statusBar().showMessage(f"Cannot add missing file: {path}")
            return False
        element_kind = "autozoom" if kind in {"autozoom", "zoom"} else kind
        duration = self._media_duration_us(media)
        start = max(0, int(start_us))
        self.project.elements.append(
            make_element(
                str(asset_id),
                element_kind,
                start,
                start + duration,
                track=track or track_for_kind(element_kind),
                label=Path(path).name if path else str(media.get("kind", "media")).title(),
                source_in_us=int(media.get("start_us", 0) or 0),
                source_out_us=int(media.get("end_us", duration) or duration),
            )
        )
        self.project.duration_us = max(self.project.duration_us, start + duration)
        return True

    def _place_project_file(self, item: QTreeWidgetItem | None, start_us: int, track: str | None = None) -> None:
        media = self._media_from_tree_item(item)
        if media is None:
            return
        if str(media.get("kind", "")).casefold() == "auto-sync":
            self._auto_sync_manifest(Path(str(media.get("path", ""))))
            return
        if self._place_media_on_timeline(str(media.get("id")), start_us, track):
            self._refresh_ui()
            self.statusBar().showMessage(f"Added {Path(str(media.get('path', 'media'))).name} at {start_us / 1_000_000:.2f}s")

    def _timeline_add_at(self, track: str, start_us: int) -> None:
        menu = QMenu(self)
        capture_menus: dict[str, QMenu] = {}
        grouped: dict[tuple[str, str], QMenu] = {}
        for media in self.project.media:
            kind = str(media.get("kind", "")).casefold()
            if not self._is_timeline_addable(media):
                continue
            capture_name = self._media_capture_label(media)
            category = self._media_category(media)
            capture_menu = capture_menus.get(capture_name)
            if capture_menu is None:
                capture_menu = menu.addMenu(capture_name)
                capture_menus[capture_name] = capture_menu
            key = (capture_name, category)
            submenu = grouped.get(key)
            if submenu is None:
                submenu = capture_menu.addMenu(category)
                grouped[key] = submenu
            action = submenu.addAction(Path(str(media.get("path", media.get("id", "media")))).name)
            action.setData(str(media.get("id")))
        sync_files = [media for media in self.project.media if str(media.get("kind", "")).casefold() == "auto-sync"]
        if sync_files:
            menu.addSeparator()
            sync_groups: dict[str, QMenu] = {}
            for media in sync_files:
                capture_name = self._media_capture_label(media)
                sync_menu = sync_groups.get(capture_name)
                if sync_menu is None:
                    sync_menu = menu.addMenu(f"{capture_name} · Auto-sync")
                    sync_groups[capture_name] = sync_menu
                action = sync_menu.addAction(Path(str(media.get("path", "capture.timeline.json"))).name)
                action.setData(str(media.get("id")))
        chosen = menu.exec(QCursor.pos())
        if chosen is None:
            return
        asset_id = chosen.data()
        media = next((entry for entry in self.project.media if str(entry.get("id")) == str(asset_id)), None)
        if media and str(media.get("kind", "")).casefold() == "auto-sync":
            self._auto_sync_manifest(Path(str(media.get("path", ""))))
        elif asset_id and self._place_media_on_timeline(str(asset_id), start_us, track):
            self._refresh_ui()

    def _auto_sync_manifest(self, path: Path) -> None:
        if not path.is_file():
            QMessageBox.warning(self, "Auto-sync unavailable", f"The capture manifest does not exist:\n{path}")
            return
        try:
            count = auto_sync_project(self.project, path)
            if self.project_path is not None:
                self.project.save_atomic(self.project_path)
            self._refresh_ui()
            self.statusBar().showMessage(f"Auto-sync added {count} available capture stream(s)")
        except (OSError, ValueError, TypeError) as exc:
            QMessageBox.critical(self, "Auto-sync failed", str(exc))

    def _auto_sync_capture(self) -> None:
        path = self.capture_manifest_path
        if path is None or not path.exists():
            filename, _ = QFileDialog.getOpenFileName(self, "Choose capture sync manifest", "", "Capture manifest (*.json)")
            if not filename:
                return
            path = Path(filename)
        self._auto_sync_manifest(path)

    def _open_recording_settings(self) -> None:
        dialog = RecordingSettingsDialog(self, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            dialog.apply(self)
            self.statusBar().showMessage("Recording settings updated")

    def _toggle_capture_pause(self) -> None:
        if self.capture_engine is None:
            return
        if self._capture_paused:
            resumed = self.capture_engine.resume()
            if resumed:
                self._capture_paused = False
                self.hud.set_paused(False)
                self.statusBar().showMessage("Recording resumed")
        elif self.capture_engine.pause():
            self._capture_paused = True
            self.hud.set_paused(True)
            self.statusBar().showMessage("Recording paused")

    def _refresh_capture_targets(self) -> None:
        if not hasattr(self, "capture_target"):
            return
        previous = self.capture_target.currentData()
        self.capture_target.blockSignals(True)
        self.capture_target.clear()
        cached_sources = self._discovered_sources
        if cached_sources:
            self._populate_capture_targets(cached_sources, previous)
        else:
            if self.source_combo.currentData() == "window":
                self.capture_target.addItem("Click Refresh targets to list windows", "")
            else:
                self.capture_target.addItem("Primary display (automatic)", 0)
        self.capture_target.blockSignals(False)

    def _populate_capture_targets(self, sources: dict[str, list[dict]], previous: object = None) -> None:
        if self.source_combo.currentData() == "window":
            windows = sources.get("windows", [])
            for window in windows:
                title = str(window.get("title", "")).strip()
                if title:
                    self.capture_target.addItem(title, title)
            if self.capture_target.count() == 0:
                self.capture_target.addItem("No visible windows found", "")
        else:
            displays = sources.get("displays", [])
            for index, monitor in enumerate(displays):
                monitor_index = int(monitor.get("index", index))
                name = str(monitor.get("name", f"Display {index + 1}"))
                width = int(monitor.get("width", 0))
                height = int(monitor.get("height", 0))
                self.capture_target.addItem(f"{name} ({width}x{height})", monitor_index)
            if self.capture_target.count() == 0:
                self.capture_target.addItem("Primary display", 0)
        if previous is not None:
            index = self.capture_target.findData(previous)
            if index >= 0:
                self.capture_target.setCurrentIndex(index)

    def _refresh_capture_devices(self) -> None:
        thread = self._discovery_thread
        if thread is not None:
            if thread.isRunning():
                self.device_status_label.setText("Native device discovery is already running…")
                return
            self._discovery_thread = None
            self._discovery_worker = None

        self.device_status_label.setText("Discovering displays, windows, cameras, and audio endpoints…")
        self._discovery_thread = QThread(self)
        self._discovery_worker = DeviceDiscoveryWorker()
        self._discovery_worker.moveToThread(self._discovery_thread)
        self._discovery_thread.started.connect(self._discovery_worker.run)
        self._discovery_worker.finished.connect(self._on_devices_discovered)
        self._discovery_worker.failed.connect(self._on_device_discovery_failed)
        self._discovery_worker.finished.connect(self._discovery_thread.quit)
        self._discovery_worker.failed.connect(self._discovery_thread.quit)
        self._discovery_thread.finished.connect(self._discovery_worker.deleteLater)
        self._discovery_thread.finished.connect(self._on_discovery_thread_finished)
        self._discovery_thread.start()

    @Slot(object)
    def _on_devices_discovered(self, sources: object) -> None:
        if not isinstance(sources, dict):
            return
        self._discovered_sources = {
            "displays": list(sources.get("displays", [])),
            "windows": list(sources.get("windows", [])),
            "cameras": list(sources.get("cameras", [])),
            "audio": list(sources.get("audio", [])),
        }
        self._apply_capture_devices(self._discovered_sources)
        self._refresh_capture_targets()

    def _apply_capture_devices(self, sources: dict[str, list[dict]]) -> None:
        self.camera_combo.blockSignals(True)
        self.camera_combo.clear()
        self.camera_combo.addItem("Screen only", "")
        for camera in sources.get("cameras", []):
            name = str(camera.get("name", "Unknown camera"))
            self.camera_combo.addItem(name, camera)
        self.camera_combo.blockSignals(False)
        self.microphone_combo.clear()
        self.microphone_combo.addItem("No microphone", "")
        for microphone in sources.get("audio", []):
            label = str(microphone.get("name", "Unknown microphone"))
            if not microphone.get("available", False):
                label += " (unavailable)"
            self.microphone_combo.addItem(label, microphone.get("device_id", ""))
        self._refresh_camera_modes()
        self.device_status_label.setText(
            f"Native inventory: {len(sources.get('cameras', []))} cameras, "
            f"{len(sources.get('audio', []))} audio endpoints."
        )

    @Slot(str)
    def _on_device_discovery_failed(self, error: str) -> None:
        self._discovered_sources = {}
        self.camera_combo.blockSignals(True)
        self.camera_combo.clear()
        self.camera_combo.addItem("Screen only", "")
        self.camera_combo.blockSignals(False)
        self._refresh_camera_modes()
        self.microphone_combo.clear()
        self.microphone_combo.addItem("No microphone", "")
        self.device_status_label.setText(f"Native discovery unavailable: {error}")
        try:
            self._discovered_sources = {
                "displays": [
                    {
                        "index": monitor.index,
                        "name": monitor.name,
                        "width": monitor.width,
                        "height": monitor.height,
                    }
                    for monitor in enumerate_monitors()
                ],
                "windows": [{"title": window.title} for window in enumerate_windows()],
            }
        except (OSError, RuntimeError, ValueError):
            self._discovered_sources = {}
        self._refresh_capture_targets()

    @Slot()
    def _on_discovery_thread_finished(self) -> None:
        thread = self._discovery_thread
        if thread is not None and not thread.isRunning():
            thread.deleteLater()
            self._discovery_thread = None
            self._discovery_worker = None

    def _refresh_camera_modes(self) -> None:
        if not hasattr(self, "camera_mode_combo"):
            return
        camera = self.camera_combo.currentData()
        self.camera_mode_combo.clear()
        if not isinstance(camera, dict):
            self.camera_mode_combo.addItem("Not selected", {"width": 0, "height": 0, "fps": 0, "format": "auto"})
            return
        capabilities = list(camera.get("capabilities", []))
        for capability in capabilities:
            width = int(capability.get("width", 0))
            height = int(capability.get("height", 0))
            fps = float(capability.get("fps", 0))
            label = f"{width}×{height} @ {fps:g} fps ({capability.get('format', 'unknown')})"
            self.camera_mode_combo.addItem(label, {
                "width": width,
                "height": height,
                "fps": round(fps),
                "format": str(capability.get("format", "auto")),
                "fps_num": int(capability.get("fps_num", round(fps)) or round(fps)),
                "fps_den": int(capability.get("fps_den", 1) or 1),
            })
        if not capabilities:
            self.camera_mode_combo.addItem("No advertised modes", {"width": 0, "height": 0, "fps": 0, "format": "auto"})

    def _set_time(self, time_us: int) -> None:
        time_us = min(max(0, int(time_us)), max(0, self.project.duration_us))
        self.time_slider.blockSignals(True)
        self.time_slider.setValue(time_us)
        self.time_slider.blockSignals(False)
        self.preview.set_time(time_us)
        self.timeline_view.set_time(time_us)

    def _tick(self) -> None:
        if self.capture_engine is not None:
            if self._capture_paused:
                return
            elapsed = (time.perf_counter_ns() - self.capture_started_ns) // 1000
            position = cursor_position()
            if position is None:
                cursor = QCursor.pos()
                position = (cursor.x(), cursor.y())
            left, top, width, height = self._cursor_capture_rect or (0, 0, self.capture_request.width, self.capture_request.height)
            # WGC and the native manifest use the selected target's physical
            # rectangle. Mapping against the primary screen was wrong on a
            # second monitor, for a window capture, and with mixed DPI.
            u = (position[0] - left) / max(1, width)
            v = (position[1] - top) / max(1, height)
            u = min(1.0, max(0.0, u))
            v = min(1.0, max(0.0, v))
            self.capture_engine.record_cursor(u, v, time_us=elapsed)
            self._set_time(elapsed)
        elif self.playing:
            next_time = self.time_slider.value() + 33_000
            if next_time >= self.project.duration_us:
                self.playing = False
                next_time = 0
                self._stop_preview_audio()
            self._set_time(next_time)

    def _preview_clicked(self, u: float, v: float) -> None:
        if self.capture_engine is not None:
            elapsed = (time.perf_counter_ns() - self.capture_started_ns) // 1000
            self.capture_engine.record_cursor(u, v, event="click", button=1, time_us=elapsed)
            self.project.cursor.append(CursorSample(elapsed, u, v, "click", 1).normalized())
            self.project.cursor.sort(key=lambda sample: sample.time_us)
            self._set_time(elapsed)
            self._refresh_ui()

    def _new_project(self) -> None:
        if self.capture_engine is not None:
            self._stop_capture()
        self.project, self.project_path = create_project(name="Untitled project")
        self.project.duration_us = 10_000_000
        self.project.clips = [Clip("screen-1", 0, self.project.duration_us, 0, self.project.duration_us)]
        self.project.overlays = []
        self.project.elements = []
        self.timeline = TimelineModel(self.project)
        self._toggle_webcam_overlay(True)
        self.project.save_atomic(self.project_path)
        self._refresh_ui()
        self._show_editor()
        self.statusBar().showMessage("Created a new project")

    def _open_project(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(self, "Open project", "", "Screen Studio project (*.screenstudio);;JSON (*.json)")
        if not filename:
            return
        try:
            self.project = Project.load(filename)
            self.timeline = TimelineModel(self.project)
            self.project_path = Path(filename)
            self._refresh_ui()
            self.statusBar().showMessage(f"Opened {filename}")
        except Exception as exc:  # noqa: BLE001 - surface file errors in UI
            QMessageBox.critical(self, "Open failed", str(exc))

    def _save_project(self) -> None:
        path = self.project_path
        if path is None:
            filename, _ = QFileDialog.getSaveFileName(self, "Save project", "project.screenstudio", "Screen Studio project (*.screenstudio)")
            if not filename:
                return
            path = Path(filename)
            if path.suffix.lower() != ".screenstudio":
                path = path.with_suffix(".screenstudio")
            self.project_path = path
        self.project.save_atomic(path)
        self.statusBar().showMessage(f"Saved {path}")

    def _start_capture(self) -> None:
        base_dir = self.project_path.parent if self.project_path is not None else Path.cwd() / "build" / "projects"
        next_capture_index = 1 + max(
            [int(item.get("capture_index", 0) or 0) for item in self.project.media if item.get("capture_index") is not None] or [0]
        )
        capture_dir = base_dir / "captures" / f"Capture {next_capture_index}"
        screen_dir = capture_dir / "screen record"
        audio_dir = capture_dir / "audio"
        camera_dir = capture_dir / "camera"
        cursor_dir = capture_dir / "cursor movement"
        sync_dir = capture_dir / "auto-sync"
        for folder in (screen_dir, audio_dir, camera_dir, cursor_dir, sync_dir):
            folder.mkdir(parents=True, exist_ok=True)
        source_kind = str(self.source_combo.currentData() or "monitor")
        target = self.capture_target.currentData()
        monitor_index = int(target) if source_kind == "monitor" and target is not None else -1
        window_title = str(target or "") if source_kind == "window" else ""
        self._cursor_capture_rect = None
        if source_kind == "monitor":
            monitor = next((item for item in enumerate_monitors() if item.index == monitor_index), None)
            if monitor is not None:
                self._cursor_capture_rect = (monitor.left, monitor.top, monitor.width, monitor.height)
        elif source_kind == "window":
            window = next((item for item in enumerate_windows() if item.title == window_title), None)
            if window is not None:
                self._cursor_capture_rect = window_rect(window.handle)
        output_file = screen_dir / "screen.mp4"
        width = int(self.capture_settings.get("width", 1920))
        height = int(self.capture_settings.get("height", 1080))
        fps = int(self.capture_settings.get("fps", 60))
        camera = self.camera_combo.currentData()
        camera_mode = self.camera_mode_combo.currentData() or {"width": 0, "height": 0, "fps": 0, "format": "auto"}
        if isinstance(camera_mode, (tuple, list)):
            camera_mode = {"width": camera_mode[0], "height": camera_mode[1], "fps": camera_mode[2], "format": "auto"}
        self.capture_request = CaptureRequest(
            capture_dir,
            source_kind=source_kind,
            width=width,
            height=height,
            fps=fps,
            monitor_index=monitor_index,
            window_title=window_title,
            video_codec="native_h264",
            output_file=output_file,
            encoder_name=str(self.codec_combo.currentData() or "native_h264_auto"),
            quality_mode=str(self.quality_combo.currentData() or "high"),
            video_format=str(self.capture_settings.get("video_format", "mp4_h264")),
            decoder_mode=str(self.capture_settings.get("decoder_mode", "auto")),
            system_audio=self.system_audio_checkbox.isChecked(),
            microphone=self.microphone_checkbox.isChecked(),
            microphone_id=str(self.microphone_combo.currentData() or ""),
            microphone_sample_rate=int(self.capture_settings.get("microphone_sample_rate", 48000)),
            microphone_channels=int(self.capture_settings.get("microphone_channels", 2)),
            microphone_bits=int(self.capture_settings.get("microphone_bits", 16)),
            microphone_format=str(self.capture_settings.get("microphone_format", "wav_pcm")),
            camera_id=str(camera.get("device_id", "")) if self.webcam_enabled.isChecked() and isinstance(camera, dict) else "",
            camera_width=int(camera_mode.get("width", 0)),
            camera_height=int(camera_mode.get("height", 0)),
            camera_fps=int(camera_mode.get("fps", 0)),
            camera_format=str(self.capture_settings.get("camera_format", camera_mode.get("format", "auto"))),
            camera_decoder_mode=str(self.capture_settings.get("camera_decoder_mode", self.capture_settings.get("decoder_mode", "auto"))),
            camera_rotation=int(self.capture_settings.get("camera_rotation", 0)),
            camera_flip_horizontal=self.webcam_mirror.isChecked(),
            camera_flip_vertical=bool(self.capture_settings.get("camera_flip_vertical", False)),
        )
        self.capture_engine = create_engine(self.capture_request)
        try:
            metadata = self.capture_engine.start(self.capture_request)
        except Exception as exc:  # noqa: BLE001 - surface backend errors in UI
            self.capture_engine = None
            QMessageBox.critical(self, "Capture failed", str(exc))
            return
        self.capture_started_ns = time.perf_counter_ns()
        self.capture_started_utc = datetime.now(timezone.utc)
        self.capture_id = str(uuid4())
        self.capture_index = next_capture_index
        self._capture_paused = False
        capture_meta = {
            "capture_id": self.capture_id,
            "capture_index": self.capture_index,
            "capture_label": f"Capture {self.capture_index}",
            "start_us": 0,
            "end_us": 1,
        }
        media = [{"id": "screen-1", "kind": "screen", "path": str(output_file), **capture_meta}]
        if self.webcam_enabled.isChecked() and isinstance(camera, dict):
            media.append({"id": "camera-1", "kind": "camera", "path": str(camera_dir / "camera.mp4"), "device_id": camera.get("device_id", ""), "requested": True, **capture_meta})
        audio_tracks = []
        if self.system_audio_checkbox.isChecked():
            audio_tracks.append({"id": "system-audio", "kind": "system", "path": str(audio_dir / "system-audio.wav"), **capture_meta})
        if self.microphone_checkbox.isChecked():
            audio_tracks.append({"id": "microphone", "kind": "microphone", "path": str(audio_dir / "microphone.wav"), "device_id": self.microphone_combo.currentData() or "", **capture_meta})
        overlays = []
        if self.webcam_enabled.isChecked():
            overlays.append({
                "id": "webcam-1",
                "kind": "webcam",
                "asset_id": "camera-1",
                "x": 0.72,
                "y": 0.66,
                "width": float(self.webcam_scale.value()),
                "height": float(self.webcam_scale.value()) * 0.75,
                "start_us": 0,
                "end_us": 1,
                "visible": True,
                "frame": str(self.webcam_frame_combo.currentData() or self.capture_settings.get("camera_frame", "rounded")),
                "fit": str(self.webcam_fit_combo.currentData() or self.capture_settings.get("camera_fit", "fit")),
                "mirror": self.webcam_mirror.isChecked(),
                "rotation": int(self.webcam_rotation_combo.currentData() or self.capture_settings.get("camera_rotation", 0)),
                "flip_vertical": self.webcam_flip_vertical.isChecked(),
            })
        self.project = Project(name=self.project.name, duration_us=1, media=media, overlays=overlays, audio_tracks=audio_tracks)
        self.timeline = TimelineModel(self.project)
        self.timer.start()
        self.hud.start_recording()
        self.hud.move(self.geometry().center().x() - self.hud.width() // 2, max(20, self.geometry().top() + 42))
        self._refresh_ui()
        self.statusBar().showMessage(f"Recording with {metadata['backend']} into {capture_dir}")

    @staticmethod
    def _organize_capture_files(capture_dir: Path) -> None:
        """Move native sidecars into the stable Capture N folder layout."""
        destinations = {
            "camera.mp4": capture_dir / "camera" / "camera.mp4",
            "system-audio.wav": capture_dir / "audio" / "system-audio.wav",
            "microphone.wav": capture_dir / "audio" / "microphone.wav",
            "cursor.telemetry.json": capture_dir / "cursor movement" / "cursor.telemetry.json",
            "cursor_events.bin": capture_dir / "cursor movement" / "cursor_events.bin",
            "cursor_events.meta.json": capture_dir / "cursor movement" / "cursor_events.meta.json",
            "capture.manifest.json": capture_dir / "cursor movement" / "capture.manifest.json",
            "capture.warnings.log": capture_dir / "cursor movement" / "capture.warnings.log",
        }
        for filename, destination in destinations.items():
            source = capture_dir / filename
            if not source.is_file() or source == destination:
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.exists():
                destination.unlink()
            shutil.move(str(source), str(destination))

    @staticmethod
    def _annotate_cursor_artifact(
        path: Path,
        *,
        duration_us: int,
        capture_id: str,
        capture_index: int,
        started_at_utc: str,
        stopped_at_utc: str,
    ) -> None:
        """Persist explicit capture-relative cursor boundaries in sidecars."""
        if not path.is_file():
            return
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            payload = {}
        samples = payload.get("samples", []) if isinstance(payload, dict) else []
        sample_times = [int(item.get("time_us", 0)) for item in samples if isinstance(item, dict)]
        payload.update(
            {
                "clock": payload.get("clock", "QPC-relative-us"),
                "capture_id": capture_id,
                "capture_index": capture_index,
                "capture_start_us": 0,
                "capture_end_us": duration_us,
                "cursor_capture_start_us": 0,
                "cursor_capture_end_us": duration_us,
                "cursor_sample_start_us": min(sample_times) if sample_times else None,
                "cursor_sample_end_us": max(sample_times) if sample_times else None,
                "started_at_utc": started_at_utc,
                "stopped_at_utc": stopped_at_utc,
                "start_timestamp_utc": started_at_utc,
                "end_timestamp_utc": stopped_at_utc,
            }
        )
        path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def _stop_capture(self) -> None:
        if self.capture_engine is None or self.capture_request is None:
            return
        duration_us = max(1, (time.perf_counter_ns() - self.capture_started_ns) // 1000)
        self.timer.stop()
        project_name = self.project.name
        configured_media = list(self.project.media)
        configured_overlays = list(self.project.overlays)
        configured_audio = list(self.project.audio_tracks)
        request = self.capture_request
        try:
            self.project = self.capture_engine.stop(self.capture_request, duration_us)
            self._organize_capture_files(request.output_dir)
            self.project.name = project_name
            for media in configured_media:
                existing = next((item for item in self.project.media if str(item.get("id")) == str(media.get("id"))), None)
                if existing is None:
                    self.project.media.append(media)
                else:
                    existing.update(media)
            self.project.overlays = configured_overlays
            self.project.audio_tracks = [
                {**track, "end_us": self.project.duration_us} for track in configured_audio
            ]
            self.project.overlays = [
                {**overlay, "end_us": self.project.duration_us} for overlay in configured_overlays
            ]
            self.project.clips = [Clip("screen-1", 0, self.project.duration_us, 0, self.project.duration_us)]
            self.project.cameras = suggest_zoom_regions(self.project.cursor, self.project.duration_us)
            # Captures populate Project Files only. The editor never silently
            # creates timeline elements; the user chooses placement or
            # explicitly invokes Auto-sync.
            self.project.elements = [item for item in self.project.elements if item.get("kind") != "autozoom"]
            audio_dir = request.output_dir / "audio"
            camera_dir = request.output_dir / "camera"
            cursor_dir = request.output_dir / "cursor movement"
            sync_dir = request.output_dir / "auto-sync"
            stopped_at_utc = datetime.now(timezone.utc)
            started_at_utc = self.capture_started_utc.isoformat() if self.capture_started_utc else stopped_at_utc.isoformat()
            self._annotate_cursor_artifact(
                cursor_dir / "cursor.telemetry.json",
                duration_us=self.project.duration_us,
                capture_id=self.capture_id,
                capture_index=self.capture_index,
                started_at_utc=started_at_utc,
                stopped_at_utc=stopped_at_utc.isoformat(),
            )
            self._annotate_cursor_artifact(
                cursor_dir / "capture.manifest.json",
                duration_us=self.project.duration_us,
                capture_id=self.capture_id,
                capture_index=self.capture_index,
                started_at_utc=started_at_utc,
                stopped_at_utc=stopped_at_utc.isoformat(),
            )
            self._annotate_cursor_artifact(
                cursor_dir / "cursor_events.meta.json",
                duration_us=self.project.duration_us,
                capture_id=self.capture_id,
                capture_index=self.capture_index,
                started_at_utc=started_at_utc,
                stopped_at_utc=stopped_at_utc.isoformat(),
            )
            capture_meta = {
                "capture_id": self.capture_id,
                "capture_index": self.capture_index,
                "capture_label": f"Capture {self.capture_index}",
                "capture_start_us": 0,
                "capture_end_us": self.project.duration_us,
                "started_at_utc": started_at_utc,
                "ended_at_utc": stopped_at_utc.isoformat(),
            }
            cursor_info = {
                "path": str(cursor_dir / "cursor.telemetry.json"),
                "clock": "QPC-relative-us",
                "start_us": 0,
                "end_us": self.project.duration_us,
                "start_timestamp_utc": started_at_utc,
                "end_timestamp_utc": stopped_at_utc.isoformat(),
                "start_qpc_us": 0,
                "end_qpc_us": self.project.duration_us,
            }
            streams = [
                {"id": "screen-1", "kind": "screen", "path": str(request.output_file or request.output_dir / "screen.mp4"), "start_us": 0, "end_us": self.project.duration_us, **capture_meta},
            ]
            if request.system_audio:
                streams.append({"id": "system-audio", "kind": "system", "path": str(audio_dir / "system-audio.wav"), "start_us": 0, "end_us": self.project.duration_us, "requested": True, **capture_meta})
            if request.microphone:
                streams.append({"id": "microphone", "kind": "microphone", "path": str(audio_dir / "microphone.wav"), "start_us": 0, "end_us": self.project.duration_us, "requested": True, **capture_meta})
            if request.camera_id:
                streams.append({"id": "camera-1", "kind": "camera", "path": str(camera_dir / "camera.mp4"), "start_us": 0, "end_us": self.project.duration_us, "requested": True, **capture_meta})
            self.capture_manifest_path = write_capture_manifest(
                sync_dir / "capture.timeline.json",
                project_id=self.project.project_id,
                duration_us=self.project.duration_us,
                streams=streams,
                capture_id=self.capture_id,
                capture_index=self.capture_index,
                started_at_utc=started_at_utc,
                stopped_at_utc=stopped_at_utc.isoformat(),
                cursor=cursor_info,
            )
            self.project.media.append({"id": f"capture-manifest-{self.capture_index}", "kind": "auto-sync", "path": str(self.capture_manifest_path), **capture_meta})
            for media_id, media_kind, media_path in (
                (f"cursor-telemetry-{self.capture_index}", "cursor", cursor_dir / "cursor.telemetry.json"),
                (f"cursor-events-{self.capture_index}", "cursor", cursor_dir / "cursor_events.bin"),
                (f"cursor-events-meta-{self.capture_index}", "cursor", cursor_dir / "cursor_events.meta.json"),
                (f"native-capture-manifest-{self.capture_index}", "cursor", cursor_dir / "capture.manifest.json"),
            ):
                if media_path.is_file():
                    self.project.media.append({"id": media_id, "kind": media_kind, "path": str(media_path), **capture_meta})
            for media in self.project.media:
                if str(media.get("capture_id")) == self.capture_id:
                    media["end_us"] = self.project.duration_us
                    media["start_us"] = 0
            for track in self.project.audio_tracks:
                if not any(str(item.get("id")) == str(track.get("id")) for item in self.project.media):
                    self.project.media.append({
                        "id": track.get("id"),
                        "kind": track.get("kind", "audio"),
                        "path": track.get("path", ""),
                        **capture_meta,
                    })
            if self.project_path is not None:
                self.project.save_atomic(self.project_path)
            self.timeline = TimelineModel(self.project)
            warning_path = cursor_dir / "capture.warnings.log"
            if warning_path.is_file():
                warning = warning_path.read_text(encoding="utf-8", errors="replace").strip()
                self.statusBar().showMessage(
                    f"Capture complete with warning: {self.project.duration_us / 1_000_000:.2f}s"
                )
                QMessageBox.warning(self, "Capture completed with warnings", warning)
            else:
                self.statusBar().showMessage(f"Capture complete: {self.project.duration_us / 1_000_000:.2f}s")
        except Exception as exc:  # noqa: BLE001 - surface backend errors in UI
            # Keep any files that were finalized before a hard native failure
            # discoverable. This is especially useful when the screen writer
            # completed but a required device failed during shutdown.
            self._organize_capture_files(request.output_dir)
            QMessageBox.critical(self, "Capture finalization failed", str(exc))
        finally:
            self.capture_engine = None
            self.capture_request = None
            self._cursor_capture_rect = None
            self._capture_paused = False
            self.hud.hide()
            self._refresh_ui()

    def _auto_zoom(self) -> None:
        self.project.cameras = suggest_zoom_regions(self.project.cursor, self.project.duration_us)
        # Pressing Auto-zoom is an explicit timeline action.  Capture stop
        # still leaves the library untouched, but this command creates one
        # editable timeline element per generated region.
        self.project.elements = [item for item in self.project.elements if item.get("kind") != "autozoom"]
        for index, region in enumerate(self.project.cameras, 1):
            self.project.media = [item for item in self.project.media if item.get("id") != f"zoom-{index}"]
            self.project.media.append({
                "id": f"zoom-{index}",
                "kind": "autozoom",
                "path": f"native://autozoom/{index}",
                "capture_label": "Auto-zoom",
                "start_us": region.start_us,
                "end_us": region.end_us,
                "region_index": index - 1,
                "scale": region.scale,
            })
            self.project.elements.append(
                make_element(
                    f"zoom-{index}",
                    "autozoom",
                    region.start_us,
                    region.end_us,
                    track="zoom",
                    label=f"Auto-zoom {index}",
                    region_index=index - 1,
                    scale=region.scale,
                )
            )
        if self.project_path is not None:
            self.project.save_atomic(self.project_path)
        self._refresh_ui()
        self.statusBar().showMessage(f"Added {len(self.project.cameras)} auto-zoom element(s) to the timeline")

    def _transcribe_locally(self) -> None:
        if not self.project.audio_tracks:
            self.statusBar().showMessage("Record or import an audio track before local transcription")
            return
        try:
            import faster_whisper  # noqa: F401
        except ImportError:
            self.statusBar().showMessage("Install faster-whisper to enable local transcription")
            return
        self.statusBar().showMessage("Local transcription is queued for the selected audio track")

    def _add_zoom_keyframe(self) -> None:
        from .motion import interpolate_cursor

        point = interpolate_cursor(self.project.cursor, self.time_slider.value()) or (0.5, 0.5)
        self.project.zoom_keyframes.append(
            {
                "time_us": int(self.time_slider.value()),
                "u": float(point[0]),
                "v": float(point[1]),
                "scale": float(self.zoom_scale.value()),
                "easing": "smooth",
            }
        )
        self.project.zoom_keyframes.sort(key=lambda item: int(item.get("time_us", 0)))
        self.preview.update()
        self.timeline_view.update()
        self._refresh_ui()
        self.statusBar().showMessage(f"Added zoom keyframe at {self.time_slider.value() / 1_000_000:.2f}s")

    def _split_at_playhead(self) -> None:
        try:
            index = next(i for i, clip in enumerate(self.project.clips) if clip.timeline_in_us < self.time_slider.value() < clip.timeline_out_us)
            self.timeline.split(index, self.time_slider.value())
            self._refresh_ui()
        except (StopIteration, ValueError) as exc:
            self.statusBar().showMessage(str(exc))

    def _trim_at_playhead(self) -> None:
        try:
            index = next(i for i, clip in enumerate(self.project.clips) if clip.timeline_in_us < self.time_slider.value() < clip.timeline_out_us)
            clip = self.project.clips[index].normalized()
            if self.time_slider.value() - clip.timeline_in_us < clip.timeline_out_us - self.time_slider.value():
                self.timeline.trim(index, self.time_slider.value(), clip.timeline_out_us)
            else:
                self.timeline.trim(index, clip.timeline_in_us, self.time_slider.value())
            self._refresh_ui()
        except (StopIteration, ValueError) as exc:
            self.statusBar().showMessage(str(exc))

    def _toggle_play(self) -> None:
        if not self.project.elements:
            self.playing = False
            self.timer.stop()
            self.statusBar().showMessage("Timeline is empty; add a screen recording before playing")
            self.play_button.setText("Play")
            self.preview.set_time(self.time_slider.value())
            return
        self.playing = not self.playing
        self.play_button.setText("Pause" if self.playing else "Play")
        if self.playing:
            self._start_preview_audio()
            self.timer.start()
        elif self.capture_engine is None:
            self._stop_preview_audio()
            self.timer.stop()

    def _build_preview_audio(self) -> bytes | None:
        return _build_preview_audio_bytes(self.project)

    def _start_preview_audio(self) -> None:
        if winsound is None:
            return
        self._preview_audio_generation += 1
        generation = self._preview_audio_generation
        worker = PreviewAudioWorker(self.project)
        self._preview_audio_worker = worker
        worker.signals.finished.connect(lambda payload: self._on_preview_audio_ready(generation, payload))
        self._preview_audio_pool.start(worker)

    def _on_preview_audio_ready(self, generation: int, payload: object) -> None:
        if generation != self._preview_audio_generation or not self.playing or not isinstance(payload, bytes):
            return
        self._preview_audio_bytes = payload
        # WinMM does not support SND_ASYNC together with SND_MEMORY.  The
        # previous combination raised RuntimeError on Windows and killed the
        # preview worker callback.  Use an exact temporary WAV file instead;
        # this remains native WinMM playback and lets playback stay async.
        self._stop_preview_audio_file()
        try:
            descriptor, filename = tempfile.mkstemp(prefix="screenstudio-preview-", suffix=".wav")
            os.close(descriptor)
            path = Path(filename)
            path.write_bytes(payload)
            self._preview_audio_temp = path
            winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC)
        except (OSError, RuntimeError) as exc:
            self._stop_preview_audio_file()
            self.statusBar().showMessage(f"Preview audio unavailable: {exc}")

    def _stop_preview_audio(self) -> None:
        self._preview_audio_generation += 1
        if winsound is not None:
            winsound.PlaySound(None, winsound.SND_PURGE)
        self._preview_audio_bytes = None
        self._stop_preview_audio_file()

    def _stop_preview_audio_file(self) -> None:
        path = self._preview_audio_temp
        self._preview_audio_temp = None
        if path is not None:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass

    def _export_plan(self) -> None:
        filename, _ = QFileDialog.getSaveFileName(self, "Export render plan", "render-plan.json", "JSON (*.json)")
        if not filename:
            return
        path = write_render_plan(self.project, filename)
        self.statusBar().showMessage(f"Wrote render plan {path}")

    def _export_media(self) -> None:
        filename, _ = QFileDialog.getSaveFileName(self, "Export media", "export.mp4", "MP4 video (*.mp4)")
        if not filename:
            return
        if self._export_thread is not None and self._export_thread.isRunning():
            self.statusBar().showMessage("An export is already running")
            return
        try:
            export_project_snapshot = Project.from_dict(self.project.to_dict())
        except (TypeError, ValueError) as exc:
            QMessageBox.critical(self, "Export failed", f"Could not snapshot the project for export:\n{exc}")
            return
        self.export_progress_bar.show()
        self.export_progress_bar.setFormat("Exporting…")
        self._export_progress = QProgressDialog("Rendering with native Media Foundation…", "", 0, 0, self)
        self._export_progress.setWindowTitle("Exporting media")
        self._export_progress.setCancelButton(None)
        self._export_progress.setWindowModality(Qt.WindowModality.WindowModal)
        self._export_progress.setMinimumDuration(0)
        self._export_progress.show()
        self.media_export_button.setEnabled(False)
        self._export_thread = QThread(self)
        self._export_worker = ExportWorker(export_project_snapshot, Path(filename))
        self._export_worker.moveToThread(self._export_thread)
        self._export_thread.started.connect(self._export_worker.run)
        self._export_worker.finished.connect(self._on_export_finished)
        self._export_worker.failed.connect(self._on_export_failed)
        self._export_worker.finished.connect(self._export_thread.quit)
        self._export_worker.failed.connect(self._export_thread.quit)
        self._export_thread.finished.connect(self._export_worker.deleteLater)
        self._export_thread.finished.connect(self._on_export_thread_finished)
        self._export_thread.start()
        self.statusBar().showMessage("Export started…")

    @Slot(object)
    def _on_export_finished(self, result: object) -> None:
        output_path = getattr(result, "output_path", "")
        backend = getattr(result, "backend", "native-render")
        warnings = tuple(getattr(result, "warnings", ()))
        message = f"Export completed: {output_path}"
        if warnings:
            message += " | " + " ; ".join(warnings)
        self.statusBar().showMessage(message, 12_000)
        QMessageBox.information(self, "Export completed", f"The media export is ready.\n\n{output_path}\n\nBackend: {backend}")

    @Slot(str)
    def _on_export_failed(self, error: str) -> None:
        self.statusBar().showMessage("Export failed", 12_000)
        QMessageBox.critical(self, "Export failed", error)

    @Slot()
    def _on_export_thread_finished(self) -> None:
        if self._export_progress is not None:
            self._export_progress.close()
            self._export_progress.deleteLater()
            self._export_progress = None
        self.export_progress_bar.hide()
        self.media_export_button.setEnabled(True)
        thread = self._export_thread
        self._export_thread = None
        self._export_worker = None
        if thread is not None:
            thread.deleteLater()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API name
        if self.capture_engine is not None:
            self._stop_capture()
        if self._export_thread is not None and self._export_thread.isRunning():
            self._export_thread.quit()
            self._export_thread.wait(2000)
        if self._discovery_thread is not None and self._discovery_thread.isRunning():
            self._discovery_thread.quit()
            self._discovery_thread.wait(2000)
        self._stop_preview_audio()
        event.accept()
