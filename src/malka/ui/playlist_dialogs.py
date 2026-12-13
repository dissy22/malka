from pathlib import Path
from typing import Any, Dict, List, Optional

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QFont, QIcon, QPixmap
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from malka.config import config
from malka.library import LibraryManager
from malka.ui.image_utils import create_square_placeholder, get_cached_square_pixmap


def _playlist_icon(playlist: Dict[str, Any], theme: str, size: int = 40) -> QIcon:
    cover = playlist.get("cover_path") or ""
    if cover and Path(cover).exists():
        pix = get_cached_square_pixmap(cover, size=size, radius_top=4)
        if pix is not None and not pix.isNull():
            return QIcon(pix)
    return QIcon(
        create_square_placeholder(
            size=size,
            text_or_icon="🎵",
            radius_top=4,
            bg_color="#1f242c" if theme != "light" else "#eaeef2",
            fg_color="#8b949e" if theme != "light" else "#57606a",
        )
    )


class PlaylistChooserDialog(QDialog):
    """Pick (or create) a playlist before adding tracks to it."""

    def __init__(self, manager: LibraryManager, parent=None, theme: Optional[str] = None):
        super().__init__(parent)
        self.manager = manager
        self.setWindowTitle("Add to Playlist")
        self.setModal(True)
        self.resize(460, 420)

        if theme is not None:
            self.theme = theme
        elif hasattr(parent, "theme"):
            self.theme = parent.theme
        else:
            self.theme = getattr(config, "theme", "dark")

        self._build_ui()
        self._reload()
        self.apply_theme(self.theme)

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)

        title = QLabel("Add to playlist")
        title.setFont(QFont("Segoe UI", 13, QFont.Weight.Bold))
        layout.addWidget(title)

        self.list = QListWidget()
        self.list.setIconSize(QSize(40, 40))
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.itemDoubleClicked.connect(lambda _item: self.accept())
        layout.addWidget(self.list, 1)

        row = QHBoxLayout()
        self.btn_new = QPushButton("New playlist…")
        self.btn_new.clicked.connect(self._on_new_playlist)
        row.addWidget(self.btn_new)
        row.addStretch(1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_ok)
        buttons.rejected.connect(self.reject)
        row.addWidget(buttons)
        layout.addLayout(row)

    def _reload(self, select_uid: Optional[str] = None):
        self.list.clear()
        for playlist in self.manager.get_playlists():
            item = QListWidgetItem(_playlist_icon(playlist, self.theme), playlist["name"])
            item.setData(Qt.ItemDataRole.UserRole, playlist["uid"])
            self.list.addItem(item)
            if select_uid and playlist["uid"] == select_uid:
                self.list.setCurrentItem(item)
        if self.list.count() and self.list.currentRow() < 0:
            self.list.setCurrentRow(0)

    def _on_new_playlist(self):
        name, ok = QInputDialog.getText(self, "New Playlist", "Playlist name:")
        if not ok or not name.strip():
            return
        playlist = self.manager.create_playlist(name.strip())
        if playlist:
            self._reload(select_uid=playlist["uid"])

    def _on_ok(self):
        if self.selected_uid():
            self.accept()

    def selected_uid(self) -> Optional[str]:
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def apply_theme(self, theme: str):
        self.theme = theme
        is_light = theme == "light"
        bg = "#ffffff" if is_light else "#0d1117"
        text = "#1f2328" if is_light else "#e6edf3"
        muted = "#57606a" if is_light else "#8b949e"
        border = "#d0d7de" if is_light else "#30363d"
        self.setStyleSheet(f"""
            QDialog {{ background-color: {bg}; }}
            QLabel {{ color: {text}; }}
            QListWidget {{
                background-color: {bg}; color: {text};
                border: 1px solid {border}; border-radius: 8px; padding: 4px;
            }}
            QListWidget::item {{ padding: 6px; border-radius: 6px; }}
            QListWidget::item:selected {{ background-color: {'#ddf4ff' if is_light else '#1c2430'}; color: {text}; }}
            QPushButton {{
                background-color: transparent; color: {text};
                border: 1px solid {border}; border-radius: 6px; padding: 7px 16px;
            }}
            QPushButton:hover {{ background-color: rgba(127,127,127,0.12); }}
        """)


