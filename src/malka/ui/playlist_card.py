from pathlib import Path
from typing import Any, Dict, Optional

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont, QPixmap
from PyQt6.QtWidgets import QFrame, QLabel, QMenu, QVBoxLayout

from malka.ui.image_utils import (
    create_square_placeholder,
    get_cached_square_pixmap,
    request_async_square_pixmap,
)


class PlaylistCard(QFrame):
    clicked = pyqtSignal(dict)
    delete_requested = pyqtSignal(dict)
    cover_requested = pyqtSignal(dict)
    rename_requested = pyqtSignal(dict)

    def __init__(self, playlist: Optional[Dict[str, Any]] = None, parent=None, theme: str = "dark", is_new: bool = False):
        super().__init__(parent)
        self.playlist = playlist or {}
        self.theme = theme
        self.is_new = is_new
        self.setObjectName("playlistCard")
        self.setFixedSize(170, 230)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 8)
        layout.setSpacing(6)

        self.cover_label = QLabel(self)
        self.cover_label.setFixedSize(170, 170)
        self.cover_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.cover_label)

        self.name_label = QLabel()
        self.name_label.setContentsMargins(8, 0, 8, 0)
        self.name_label.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        self.name_label.setFixedWidth(170)
        self.name_label.setWordWrap(False)
        layout.addWidget(self.name_label)

        self.info_label = QLabel()
        self.info_label.setContentsMargins(8, 0, 8, 0)
        self.info_label.setFont(QFont("Segoe UI", 8))
        self.info_label.setFixedWidth(170)
        layout.addWidget(self.info_label)

        if is_new:
            self.name_label.setText("New playlist")
            self.info_label.setText("Create a playlist")
            self.cover_label.setText("＋")
        else:
            self._update_content()

    def _update_content(self):
        if self.is_new:
            self.name_label.setText("New playlist")
            self.info_label.setText("Create a playlist")
            self.cover_label.setText("＋")
            return
        name = self.playlist.get("name", "Playlist")
        self.name_label.setText(name)
        self.name_label.setToolTip(name)
        count = int(self.playlist.get("track_count") or 0)
        self.info_label.setText(f"{count} {'track' if count == 1 else 'tracks'}")
        self._load_cover()

    def _load_cover(self):
        cover = self.playlist.get("cover_path") or ""
        if cover and Path(cover).exists():
            pix = get_cached_square_pixmap(cover, size=170, radius_top=8)
            if pix is not None and not pix.isNull():
                self.cover_label.setPixmap(pix)
                return
            self.cover_label.setPixmap(self._placeholder())
            request_async_square_pixmap(
                cover, size=170, radius_top=8, callback=self._on_cover_loaded
            )
            return
        self.cover_label.setPixmap(self._placeholder())

    def _placeholder(self) -> QPixmap:
        return create_square_placeholder(
            size=170,
            text_or_icon="🎵",
            radius_top=8,
            bg_color="#1f242c" if self.theme != "light" else "#eaeef2",
            fg_color="#8b949e" if self.theme != "light" else "#57606a",
        )

    def _on_cover_loaded(self, path: str, pixmap: QPixmap):
        if self.playlist.get("cover_path") == path and not pixmap.isNull():
            self.cover_label.setPixmap(pixmap)

    def update_data(self, playlist: Dict[str, Any]):
        self.playlist = playlist
        self._update_content()

    def apply_theme(self, theme: str):
        self.theme = theme
        is_light = theme == "light"
        self.setStyleSheet(f"""
            QFrame#playlistCard {{ background: transparent; border: none; border-radius: 8px; }}
            QFrame#playlistCard:hover {{ background-color: {'rgba(0,0,0,0.06)' if is_light else 'rgba(255,255,255,0.05)'}; }}
        """)
        text = "#1f2328" if is_light else "#e6edf3"
        muted = "#656d76" if is_light else "#8b949e"
        self.name_label.setStyleSheet(f"color: {text}; background: transparent; border: none;")
        self.info_label.setStyleSheet(f"color: {muted}; background: transparent; border: none;")
        if self.is_new:
            self.cover_label.setStyleSheet(
                f"color: {muted}; font-size: 44pt; background: transparent;"
                f" border: 2px dashed {muted}; border-radius: 10px;"
            )
        self._update_content()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.playlist)
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event):
        if self.is_new:
            self.clicked.emit(self.playlist)
            return
        menu = QMenu(self)
        is_light = self.theme == "light"
        menu.setStyleSheet(
            "QMenu { background:#ffffff; color:#1f2328; border:1px solid #d0d7de; padding:4px; }"
            "QMenu::item { padding:6px 18px; }"
            if is_light
            else "QMenu { background:#1a1e24; color:#e6edf3; border:1px solid #30363d; padding:4px; }"
            "QMenu::item { padding:6px 18px; }"
        )
        cover = menu.addAction("Change cover…")
        rename = menu.addAction("Rename playlist…")
        menu.addSeparator()
        delete = menu.addAction("Delete playlist")
        chosen = menu.exec(event.globalPos())
        if chosen is cover:
            self.cover_requested.emit(self.playlist)
        elif chosen is rename:
            self.rename_requested.emit(self.playlist)
        elif chosen is delete:
            self.delete_requested.emit(self.playlist)
