from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, QPointF, QRectF, QRunnable, QThreadPool, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QTransform
from PySide6.QtWidgets import QWidget

from .models import Project
from .motion import camera_state_for_cursor_mode, interpolate_cursor, smooth_cursor
from .layers import normalize_element
from .native_media import _module


class _NativeFrameSignals(QObject):
    finished = Signal(int, int, object, int, str)


class _NativeFrameWorker(QRunnable):
    """Decode one frame through the C++ Media Foundation Source Reader."""

    def __init__(self, path: str, source_time_us: int, generation: int, signals: _NativeFrameSignals) -> None:
        super().__init__()
        self.path = path
        self.source_time_us = source_time_us
        self.generation = generation
        self.signals = signals

    def run(self) -> None:  # noqa: D401 - QRunnable API
        try:
            payload = _module().decode_video_frame(self.path, self.source_time_us)
            width = int(payload["width"])
            height = int(payload["height"])
            raw = bytes(payload["rgba"])
            image = QImage(raw, width, height, width * 4, QImage.Format.Format_RGBA8888).copy()
            timestamp_us = int(payload.get("timestamp_us", self.source_time_us))
            self.signals.finished.emit(self.generation, self.source_time_us, image, timestamp_us, "")
        except Exception as exc:  # noqa: BLE001 - forward native errors to the UI
            self.signals.finished.emit(self.generation, self.source_time_us, QImage(), -1, str(exc))