class PlaylistTracksDialog(QDialog):
    """Shows the contents of one playlist and lets the user play/remove tracks."""

    def __init__(self, manager: LibraryManager, playlist: Dict[str, Any], parent=None,
                 theme: Optional[str] = None, play_callback=None):
        super().__init__(parent)
        self.manager = manager
        self.playlist = dict(playlist)
        self._play_callback = play_callback
        self.setWindowTitle(f"Playlist — {playlist.get('name', '')}")
        self.setModal(False)
        self.resize(620, 520)

        if theme is not None:
            self.theme = theme
        elif hasattr(parent, "theme"):
            self.theme = parent.theme
        else:
            self.theme = getattr(config, "theme", "dark")

        self.tracks: List[Dict[str, Any]] = []
        self._build_ui()
        self._reload()
        self.apply_theme(self.theme)

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)

        header = QHBoxLayout()
        self.cover_label = QLabel()
        self.cover_label.setFixedSize(64, 64)
        header.addWidget(self.cover_label)

        title_box = QVBoxLayout()
        self.name_label = QLabel(self.playlist.get("name", "Playlist"))
        self.name_label.setFont(QFont("Segoe UI", 14, QFont.Weight.Bold))
        title_box.addWidget(self.name_label)
        self.info_label = QLabel("")
        title_box.addWidget(self.info_label)
        header.addLayout(title_box, 1)

        self.btn_play = QPushButton("▶  Play")
        self.btn_play.clicked.connect(self._play_all)
        header.addWidget(self.btn_play)
        layout.addLayout(header)

        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.itemDoubleClicked.connect(self._play_selected)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._on_context_menu)
        layout.addWidget(self.list, 1)

        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(close)
        layout.addLayout(row)

    def _reload(self):
        self.tracks = self.manager.get_playlist_tracks(self.playlist["uid"])
        self.list.clear()
        for index, track in enumerate(self.tracks):
            title = track.get("title") or Path(track.get("file_path", "")).name
            artist = track.get("artist") or ""
            label = f"{title}" + (f"  —  {artist}" if artist else "")
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, index)
            if not Path(track.get("file_path", "")).exists():
                item.setForeground(Qt.GlobalColor.gray)
                item.setToolTip("File is missing or the library is not mounted")
            self.list.addItem(item)
        count = len(self.tracks)
        self.info_label.setText(f"{count} {'track' if count == 1 else 'tracks'}")
        self._update_cover()

    def _update_cover(self):
        cover = self.playlist.get("cover_path") or ""
        if cover and Path(cover).exists():
            pix = get_cached_square_pixmap(cover, size=64, radius_top=6)
            if pix is not None and not pix.isNull():
                self.cover_label.setPixmap(pix)
                return
        self.cover_label.setPixmap(
            create_square_placeholder(
                size=64,
                text_or_icon="🎵",
                radius_top=6,
                bg_color="#1f242c" if self.theme != "light" else "#eaeef2",
                fg_color="#8b949e" if self.theme != "light" else "#57606a",
            )
        )

    def _play_all(self):
        if self.tracks and self._play_callback:
            self._play_callback(self.playlist, self.tracks, 0)

    def _play_selected(self, item=None):
        item = item or self.list.currentItem()
        if not item or not self._play_callback:
            return
        index = int(item.data(Qt.ItemDataRole.UserRole))
        self._play_callback(self.playlist, self.tracks, index)

    def _on_context_menu(self, pos):
        item = self.list.itemAt(pos)
        if not item:
            return
        from PyQt6.QtWidgets import QMenu

        menu = QMenu(self)
        play = menu.addAction("Play")
        menu.addSeparator()
        remove = menu.addAction("Remove from playlist")
        chosen = menu.exec(self.list.viewport().mapToGlobal(pos))
        if chosen is play:
            self._play_selected(item)
        elif chosen is remove:
            index = int(item.data(Qt.ItemDataRole.UserRole))
            if 0 <= index < len(self.tracks):
                self.manager.remove_playlist_track(self.playlist["uid"], index)
                self._reload()

    def apply_theme(self, theme: str):
        self.theme = theme
        is_light = theme == "light"
        bg = "#ffffff" if is_light else "#0d1117"
        text = "#1f2328" if is_light else "#e6edf3"
        muted = "#57606a" if is_light else "#8b949e"
        border = "#d0d7de" if is_light else "#30363d"
        self.setStyleSheet(f"""
            QDialog {{ background-color: {bg}; }}
            QLabel {{ color: {text}; }}
            QListWidget {{
                background-color: {bg}; color: {text};
                border: 1px solid {border}; border-radius: 8px; padding: 4px;
            }}
            QListWidget::item {{ padding: 6px; }}
            QListWidget::item:selected {{ background-color: {'#ddf4ff' if is_light else '#1c2430'}; color: {text}; }}
            QPushButton {{
                background-color: transparent; color: {text};
                border: 1px solid {border}; border-radius: 6px; padding: 7px 16px;
            }}
            QPushButton:hover {{ background-color: rgba(127,127,127,0.12); }}
        """)
