from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import QPointF, QRectF, QTimer, Qt, Signal, QUrl
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

try:  # QtMultimedia is optional in headless/test environments.
    from PySide6.QtMultimedia import QMediaPlayer, QVideoSink
except ImportError:  # pragma: no cover - depends on the installed Qt bundle
    QMediaPlayer = None
    QVideoSink = None

from .models import Project
from .motion import camera_state_for_cursor_mode, interpolate_cursor, smooth_cursor
from .layers import normalize_element


class PreviewWidget(QWidget):
    """Lightweight preview canvas for the shared project/render model.

    When a recorded screen file is available, Qt's native media backend supplies
    decoded frames. The same camera and cursor math is then applied to that
    image. Projects without media display a clear empty-state instead of a
    synthetic desktop that could be mistaken for the recording.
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
        self._pause_video_after_frame = False
        self._pause_camera_after_frame = False
        self._requested_source_time_us = 0
        self._seek_retry_issued = False
        self._media_ready_seek_done = False
        self._video_error = ""
        self._player = QMediaPlayer(self) if QMediaPlayer is not None else None
        self._sink = QVideoSink(self) if QVideoSink is not None else None
        self._camera_player = QMediaPlayer(self) if QMediaPlayer is not None else None
        self._camera_sink = QVideoSink(self) if QVideoSink is not None else None
        if self._player is not None and self._sink is not None:
            self._player.setVideoSink(self._sink)
            self._sink.videoFrameChanged.connect(self._on_video_frame)
            self._player.errorOccurred.connect(self._on_video_error)
            self._player.mediaStatusChanged.connect(self._on_video_media_status)
            self._player.pause()
        if self._camera_player is not None and self._camera_sink is not None:
            self._camera_player.setVideoSink(self._camera_sink)
            self._camera_sink.videoFrameChanged.connect(self._on_camera_frame)
            self._camera_player.pause()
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
        source_is_file = bool(source) and not source.startswith("synthetic://")
        source_file_available = bool(source_is_file and Path(source).is_file())
        # A capture registers its eventual output path before recording starts.
        # Reload when that same path becomes a real file after stop; otherwise
        # QMediaPlayer keeps the initial "Could not open file" state forever.
        reload_video = (
            source != self._video_source
            or (source_file_available and not self._video_file_available)
            or (source_file_available and bool(self._video_error))
        )
        if reload_video:
            self._video_source = source
            self._video_file_available = source_file_available
            self._video_image = QImage()
            self._video_error = ""
            self._media_ready_seek_done = False
            self._seek_retry_issued = False
            if self._player is not None:
                if source_is_file and source_file_available:
                    self._player.stop()
                    self._player.setSource(QUrl.fromLocalFile(str(Path(source).resolve())))
                    self._pause_video_after_frame = True
                    self._player.play()
                else:
                    self._player.setSource(QUrl())
                    self._player.pause()
        elif source == self._video_source:
            self._video_file_available = source_file_available
        camera_is_file = bool(camera_source) and not camera_source.startswith(("synthetic://", "native://"))
        camera_file_available = bool(camera_is_file and Path(camera_source).is_file())
        reload_camera = (
            camera_source != self._camera_source
            or (camera_file_available and not self._camera_file_available)
        )
        if reload_camera:
            self._camera_source = camera_source
            self._camera_file_available = camera_file_available
            self._camera_image = QImage()
            if self._camera_player is not None:
                if camera_is_file and camera_file_available:
                    self._camera_player.stop()
                    self._camera_player.setSource(QUrl.fromLocalFile(str(Path(camera_source).resolve())))
                    self._pause_camera_after_frame = True
                    self._camera_player.play()
                else:
                    self._camera_player.setSource(QUrl())
                    self._camera_player.pause()
        elif camera_source == self._camera_source:
            self._camera_file_available = camera_file_available
        if source_file_available:
            QTimer.singleShot(0, lambda: self.set_time(self.time_us))
        self.update()

    def _seek_video_to_requested_time(self) -> None:
        if self._player is None or not self._video_file_available or not self._video_source:
            return
        if self._active_asset_element(self._screen_asset_id(), self._requested_time_us, "video") is None:
            self._player.pause()
            return
        self._requested_source_time_us = self._source_time_for_asset(
            self._screen_asset_id(), self._requested_time_us, "video"
        )
        self._pause_video_after_frame = True
        if self._player.mediaStatus() in {
            QMediaPlayer.MediaStatus.LoadedMedia,
            QMediaPlayer.MediaStatus.BufferingMedia,
            QMediaPlayer.MediaStatus.BufferedMedia,
        }:
            self._player.setPosition(self._requested_source_time_us // 1000)
            self._seek_retry_issued = True
        self._player.play()

    def _on_video_media_status(self, status) -> None:
        # setPosition() issued immediately after setSource() can be ignored by
        # the backend until metadata is loaded. Retry once Qt has a usable
        # media stream instead of freezing the first decoded frame at 0.1 s.
        if (
            self._player is not None
            and status == QMediaPlayer.MediaStatus.LoadedMedia
            and not self._media_ready_seek_done
        ):
            self._media_ready_seek_done = True
            QTimer.singleShot(0, self._seek_video_to_requested_time)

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
        previous_time_us = self.time_us
        self.time_us = max(0, int(time_us))
        self._requested_time_us = self.time_us
        if self.time_us != previous_time_us:
            self._seek_retry_issued = False
        # Keep the requested timeline position for empty/unloaded media. Once
        # native Qt decoding supplies a frame, _on_video_frame replaces it
        # with that frame's presentation timestamp so cursor and pixels use
        # the same clock.
        if self._video_image.isNull():
            self._display_time_us = self.time_us
        screen_element = self._active_asset_element(self._screen_asset_id(), self.time_us, "video")
        if self._player is not None and screen_element is not None and self._video_file_available and self._video_source and not self._video_source.startswith("synthetic://"):
            self._seek_video_to_requested_time()
        camera_asset_id = str(next((item.get("asset_id", "camera-1") for item in self.project.overlays if item.get("kind") == "webcam"), "camera-1")) if self.project else "camera-1"
        camera_element = self._active_asset_element(camera_asset_id, self.time_us, "camera")
        if self._camera_player is not None and camera_element is not None and self._camera_file_available and self._camera_source and not self._camera_source.startswith(("synthetic://", "native://")):
            self._pause_camera_after_frame = True
            self._camera_player.setPosition(self._source_time_for_asset(camera_asset_id, self.time_us, "camera") // 1000)
            self._camera_player.play()
        if screen_element is None and self._player is not None:
            self._player.pause()
        if camera_element is None and self._camera_player is not None:
            self._camera_player.pause()
        self.update()

    def _on_video_frame(self, frame) -> None:
        try:
            image = frame.toImage()
        except (AttributeError, RuntimeError):
            return
        if not image.isNull():
            self._video_image = image
            frame_time = -1
            try:
                frame_time = int(frame.startTime())
            except (AttributeError, RuntimeError, TypeError, ValueError):
                pass
            if (
                frame_time >= 0
                and self._requested_source_time_us > 50_000
                and abs(frame_time - self._requested_source_time_us) > 66_000
                and self._player is not None
            ):
                # The backend returned a stale/initial frame before applying
                # the seek. Keep decoding toward the requested source time;
                # pausing here would permanently desynchronize the cursor.
                if not self._seek_retry_issued:
                    self._player.setPosition(self._requested_source_time_us // 1000)
                    self._seek_retry_issued = True
                self._player.play()
                return
            if frame_time >= 0:
                self._display_time_us = self._timeline_time_for_source(frame_time)
            elif self._player is not None:
                self._display_time_us = self._timeline_time_for_source(max(0, int(self._player.position()) * 1000))
            if self._pause_video_after_frame and self._player is not None:
                self._player.pause()
                self._pause_video_after_frame = False
            self.update()

    def _on_video_error(self, error) -> None:
        if self._player is not None:
            detail = self._player.errorString() or str(error)
            self._video_error = f"{detail} ({self._video_source})"
            self.update()

    def _on_camera_frame(self, frame) -> None:
        try:
            image = frame.toImage()
        except (AttributeError, RuntimeError):
            return
        if not image.isNull():
            self._camera_image = image
            if self._pause_camera_after_frame and self._camera_player is not None:
                self._camera_player.pause()
                self._pause_camera_after_frame = False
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
            path.addEllipse(rect)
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
    def _draw_camera_image(painter: QPainter, target: QRectF, image: QImage, fit: str, mirror: bool) -> None:
        if image.isNull():
            return
        source = image.mirrored(True, False) if mirror else image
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
                outer = QRectF(left, top, width, height)
                inner = outer.adjusted(3, 3, -3, -3)
                shape = self._camera_shape_path(outer, frame)
                painter.setPen(QPen(QColor("#0f172a"), 3))
                painter.setBrush(QColor("#26354a"))
                painter.drawPath(shape)
                painter.save()
                painter.setClipPath(self._camera_shape_path(inner, frame))
                if not self._camera_image.isNull():
                    self._draw_camera_image(painter, inner, self._camera_image, fit, mirror)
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