class PreviewWidget(QWidget):
    """Lightweight preview canvas for the shared project/render model.

    When a recorded screen file is available, the C++ extension decodes frames
    through Media Foundation's Source Reader. Qt is used only for painting the
    returned RGBA frame; Qt Multimedia is intentionally not involved.
    """

    clicked = Signal(float, float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.project: Project | None = None
        self.time_us = 0
        self._display_time_us = 0
        self._requested_time_us = 0
        self._video_source = ""
        self._video_file_available = False
        self._video_image = QImage()
        self._camera_source = ""
        self._camera_file_available = False
        self._camera_image = QImage()
        self._video_error = ""
        self._frame_pool = QThreadPool(self)
        self._frame_pool.setMaxThreadCount(2)
        self._video_signals = _NativeFrameSignals()
        self._camera_signals = _NativeFrameSignals()
        self._video_signals.finished.connect(self._on_native_video_frame)
        self._camera_signals.finished.connect(self._on_native_camera_frame)
        self._video_generation = 0
        self._camera_generation = 0
        self._video_pending = False
        self._camera_pending = False
        self._video_requested_key: tuple[str, int] | None = None
        self._camera_requested_key: tuple[str, int] | None = None
        # A Media Foundation Source Reader seek is relatively expensive.  A
        # timer coalesces slider/playhead changes so a fast drag never queues
        # one native open/seek for every mouse event.
        self._video_request_timer = QTimer(self)
        self._video_request_timer.setSingleShot(True)
        self._video_request_timer.timeout.connect(lambda: self._start_latest_native_frame(camera=False))
        self._camera_request_timer = QTimer(self)
        self._camera_request_timer.setSingleShot(True)
        self._camera_request_timer.timeout.connect(lambda: self._start_latest_native_frame(camera=True))
        self.setMinimumSize(480, 270)
        self.setMouseTracking(True)

    def set_project(self, project: Project | None) -> None:
        self.project = project
        source = ""
        if project is not None:
            source = str(next((item.get("path", "") for item in project.media if item.get("kind") == "screen"), ""))
        camera_source = ""
        if project is not None:
            camera_media = next((item for item in project.media if item.get("kind") == "camera"), None)
            camera_source = str(camera_media.get("path", "")) if camera_media else ""
        source_file_available = bool(source) and not source.startswith(("synthetic://", "native://")) and Path(source).is_file()
        if source != self._video_source or source_file_available != self._video_file_available:
            self._video_generation += 1
            self._video_source = source
            self._video_file_available = source_file_available
            self._video_image = QImage()
            self._video_error = ""
            self._video_pending = False
            self._video_requested_key = None
            self._video_request_timer.stop()
        camera_is_file = bool(camera_source) and not camera_source.startswith(("synthetic://", "native://"))
        camera_file_available = bool(camera_is_file and Path(camera_source).is_file())
        reload_camera = (
            camera_source != self._camera_source
            or (camera_file_available and not self._camera_file_available)
        )
        if reload_camera:
            self._camera_generation += 1
            self._camera_source = camera_source
            self._camera_file_available = camera_file_available
            self._camera_image = QImage()
            self._camera_pending = False
            self._camera_requested_key = None
            self._camera_request_timer.stop()
        elif camera_source == self._camera_source:
            self._camera_file_available = camera_file_available
        if source_file_available or camera_file_available:
            QTimer.singleShot(0, lambda: self.set_time(self.time_us))
        self.update()

    def _request_native_frame(self, path: str, source_time_us: int, *, camera: bool) -> None:
        if not path or not Path(path).is_file():
            return
        source_time_us = max(0, int(source_time_us))
        key = (str(Path(path).resolve()), source_time_us)
        if camera:
            self._camera_requested_key = key
            if self._camera_pending or self._camera_request_timer.isActive():
                return
            timer = self._camera_request_timer
        else:
            self._video_requested_key = key
            if self._video_pending or self._video_request_timer.isActive():
                return
            timer = self._video_request_timer
        # 16 ms is enough to keep the preview responsive while bounding native
        # decoder work to roughly one request per UI frame during scrubbing.
        timer.start(16)

    def _start_latest_native_frame(self, *, camera: bool) -> None:
        key = self._camera_requested_key if camera else self._video_requested_key
        if key is None:
            return
        if camera:
            if self._camera_pending:
                return
            self._camera_pending = True
            generation = self._camera_generation
            signals = self._camera_signals
        else:
            if self._video_pending:
                return
            self._video_pending = True
            generation = self._video_generation
            signals = self._video_signals
        self._frame_pool.start(_NativeFrameWorker(key[0], key[1], generation, signals))

    def _on_native_video_frame(self, generation: int, source_time_us: int, image: QImage, timestamp_us: int, error: str) -> None:
        if generation != self._video_generation:
            return
        self._video_pending = False
        if error:
            self._video_error = f"{error} ({self._video_source})"
        elif not image.isNull():
            self._video_error = ""
            self._video_image = image
            self._display_time_us = self._timeline_time_for_source(timestamp_us if timestamp_us >= 0 else source_time_us)
        self.update()
        requested = self._video_requested_key
        if requested is not None and requested[1] != source_time_us and requested[0] == str(Path(self._video_source).resolve()):
            if not self._video_request_timer.isActive():
                self._video_request_timer.start(16)

    def _on_native_camera_frame(self, generation: int, source_time_us: int, image: QImage, _timestamp_us: int, error: str) -> None:
        if generation != self._camera_generation:
            return
        self._camera_pending = False
        if not error and not image.isNull():
            self._camera_image = image
        self.update()
        requested = self._camera_requested_key
        if requested is not None and requested[1] != source_time_us and requested[0] == str(Path(self._camera_source).resolve()):
            if not self._camera_request_timer.isActive():
                self._camera_request_timer.start(16)

    def _timeline_elements(self, time_us: int, *, track: str | None = None) -> list[dict]:
        if self.project is None:
            return []
        result = []
        for raw in self.project.elements:
            item = normalize_element(raw)
            if track is not None and str(item.get("track", "")).casefold() != track.casefold():
                continue
            if int(item.get("start_us", 0)) <= time_us < int(item.get("end_us", 0)):
                result.append(item)
        return sorted(result, key=lambda item: int(item.get("z_index", 0)))

    @staticmethod
    def _element_source_in(element: dict) -> int:
        properties = element.get("properties") or {}
        return max(0, int(element.get("source_in_us", properties.get("source_in_us", 0)) or 0))

    @staticmethod
    def _element_rate(element: dict) -> float:
        properties = element.get("properties") or {}
        return max(0.05, float(element.get("rate", properties.get("rate", 1.0)) or 1.0))

    def _screen_asset_id(self) -> str:
        if self.project is None:
            return "screen-1"
        return str(next((item.get("id") for item in self.project.media if item.get("kind") == "screen"), "screen-1"))

    def _active_asset_element(self, asset_id: str, time_us: int, track: str | None = None) -> dict | None:
        candidates = [
            item for item in self._timeline_elements(time_us, track=track)
            if str(item.get("asset_id")) == str(asset_id)
        ]
        return candidates[-1] if candidates else None

    def _source_time_for_asset(self, asset_id: str, time_us: int, track: str | None = None) -> int:
        element = self._active_asset_element(asset_id, time_us, track)
        if element is None:
            return max(0, int(time_us))
        source = self._element_source_in(element)
        return max(0, source + round((time_us - int(element["start_us"])) * self._element_rate(element)))

    def _timeline_time_for_source(self, source_us: int) -> int:
        element = self._active_asset_element(self._screen_asset_id(), self._requested_time_us, "video")
        if element is None:
            return self._requested_time_us
        rate = self._element_rate(element)
        return max(0, int(element["start_us"]) + round((int(source_us) - self._element_source_in(element)) / rate))

    def set_time(self, time_us: int) -> None:
        self.time_us = max(0, int(time_us))
        self._requested_time_us = self.time_us
        if self._video_image.isNull():
            self._display_time_us = self.time_us
        screen_element = self._active_asset_element(self._screen_asset_id(), self.time_us, "video")
        if screen_element is not None and self._video_file_available and self._video_source:
            self._request_native_frame(
                self._video_source,
                self._source_time_for_asset(self._screen_asset_id(), self.time_us, "video"),
                camera=False,
            )
        camera_asset_id = str(next((item.get("asset_id", "camera-1") for item in self.project.overlays if item.get("kind") == "webcam"), "camera-1")) if self.project else "camera-1"
        camera_element = self._active_asset_element(camera_asset_id, self.time_us, "camera")
        if camera_element is not None and self._camera_file_available and self._camera_source:
            self._request_native_frame(
                self._camera_source,
                self._source_time_for_asset(camera_asset_id, self.time_us, "camera"),
                camera=True,
            )
        self.update()

    def _content_rect(self) -> QRectF:
        margin = 16.0
        width = max(1.0, self.width() - margin * 2)
        height = width * 9.0 / 16.0
        if height > self.height() - margin * 2:
            height = max(1.0, self.height() - margin * 2)
            width = height * 16.0 / 9.0
        return QRectF((self.width() - width) / 2, (self.height() - height) / 2, width, height)

    @staticmethod
    def _camera_shape_path(rect: QRectF, frame: str) -> QPainterPath:
        path = QPainterPath()
        mode = str(frame or "rounded").casefold()
        if mode == "circle":
            side = min(rect.width(), rect.height())
            square = QRectF(rect.center().x() - side / 2, rect.center().y() - side / 2, side, side)
            path.addEllipse(square)
        elif mode == "pill":
            path.addRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        elif mode == "hexagon":
            points = [
                QPointF(rect.left() + rect.width() * 0.25, rect.top()),
                QPointF(rect.left() + rect.width() * 0.75, rect.top()),
                QPointF(rect.right(), rect.top() + rect.height() * 0.5),
                QPointF(rect.left() + rect.width() * 0.75, rect.bottom()),
                QPointF(rect.left() + rect.width() * 0.25, rect.bottom()),
                QPointF(rect.left(), rect.top() + rect.height() * 0.5),
            ]
            path.moveTo(points[0])
            for point in points[1:]:
                path.lineTo(point)
            path.closeSubpath()
        elif mode == "custom":
            points = [
                QPointF(rect.left() + rect.width() * 0.2, rect.top()),
                QPointF(rect.left() + rect.width() * 0.8, rect.top()),
                QPointF(rect.right(), rect.top() + rect.height() * 0.2),
                QPointF(rect.right(), rect.top() + rect.height() * 0.8),
                QPointF(rect.left() + rect.width() * 0.8, rect.bottom()),
                QPointF(rect.left() + rect.width() * 0.2, rect.bottom()),
                QPointF(rect.left(), rect.top() + rect.height() * 0.8),
                QPointF(rect.left(), rect.top() + rect.height() * 0.2),
            ]
            path.moveTo(points[0])
            for point in points[1:]:
                path.lineTo(point)
            path.closeSubpath()
        elif mode == "rectangle":
            path.addRect(rect)
        else:
            path.addRoundedRect(rect, 12, 12)
        return path

    @staticmethod
    def _draw_camera_image(
        painter: QPainter,
        target: QRectF,
        image: QImage,
        fit: str,
        mirror: bool,
        rotation: int = 0,
        flip_vertical: bool = False,
    ) -> None:
        if image.isNull():
            return
        source = image.mirrored(bool(mirror), bool(flip_vertical)) if (mirror or flip_vertical) else image
        normalized_rotation = int(rotation) % 360
        if normalized_rotation:
            source = source.transformed(QTransform().rotate(normalized_rotation), Qt.TransformationMode.SmoothTransformation)
        mode = str(fit or "fit").casefold()
        if mode == "stretch":
            painter.drawImage(target, source)
            return
        aspect = source.width() / max(1, source.height())
        target_aspect = target.width() / max(1.0, target.height())
        if mode == "center":
            if aspect > target_aspect:
                scaled_height = int(target.height())
                scaled_width = max(1, round(scaled_height * aspect))
            else:
                scaled_width = int(target.width())
                scaled_height = max(1, round(scaled_width / aspect))
        else:
            if aspect > target_aspect:
                scaled_width = int(target.width())
                scaled_height = max(1, round(scaled_width / aspect))
            else:
                scaled_height = int(target.height())
                scaled_width = max(1, round(scaled_height * aspect))
        scaled = source.scaled(scaled_width, scaled_height, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        image_rect = QRectF(
            target.center().x() - scaled.width() / 2,
            target.center().y() - scaled.height() / 2,
            scaled.width(),
            scaled.height(),
        )
        painter.drawImage(image_rect, scaled)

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

        display_time_us = self._display_time_us if not self._video_image.isNull() else self.time_us
        screen_element = self._active_asset_element(self._screen_asset_id(), display_time_us, "video")
        screen_active = screen_element is not None
        source_time_us = self._source_time_for_asset(self._screen_asset_id(), display_time_us, "video")
        zoom_elements = [
            item for item in self._timeline_elements(display_time_us, track="zoom")
            if str(item.get("kind", "")).casefold() in {"autozoom", "zoom"}
        ]
        zoom_active = bool(zoom_elements)
        focus_u, focus_v, scale = camera_state_for_cursor_mode(
            project.cameras if zoom_active else [],
            project.cursor,
            source_time_us,
            project.zoom_keyframes if zoom_active else [],
            project.cursor_mode,
        )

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
        if screen_active and not self._video_image.isNull():
            painter.drawImage(content, self._video_image)
        else:
            painter.fillRect(content, QColor("#20242b"))
            painter.setPen(QColor("#b8c1cc"))
            label = "Add a screen recording to the timeline"
            if screen_active:
                label = "Waiting for the recorded screen frame"
            if not self._video_source or self._video_source.startswith("synthetic://"):
                label = "Add or record a screen video to preview it"
            elif screen_active and not self._video_file_available:
                label = "Waiting for the recorded screen file"
            elif screen_active and self._video_error:
                label = f"Preview decoder error: {self._video_error}"
            painter.drawText(content, Qt.AlignmentFlag.AlignCenter, label)
        painter.restore()

        cursor = interpolate_cursor(smooth_cursor(project.cursor), source_time_us) if screen_active else None
        if cursor:
            u, v = cursor
            cursor_style = project.style.get("cursor", {})
            cursor_size = min(2.0, max(0.5, float(cursor_style.get("size", 1.0))))
            cursor_effect = str(cursor_style.get("effect", "none")).casefold()
            if project.cursor_mode.casefold() in {"still", "follow", "cursor-follow"}:
                x = rect.center().x()
                y = rect.center().y()
            else:
                x = rect.left() + u * rect.width()
                y = rect.top() + v * rect.height()
                if scale > 1.0:
                    x = content.left() + u * content.width()
                    y = content.top() + v * content.height()
            painter.setPen(QPen(QColor("#ffffff"), max(1, round(2 * cursor_size))) )
            painter.setBrush(QColor(20, 20, 20, 220))
            painter.drawEllipse(QPointF(x, y), 9 * cursor_size, 9 * cursor_size)
            painter.setPen(QPen(QColor("#2f80ed"), max(1, round(2 * cursor_size))))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(x, y), 15 * cursor_size, 15 * cursor_size)

            click = next(
                (
                    sample
                    for sample in reversed(project.cursor)
                    if sample.time_us <= display_time_us and sample.event in {"click", "double-click", "right-click", "middle-click"}
                ),
                None,
            )
            if click and display_time_us - click.time_us < 280_000 and cursor_effect != "none":
                progress = (display_time_us - click.time_us) / 280_000
                radius = (16 + 28 * (1.0 - progress)) * cursor_size
                color = QColor("#2f80ed") if cursor_effect != "burst" else QColor("#ffb74d")
                painter.setPen(QPen(color, max(2, round(3 * cursor_size))))
                painter.drawEllipse(QPointF(x, y), radius, radius)
                if cursor_effect == "burst":
                    painter.setPen(QPen(QColor("#ffffff"), max(1, round(2 * cursor_size))))
                    painter.drawEllipse(QPointF(x, y), radius * 0.65, radius * 0.65)

        # Webcam is an editor overlay, independent of the source crop. A real
        # native camera sidecar is preferred; the placeholder remains only for
        # projects that request a camera before a successful capture exists.
        webcam = next((item for item in project.overlays if item.get("kind") == "webcam"), None)
        camera_asset_id = str(webcam.get("asset_id", "camera-1")) if webcam else "camera-1"
        camera_element = self._active_asset_element(camera_asset_id, display_time_us, "camera")
        if webcam and camera_element is not None:
            start = int(webcam.get("start_us", 0))
            end = int(webcam.get("end_us", project.duration_us))
            if start <= display_time_us <= end and bool(webcam.get("visible", True)):
                left = rect.left() + float(webcam.get("x", 0.72)) * rect.width()
                top = rect.top() + float(webcam.get("y", 0.66)) * rect.height()
                width = max(48.0, float(webcam.get("width", 0.22)) * rect.width())
                height = max(36.0, float(webcam.get("height", 0.22)) * rect.height())
                frame = str(webcam.get("frame", "rounded"))
                fit = str(webcam.get("fit", "fit"))
                mirror = bool(webcam.get("mirror", False))
                rotation = int(webcam.get("rotation", 0) or 0)
                flip_vertical = bool(webcam.get("flip_vertical", False))
                if frame.casefold() == "circle":
                    side = min(width, height)
                    left += (width - side) / 2
                    top += (height - side) / 2
                    width = height = side
                outer = QRectF(left, top, width, height)
                inner = outer.adjusted(3, 3, -3, -3)
                shape = self._camera_shape_path(outer, frame)
                painter.setPen(QPen(QColor("#0f172a"), 3))
                painter.setBrush(QColor("#26354a"))
                painter.drawPath(shape)
                painter.save()
                painter.setClipPath(self._camera_shape_path(inner, frame))
                if not self._camera_image.isNull():
                    self._draw_camera_image(painter, inner, self._camera_image, fit, mirror, rotation, flip_vertical)
                else:
                    painter.fillRect(inner, QColor("#26354a"))
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor("#3d6d91"))
                    painter.drawEllipse(QPointF(left + width * 0.5, top + height * 0.39), width * 0.12, height * 0.17)
                    painter.setBrush(QColor("#5c9ac2"))
                    painter.drawEllipse(QRectF(left + width * 0.26, top + height * 0.48, width * 0.48, height * 0.4))
                painter.restore()
                painter.setPen(QPen(QColor("#0f172a"), 3))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(shape)
                painter.setPen(QColor("#e6edf5"))
                painter.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
                painter.drawText(QRectF(left + 8, top + 8, width - 16, 16), "WEBCAM")

        painter.setPen(QColor("#aeb8c4"))
        painter.setFont(QFont("Segoe UI", 9))
        painter.drawText(self.rect().adjusted(12, 0, -12, -8), Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight, f"{display_time_us / 1_000_000:.2f}s")

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API name
        if event.button() == Qt.MouseButton.LeftButton:
            rect = self._content_rect()
            if rect.contains(event.position()):
                u = min(1.0, max(0.0, (event.position().x() - rect.left()) / rect.width()))
                v = min(1.0, max(0.0, (event.position().y() - rect.top()) / rect.height()))
                self.clicked.emit(u, v)
        super().mousePressEvent(event)
