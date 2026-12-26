from __future__ import annotations

from datetime import datetime
from pathlib import Path
import time

from PySide6.QtCore import QObject, QThread, QTimer, Qt, Signal, Slot
from PySide6.QtGui import QAction, QCursor, QFont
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
    QSizePolicy,
    QStackedWidget,
    QSpinBox,
    QDoubleSpinBox,
    QSplitter,
    QStatusBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .auto_zoom import suggest_zoom_regions
from .capture import CaptureRequest, create_engine
from .export import export_project
from .models import CameraRegion, Clip, CursorSample, Project
from .preview import PreviewWidget
from .render_plan import write_render_plan
from .library import ProjectCard, create_project, filter_projects, scan_projects
from .native_media import enumerate_sources
from .screen_capture import enumerate_monitors, enumerate_windows
from .timeline import TimelineModel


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


class TimelineWidget(QWidget):
    playheadChanged = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.project: Project | None = None
        self.time_us = 0
        self.setMinimumHeight(220)
        self.setMouseTracking(True)

    def set_project(self, project: Project | None) -> None:
        self.project = project
        self.update()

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
        left, right = 12.0, float(self.width() - 12)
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
        painter.setBrush(QColor(track_color["VIDEO"]))
        for clip in project.clips:
            start = left + (right - left) * clip.timeline_in_us / duration
            end = left + (right - left) * clip.timeline_out_us / duration
            painter.drawRoundedRect(start, track_y["VIDEO"], max(4.0, end - start), 26, 4, 4)
        painter.setBrush(QColor(track_color["CAMERA"]))
        for overlay in project.overlays:
            if overlay.get("kind") != "webcam":
                continue
            start = left + (right - left) * int(overlay.get("start_us", 0)) / duration
            end = left + (right - left) * int(overlay.get("end_us", project.duration_us)) / duration
            painter.drawRoundedRect(start, track_y["CAMERA"], max(4.0, end - start), 24, 4, 4)
        painter.setBrush(QColor(track_color["AUDIO"]))
        for track in project.audio_tracks:
            start = left + (right - left) * int(track.get("start_us", 0)) / duration
            end = left + (right - left) * int(track.get("end_us", project.duration_us)) / duration
            painter.drawRoundedRect(start, track_y["AUDIO"], max(4.0, end - start), 24, 4, 4)
        painter.setBrush(QColor(track_color["ZOOM"]))
        for region in project.cameras:
            start = left + (right - left) * region.start_us / duration
            end = left + (right - left) * region.end_us / duration
            painter.drawRoundedRect(start, track_y["ZOOM"], max(3.0, end - start), 24, 3, 3)
        painter.setBrush(QColor(track_color["CAPTIONS"]))
        for caption in project.captions:
            start = left + (right - left) * int(caption.get("start_us", 0)) / duration
            end = left + (right - left) * int(caption.get("end_us", project.duration_us)) / duration
            painter.drawRoundedRect(start, track_y["CAPTIONS"], max(4.0, end - start), 22, 3, 3)
        painter.setBrush(QColor("#ef4444"))
        playhead_x = left + (right - left) * min(duration, self.time_us) / duration
        painter.drawRect(playhead_x - 1, 28, 2, 180)
        painter.setPen(QColor("#c7d0db"))
        for label, y in track_y.items():
            painter.drawText(12, y + 18, label)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API name
        if self.project and self.project.duration_us > 0 and event.button() == Qt.MouseButton.LeftButton:
            left, right = 12.0, float(self.width() - 12)
            ratio = min(1.0, max(0.0, (event.position().x() - left) / max(1.0, right - left)))
            self.playheadChanged.emit(round(ratio * self.project.duration_us))
        super().mousePressEvent(event)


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
        new_button = QPushButton("＋  New recording")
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
        self.playing = False
        self._discovery_thread: QThread | None = None
        self._discovery_worker: DeviceDiscoveryWorker | None = None
        self._discovered_sources: dict[str, list[dict]] = {}
        self._build_ui()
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
        self._build_menu()

        self.preview = PreviewWidget()
        self.preview.setMinimumSize(320, 220)
        self.preview.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.preview.clicked.connect(self._preview_clicked)
        self.timeline_view = TimelineWidget()
        self.timeline_view.playheadChanged.connect(self._set_time)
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
        self.camera_mode_combo.addItem("Waiting for camera inventory", (0, 0, 0))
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
        cursor_form = QFormLayout()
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
        self.webcam_frame_combo.addItems(["Rounded", "Circle", "Soft blur", "Square"])
        self.webcam_mirror = QCheckBox("Mirror camera")
        self.webcam_scale = QDoubleSpinBox()
        self.webcam_scale.setRange(0.1, 0.6)
        self.webcam_scale.setSingleStep(0.01)
        self.webcam_scale.setValue(0.22)
        self.webcam_scale.valueChanged.connect(self._update_webcam_overlay)
        camera_form = QFormLayout()
        camera_form.addRow(self.webcam_enabled)
        camera_form.addRow("Frame", self.webcam_frame_combo)
        camera_form.addRow("Size", self.webcam_scale)
        camera_form.addRow(self.webcam_mirror)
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

        right = QWidget()
        right.setMinimumWidth(360)
        right.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(8, 8, 8, 8)
        right_layout.setSpacing(8)
        right_layout.addWidget(inspector_tabs)

        inspector_scroll = QScrollArea()
        inspector_scroll.setMinimumWidth(380)
        inspector_scroll.setWidgetResizable(True)
        inspector_scroll.setFrameShape(QFrame.Shape.NoFrame)
        inspector_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inspector_scroll.setWidget(right)

        top = QSplitter(Qt.Orientation.Horizontal)
        top.addWidget(self.preview)
        top.addWidget(inspector_scroll)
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
        self.play_button.clicked.connect(self._toggle_play)
        buttons = (self.home_button, self.new_button, self.open_button, self.save_button, self.capture_button,
                   self.stop_button, self.auto_zoom_button, self.export_button, self.media_export_button, self.play_button)
        for index, button in enumerate(buttons):
            button.setMinimumHeight(30)
            controls.addWidget(button, index // 5, index % 5)
        for column in range(5):
            controls.setColumnStretch(column, 1)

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
                button.clicked.connect(lambda _checked=False, index=tab_index: self.inspector_tabs.setCurrentIndex(index))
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
                "frame": self.webcam_frame_combo.currentText(),
                "mirror": self.webcam_mirror.isChecked(),
            }
            self.project.overlays.append(overlay)
        elif overlay is not None:
            overlay["visible"] = bool(enabled)
        self.preview.update()

    def _update_webcam_overlay(self, value: float) -> None:
        overlay = next((item for item in self.project.overlays if item.get("kind") == "webcam"), None)
        if overlay is not None:
            overlay["width"] = float(value)
            overlay["height"] = float(value) * 0.75
            self.preview.update()

    def _build_menu(self) -> None:
        file_menu = self.menuBar().addMenu("File")
        for title, callback, shortcut in (("New", self._new_project, "Ctrl+N"), ("Open", self._open_project, "Ctrl+O"), ("Save", self._save_project, "Ctrl+S"), ("Quit", self.close, "Ctrl+Q")):
            action = QAction(title, self)
            action.triggered.connect(callback)
            action.setShortcut(shortcut)
            file_menu.addAction(action)
        capture_menu = self.menuBar().addMenu("Capture")
        action = QAction("Start capture", self)
        action.triggered.connect(self._start_capture)
        capture_menu.addAction(action)
        action = QAction("Stop capture", self)
        action.triggered.connect(self._stop_capture)
        capture_menu.addAction(action)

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
        self.stop_button.setEnabled(self.capture_engine is not None)
        self.capture_button.setEnabled(self.capture_engine is None)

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
            self.camera_mode_combo.addItem("Not selected", (0, 0, 0))
            return
        capabilities = list(camera.get("capabilities", []))
        for capability in capabilities:
            width = int(capability.get("width", 0))
            height = int(capability.get("height", 0))
            fps = float(capability.get("fps", 0))
            label = f"{width}×{height} @ {fps:g} fps ({capability.get('format', 'unknown')})"
            self.camera_mode_combo.addItem(label, (width, height, round(fps)))
        if not capabilities:
            self.camera_mode_combo.addItem("No advertised modes", (0, 0, 0))

    def _set_time(self, time_us: int) -> None:
        time_us = min(max(0, int(time_us)), max(0, self.project.duration_us))
        self.time_slider.blockSignals(True)
        self.time_slider.setValue(time_us)
        self.time_slider.blockSignals(False)
        self.preview.set_time(time_us)
        self.timeline_view.set_time(time_us)

    def _tick(self) -> None:
        if self.capture_engine is not None:
            elapsed = (time.perf_counter_ns() - self.capture_started_ns) // 1000
            screen = QApplication.primaryScreen()
            geometry = screen.availableGeometry() if screen else None
            position = QCursor.pos()
            u = (position.x() - geometry.left()) / max(1, geometry.width()) if geometry else 0.5
            v = (position.y() - geometry.top()) / max(1, geometry.height()) if geometry else 0.5
            self.capture_engine.record_cursor(u, v, time_us=elapsed)
            self._set_time(elapsed)
        elif self.playing:
            next_time = self.time_slider.value() + 33_000
            if next_time >= self.project.duration_us:
                self.playing = False
                next_time = 0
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
        self.project = Project(name="Untitled recording", duration_us=10_000_000)
        self.project.clips = [Clip("screen-1", 0, self.project.duration_us, 0, self.project.duration_us)]
        self.project.overlays = []
        self.project_path = None
        self.timeline = TimelineModel(self.project)
        self._toggle_webcam_overlay(True)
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
        capture_dir = Path.cwd() / "build" / "captures" / datetime.now().strftime("session-%Y%m%d-%H%M%S")
        source_kind = str(self.source_combo.currentData() or "monitor")
        target = self.capture_target.currentData()
        monitor_index = int(target) if source_kind == "monitor" and target is not None else -1
        window_title = str(target or "") if source_kind == "window" else ""
        output_file = capture_dir / "screen.mp4"
        camera = self.camera_combo.currentData()
        camera_mode = self.camera_mode_combo.currentData() or (0, 0, 0)
        self.capture_request = CaptureRequest(
            capture_dir,
            source_kind=source_kind,
            width=1920,
            height=1080,
            fps=60,
            monitor_index=monitor_index,
            window_title=window_title,
            video_codec="native_h264",
            output_file=output_file,
            encoder_name=str(self.codec_combo.currentData() or "native_h264_auto"),
            quality_mode=str(self.quality_combo.currentData() or "high"),
            system_audio=self.system_audio_checkbox.isChecked(),
            microphone=self.microphone_checkbox.isChecked(),
            microphone_id=str(self.microphone_combo.currentData() or ""),
            camera_id=str(camera.get("device_id", "")) if self.webcam_enabled.isChecked() and isinstance(camera, dict) else "",
            camera_width=int(camera_mode[0]),
            camera_height=int(camera_mode[1]),
            camera_fps=int(camera_mode[2]),
        )
        self.capture_engine = create_engine(self.capture_request)
        try:
            metadata = self.capture_engine.start(self.capture_request)
        except Exception as exc:  # noqa: BLE001 - surface backend errors in UI
            self.capture_engine = None
            QMessageBox.critical(self, "Capture failed", str(exc))
            return
        self.capture_started_ns = time.perf_counter_ns()
        media = [{"id": "screen-1", "kind": "screen", "path": str(output_file)}]
        if self.webcam_enabled.isChecked() and isinstance(camera, dict):
            media.append({"id": "camera-1", "kind": "camera", "path": "native://camera", "device_id": camera.get("device_id", "")})
        audio_tracks = []
        if self.system_audio_checkbox.isChecked():
            audio_tracks.append({"id": "system-audio", "kind": "system", "start_us": 0, "end_us": 1})
        if self.microphone_checkbox.isChecked():
            audio_tracks.append({"id": "microphone", "kind": "microphone", "start_us": 0, "end_us": 1, "device_id": self.microphone_combo.currentData() or ""})
        overlays = []
        if self.webcam_enabled.isChecked():
            overlays.append({"id": "webcam-1", "kind": "webcam", "x": 0.72, "y": 0.66, "width": float(self.webcam_scale.value()), "height": float(self.webcam_scale.value()) * 0.75, "start_us": 0, "end_us": 1, "visible": True})
        self.project = Project(name=self.project.name, duration_us=1, media=media, overlays=overlays, audio_tracks=audio_tracks)
        self.timeline = TimelineModel(self.project)
        self.timer.start()
        self._refresh_ui()
        self.statusBar().showMessage(f"Recording with {metadata['backend']} into {capture_dir}")

    def _stop_capture(self) -> None:
        if self.capture_engine is None or self.capture_request is None:
            return
        duration_us = max(1, (time.perf_counter_ns() - self.capture_started_ns) // 1000)
        self.timer.stop()
        project_name = self.project.name
        configured_overlays = list(self.project.overlays)
        configured_audio = list(self.project.audio_tracks)
        try:
            self.project = self.capture_engine.stop(self.capture_request, duration_us)
            self.project.name = project_name
            self.project.overlays = configured_overlays
            self.project.audio_tracks = [
                {**track, "end_us": self.project.duration_us} for track in configured_audio
            ]
            self.project.overlays = [
                {**overlay, "end_us": self.project.duration_us} for overlay in configured_overlays
            ]
            self.project.clips = [Clip("screen-1", 0, self.project.duration_us, 0, self.project.duration_us)]
            self.project.cameras = suggest_zoom_regions(self.project.cursor, self.project.duration_us)
            self.timeline = TimelineModel(self.project)
            self.statusBar().showMessage(f"Capture complete: {self.project.duration_us / 1_000_000:.2f}s")
        except Exception as exc:  # noqa: BLE001 - surface backend errors in UI
            QMessageBox.critical(self, "Capture finalization failed", str(exc))
        finally:
            self.capture_engine = None
            self.capture_request = None
            self._refresh_ui()

    def _auto_zoom(self) -> None:
        self.project.cameras = suggest_zoom_regions(self.project.cursor, self.project.duration_us)
        self._refresh_ui()
        self.statusBar().showMessage(f"Generated {len(self.project.cameras)} camera regions")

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
        self.playing = not self.playing
        self.play_button.setText("Pause" if self.playing else "Play")
        if self.playing:
            self.timer.start()
        elif self.capture_engine is None:
            self.timer.stop()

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
        try:
            result = export_project(self.project, filename, run_ffmpeg=False)
            if result.backend in {"native-copy", "ffmpeg"}:
                self.statusBar().showMessage(f"Exported {result.output_path}")
            else:
                self.statusBar().showMessage(f"No playable source; wrote {result.render_plan_path}")
        except Exception as exc:  # noqa: BLE001 - surface export errors in UI
            QMessageBox.critical(self, "Export failed", str(exc))

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API name
        if self.capture_engine is not None:
            self._stop_capture()
        if self._discovery_thread is not None and self._discovery_thread.isRunning():
            self._discovery_thread.quit()
            self._discovery_thread.wait(2000)
        event.accept()
