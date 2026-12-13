from pathlib import Path
from typing import Optional, Tuple

from PyQt6.QtCore import QEvent, Qt, QTimer, QUrl
from PyQt6.QtGui import QFont, QPixmap
from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from malka.config import config


def _fmt(ms: int) -> str:
    ms = max(0, int(ms))
    total = ms // 1000
    hours, rem = divmod(total, 3600)
    minutes, seconds = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


class VideoPlayerWindow(QDialog):
    """Plays the -vid counterpart of the current track, synced to the audio position."""

    def __init__(self, video_path: str, start_ms: int = 0, parent=None,
                 theme: Optional[str] = None, volume: int = 100):
        super().__init__(parent)
        self.setWindowTitle(f"Video — {Path(video_path).name}")
        self.resize(960, 640)
        self.setMinimumSize(560, 380)
        # QDialog needs the Window type on X11 for showFullScreen() to resize.
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowCloseButtonHint
            | Qt.WindowType.WindowMinMaxButtonsHint
        )
        self._video_path = str(video_path)
        self._start_ms = max(0, int(start_ms))
        self._final_state = "playing"
        self._final_position = self._start_ms
        self._seeking = False
        self._stopped = False
        self._closed = False
        self._closing = False
        self._is_fullscreen = False
        self._start_done = False

        if theme is not None:
            self.theme = theme
        elif hasattr(parent, "theme"):
            self.theme = parent.theme
        else:
            self.theme = getattr(config, "theme", "dark")

        self._build_ui()
        self.apply_theme(self.theme)
        self._load(volume)
        self._started = False

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Software video rendering: QVideoWidget requires a working OpenGL/GLX
        # context, which is not available in every AppImage environment.
        self.video_label = QLabel()
        self.video_label.setMinimumHeight(280)
        self.video_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.video_label.setStyleSheet("background-color: #000000;")
        self.video_label.installEventFilter(self)
        layout.addWidget(self.video_label, 1)

        controls = QWidget()
        controls.setObjectName("videoControls")
        controls_layout = QVBoxLayout(controls)
        controls_layout.setContentsMargins(12, 8, 12, 10)
        controls_layout.setSpacing(6)

        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 0)
        self.slider.sliderPressed.connect(self._on_slider_pressed)
        self.slider.sliderReleased.connect(self._on_slider_released)
        self.slider.sliderMoved.connect(self._on_slider_moved)
        controls_layout.addWidget(self.slider)

        row = QHBoxLayout()
        row.setSpacing(8)

        self.btn_play = QPushButton("Pause")
        self.btn_play.setFixedWidth(84)
        self.btn_play.clicked.connect(self._toggle_play)
        row.addWidget(self.btn_play)

        self.btn_stop = QPushButton("Stop")
        self.btn_stop.setFixedWidth(64)
        self.btn_stop.clicked.connect(self._stop)
        row.addWidget(self.btn_stop)

        self.btn_fullscreen = QPushButton("⛶")
        self.btn_fullscreen.setFixedWidth(40)
        self.btn_fullscreen.setToolTip("Fullscreen (F11 / double-click)")
        self.btn_fullscreen.clicked.connect(self.toggle_fullscreen)
        row.addWidget(self.btn_fullscreen)

        self.time_label = QLabel("00:00 / 00:00")
        self.time_label.setFont(QFont("Segoe UI", 9))
        row.addWidget(self.time_label)

        row.addStretch(1)

        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setFixedWidth(120)
        self.volume_slider.setValue(100)
        self.volume_slider.valueChanged.connect(self._on_volume)
        row.addWidget(QLabel("🔊"))
        row.addWidget(self.volume_slider)

        controls_layout.addLayout(row)
        layout.addWidget(controls)

        self.player = QMediaPlayer(self)
        self.audio_output = QAudioOutput(self)
        self.player.setAudioOutput(self.audio_output)
        self.video_sink = QVideoSink(self)
        self.player.setVideoSink(self.video_sink)
        self.video_sink.videoFrameChanged.connect(self._on_video_frame)
        self.player.positionChanged.connect(self._on_position)
        self.player.durationChanged.connect(self._on_duration)
        self.player.playbackStateChanged.connect(self._on_state)
        self.player.errorOccurred.connect(self._on_error)
        self.player.mediaStatusChanged.connect(self._on_media_status)

    def _on_video_frame(self, frame):
        try:
            if not frame.isValid():
                return
            image = frame.toImage()
            if image.isNull():
                return
            label_size = self.video_label.size()
            if label_size.width() <= 0 or label_size.height() <= 0:
                return
            pixmap = QPixmap.fromImage(image).scaled(
                label_size,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.video_label.setPixmap(pixmap)
        except Exception:
            pass

    def eventFilter(self, obj, event):
        if obj is self.video_label and event.type() == QEvent.Type.MouseButtonDblClick:
            self.toggle_fullscreen()
            return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_F11:
            self.toggle_fullscreen()
        elif event.key() == Qt.Key.Key_Escape:
            if self._is_fullscreen:
                self._is_fullscreen = False
                self.showNormal()
                self.btn_fullscreen.setText("⛶")
            else:
                self.close()
        elif event.key() == Qt.Key.Key_Space:
            self._toggle_play()
        else:
            super().keyPressEvent(event)

    def toggle_fullscreen(self):
        self._is_fullscreen = not self._is_fullscreen
        if self._is_fullscreen:
            self.showFullScreen()
            self.btn_fullscreen.setText("🗗")
        else:
            self.showNormal()
            self.btn_fullscreen.setText("⛶")

    def _load(self, volume: int):
        self.audio_output.setVolume(max(0.0, min(1.0, volume / 100.0)))
        self.volume_slider.setValue(max(0, min(100, int(volume))))
        self.player.setSource(QUrl.fromLocalFile(self._video_path))
        # Position is applied only after the media is loaded; setting it before
        # load is ignored by the FFmpeg backend and playback would start at 0.
        self.slider.setValue(0)
        self._final_state = "playing"
        self._final_position = self._start_ms
        QTimer.singleShot(1200, self._start_from_audio_position)

    def _on_media_status(self, status):
        if status in (
            QMediaPlayer.MediaStatus.LoadedMedia,
            QMediaPlayer.MediaStatus.BufferedMedia,
        ):
            self._start_from_audio_position()

    def _start_from_audio_position(self):
        if self._start_done or self._closed:
            return
        self._start_done = True
        duration = self.player.duration()
        position = self._start_ms
        if duration > 0:
            position = min(position, max(0, duration - 1000))
        self.player.setPosition(max(0, position))
        self.player.play()

    # ------------------------------------------------------------------
    def showEvent(self, event):
        super().showEvent(event)
        self._started = True

    def _toggle_play(self):
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            self._stopped = False
            self.player.play()

    def _stop(self):
        self._stopped = True
        self.player.stop()
        self.slider.setValue(0)
        self.time_label.setText("00:00 / " + _fmt(self.player.duration()))
        self.btn_play.setText("Play")
        self._final_state = "stopped"
        self._final_position = 0

    def _on_slider_pressed(self):
        self._seeking = True

    def _on_slider_released(self):
        self._seeking = False
        self.player.setPosition(self.slider.value())
        self._final_position = self.slider.value()

    def _on_slider_moved(self, value: int):
        self.time_label.setText(f"{_fmt(value)} / {_fmt(self.player.duration())}")

    def _on_volume(self, value: int):
        self.audio_output.setVolume(max(0.0, min(1.0, value / 100.0)))

    def _on_position(self, position: int):
        if self._closed or self._stopped:
            return
        if not self._seeking:
            self.slider.setValue(position)
        self.time_label.setText(f"{_fmt(position)} / {_fmt(self.player.duration())}")
        self._final_position = position

    def _on_duration(self, duration: int):
        self.slider.setRange(0, max(0, duration))
        self.time_label.setText(f"{_fmt(self.player.position())} / {_fmt(duration)}")

    def _on_state(self, state):
        if state == QMediaPlayer.PlaybackState.PlayingState:
            self.btn_play.setText("Pause")
            if self._final_state != "stopped":
                self._final_state = "playing"
        elif state == QMediaPlayer.PlaybackState.PausedState:
            self.btn_play.setText("Play")
            if self._final_state != "stopped":
                self._final_state = "paused"
        else:
            self.btn_play.setText("Play")
            if self._stopped:
                self._final_state = "stopped"
            elif not self._closing:
                self._final_state = "paused"

    def _on_error(self, error, message: str = ""):
        self.time_label.setText(f"Playback error: {message or error}")

    # ------------------------------------------------------------------
    def playback_state(self) -> Tuple[str, int]:
        if not self._closed:
            self._final_position = int(self.player.position())
        if self._final_state == "stopped":
            return "stopped", 0
        return self._final_state, max(0, self._final_position)

    def closeEvent(self, event):
        if not self._closed:
            self._final_position = int(self.player.position())
            self._closed = True
            self._closing = True
            self.player.stop()
        super().closeEvent(event)

    def apply_theme(self, theme: str):
        is_light = theme == "light"
        bg = "#000000" if not is_light else "#111111"
        controls = "#161b22" if not is_light else "#f6f8fa"
        text = "#e6edf3" if not is_light else "#1f2328"
        self.setStyleSheet(f"""
            QDialog {{ background-color: {bg}; }}
            QWidget#videoControls {{ background-color: {controls}; }}
            QLabel {{ background-color: transparent; color: {text}; }}
            QPushButton {{
                background-color: transparent; color: {text};
                border: 1px solid #30363d; border-radius: 6px; padding: 6px 12px;
            }}
            QPushButton:hover {{ background-color: rgba(127,127,127,0.18); }}
            QSlider::groove:horizontal {{ height: 4px; background: #30363d; border-radius: 2px; }}
            QSlider::handle:horizontal {{
                width: 12px; margin: -5px 0; border-radius: 6px;
                background: #58a6ff;
            }}
        """)
