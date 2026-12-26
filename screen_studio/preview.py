from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .models import Project
from .motion import camera_state_at_time, interpolate_cursor, smooth_cursor


class PreviewWidget(QWidget):
    """Lightweight preview canvas for the shared project/render model.

    It deliberately renders a deterministic placeholder screen when a real video
    decoder is not available. The same camera and cursor math is used by the
    render-plan generator, so the editor remains useful before FFmpeg is added.
    """

    clicked = Signal(float, float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.project: Project | None = None
        self.time_us = 0
        self.setMinimumSize(480, 270)
        self.setMouseTracking(True)

    def set_project(self, project: Project | None) -> None:
        self.project = project
        self.update()

    def set_time(self, time_us: int) -> None:
        self.time_us = max(0, int(time_us))
        self.update()

    def _content_rect(self) -> QRectF:
        margin = 16.0
        width = max(1.0, self.width() - margin * 2)
        height = width * 9.0 / 16.0
        if height > self.height() - margin * 2:
            height = max(1.0, self.height() - margin * 2)
            width = height * 16.0 / 9.0
        return QRectF((self.width() - width) / 2, (self.height() - height) / 2, width, height)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API name
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor("#11151b"))
        rect = self._content_rect()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#20242b"))
        painter.drawRoundedRect(rect, 12, 12)

        project = self.project
        if project is None:
            painter.setPen(QColor("#b8c1cc"))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "Open or create a project")
            return

        focus_u, focus_v, scale = camera_state_at_time(project.cameras, self.time_us, project.zoom_keyframes)

        # Synthetic desktop preview. The geometry is stable and makes camera
        # motion visible without requiring a media decoder in the UI process.
        painter.save()
        painter.setClipRect(rect)
        content = QRectF(rect)
        if scale > 1.0:
            content = QRectF(
                rect.left() - (focus_u * scale - 0.5) * rect.width(),
                rect.top() - (focus_v * scale - 0.5) * rect.height(),
                rect.width() * scale,
                rect.height() * scale,
            )
        painter.fillRect(content, QColor("#20242b"))
        painter.setPen(QPen(QColor("#343c48"), 1))
        for i in range(1, 12):
            x = content.left() + content.width() * i / 12
            painter.drawLine(QPointF(x, content.top()), QPointF(x, content.bottom()))
        for i in range(1, 7):
            y = content.top() + content.height() * i / 7
            painter.drawLine(QPointF(content.left(), y), QPointF(content.right(), y))

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#2f80ed"))
        painter.drawRoundedRect(QRectF(content.left() + 28, content.top() + 28, content.width() * 0.34, 42), 8, 8)
        painter.setBrush(QColor("#2dd4a7"))
        painter.drawRoundedRect(QRectF(content.left() + 28, content.top() + 90, content.width() * 0.22, 130), 8, 8)
        painter.setBrush(QColor("#f59e0b"))
        painter.drawRoundedRect(QRectF(content.right() - content.width() * 0.31, content.top() + 90, content.width() * 0.25, 130), 8, 8)
        painter.setPen(QColor("#f4f7fb"))
        painter.setFont(QFont("Segoe UI", 15, QFont.Weight.DemiBold))
        painter.drawText(QRectF(content.left() + 48, content.top() + 38, content.width() * 0.3, 24), "Screen Studio")
        painter.setFont(QFont("Segoe UI", 10))
        painter.drawText(QRectF(content.left() + 48, content.top() + 110, content.width() * 0.18, 24), "Preview canvas")
        painter.restore()

        cursor = interpolate_cursor(smooth_cursor(project.cursor), self.time_us)
        if cursor:
            u, v = cursor
            x = rect.left() + u * rect.width()
            y = rect.top() + v * rect.height()
            if scale > 1.0:
                x = content.left() + u * content.width()
                y = content.top() + v * content.height()
            painter.setPen(QPen(QColor("#ffffff"), 2))
            painter.setBrush(QColor(20, 20, 20, 220))
            painter.drawEllipse(QPointF(x, y), 9, 9)
            painter.setPen(QPen(QColor("#2f80ed"), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(x, y), 15, 15)

            click = next(
                (
                    sample
                    for sample in reversed(project.cursor)
                    if sample.time_us <= self.time_us and sample.event in {"click", "double-click", "right-click", "middle-click"}
                ),
                None,
            )
            if click and self.time_us - click.time_us < 280_000:
                radius = 16 + 28 * (1.0 - (self.time_us - click.time_us) / 280_000)
                painter.setPen(QPen(QColor(47, 128, 237, 180), 3))
                painter.drawEllipse(QPointF(x, y), radius, radius)

        # Webcam is an editor overlay, independent of the source crop. The
        # synthetic surface is intentional until the native camera stream is
        # attached to the render graph; its geometry and styling are already
        # persisted in the project and used by the export plan.
        webcam = next((item for item in project.overlays if item.get("kind") == "webcam"), None)
        if webcam:
            start = int(webcam.get("start_us", 0))
            end = int(webcam.get("end_us", project.duration_us))
            if start <= self.time_us <= end and bool(webcam.get("visible", True)):
                left = rect.left() + float(webcam.get("x", 0.72)) * rect.width()
                top = rect.top() + float(webcam.get("y", 0.66)) * rect.height()
                width = max(48.0, float(webcam.get("width", 0.22)) * rect.width())
                height = max(36.0, float(webcam.get("height", 0.22)) * rect.height())
                painter.setPen(QPen(QColor("#0f172a"), 3))
                painter.setBrush(QColor("#26354a"))
                painter.drawRoundedRect(QRectF(left, top, width, height), 12, 12)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor("#3d6d91"))
                painter.drawEllipse(QPointF(left + width * 0.5, top + height * 0.39), width * 0.12, height * 0.17)
                painter.setBrush(QColor("#5c9ac2"))
                painter.drawEllipse(QRectF(left + width * 0.26, top + height * 0.48, width * 0.48, height * 0.4))
                painter.setPen(QColor("#e6edf5"))
                painter.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
                painter.drawText(QRectF(left + 8, top + 8, width - 16, 16), "WEBCAM")

        painter.setPen(QColor("#aeb8c4"))
        painter.setFont(QFont("Segoe UI", 9))
        painter.drawText(self.rect().adjusted(12, 0, -12, -8), Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight, f"{self.time_us / 1_000_000:.2f}s")

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API name
        if event.button() == Qt.MouseButton.LeftButton:
            rect = self._content_rect()
            if rect.contains(event.position()):
                u = min(1.0, max(0.0, (event.position().x() - rect.left()) / rect.width()))
                v = min(1.0, max(0.0, (event.position().y() - rect.top()) / rect.height()))
                self.clicked.emit(u, v)
        super().mousePressEvent(event)
