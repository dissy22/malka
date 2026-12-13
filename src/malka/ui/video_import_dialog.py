from pathlib import Path
from typing import Any, Dict, List, Optional

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices, QFont, QPixmap
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from malka.config import config
from malka.video import extract_cover, parse_video_name

COL_FILE, COL_TITLE, COL_ARTIST = 0, 1, 2


class VideoImportDialog(QDialog):
    """Tags + import mode for videos dropped on the window."""

    def __init__(self, videos: List[str], library_roots: List[str], parent=None,
                 theme: Optional[str] = None):
        super().__init__(parent)
        self.videos = [str(v) for v in videos]
        self.library_roots = [str(r) for r in library_roots]
        self.setWindowTitle("Import Video to Unsorted tracks")
        self.setModal(True)
        self.resize(760, 520)

        if theme is not None:
            self.theme = theme
        elif hasattr(parent, "theme"):
            self.theme = parent.theme
        else:
            self.theme = getattr(config, "theme", "dark")

        self._include_video = True
        self._preview_cache: Dict[str, QPixmap] = {}
        self._build_ui()
        self.apply_theme(self.theme)
        if self.table.rowCount():
            self.table.setCurrentCell(0, COL_TITLE)
            self._update_preview()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 14)
        layout.setSpacing(10)

        title = QLabel("Import video to Unsorted tracks")
        title.setFont(QFont("Segoe UI", 14, QFont.Weight.Bold))
        layout.addWidget(title)

        hint = QLabel(
            "Only audio is added to the library unless you choose “Audio + video”. "
            "The video is copied unchanged next to the audio file as "
            "<name>-vid.<ext>."
        )
        hint.setWordWrap(True)
        hint.setObjectName("videoHint")
        layout.addWidget(hint)

        body = QHBoxLayout()
        body.setSpacing(14)

        self.cover_label = QLabel()
        self.cover_label.setFixedSize(170, 170)
        self.cover_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cover_label.setObjectName("videoCover")
        body.addWidget(self.cover_label, 0, Qt.AlignmentFlag.AlignTop)

        self.table = QTableWidget(len(self.videos), 3)
        self.table.setHorizontalHeaderLabels(["File", "Title", "Artist"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(COL_FILE, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(COL_TITLE, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(COL_ARTIST, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._update_preview)

        for row, video in enumerate(self.videos):
            artist, title = parse_video_name(video)
            file_item = QTableWidgetItem(Path(video).name)
            file_item.setFlags(file_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            file_item.setToolTip(video)
            self.table.setItem(row, COL_FILE, file_item)
            self.table.setItem(row, COL_TITLE, QTableWidgetItem(title))
            self.table.setItem(row, COL_ARTIST, QTableWidgetItem(artist))
        body.addWidget(self.table, 1)
        layout.addLayout(body)

        dest_row = QHBoxLayout()
        dest_row.addWidget(QLabel("Library:"))
        self.destination_combo = QComboBox()
        for root in self.library_roots:
            self.destination_combo.addItem(root, root)
        dest_row.addWidget(self.destination_combo, 1)
        layout.addLayout(dest_row)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_audio = QPushButton("Import only audio track")
        self.btn_audio.clicked.connect(lambda: self._accept(False))
        self.btn_video = QPushButton("Import audio and video")
        self.btn_video.setDefault(True)
        self.btn_video.clicked.connect(lambda: self._accept(True))
        buttons.addWidget(self.btn_cancel)
        buttons.addWidget(self.btn_audio)
        buttons.addWidget(self.btn_video)
        layout.addLayout(buttons)

    def _update_preview(self):
        row = self.table.currentRow()
        if row < 0 or row >= len(self.videos):
            return
        video = self.videos[row]
        pix = self._preview_cache.get(video)
        if pix is None:
            import shutil
            import tempfile

            tmpdir = Path(tempfile.mkdtemp(prefix="malka_vprev_"))
            tmp = tmpdir / "cover.jpg"
            try:
                extract_cover(video, tmp)
                pix = QPixmap(str(tmp)) if tmp.exists() else QPixmap()
                if not pix.isNull():
                    pix = pix.scaled(170, 170, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                     Qt.TransformationMode.SmoothTransformation)
            finally:
                shutil.rmtree(tmpdir, ignore_errors=True)
            self._preview_cache[video] = pix
        if pix.isNull():
            self.cover_label.setText("🎬")
        else:
            self.cover_label.setPixmap(pix)

    def _accept(self, include_video: bool):
        self._include_video = include_video
        self.accept()

    def include_video(self) -> bool:
        return self._include_video

    def destination_library(self) -> str:
        return self.destination_combo.currentData() or (self.library_roots[0] if self.library_roots else "")

    def edited_videos(self) -> List[Dict[str, str]]:
        rows = []
        for row, video in enumerate(self.videos):
            title_item = self.table.item(row, COL_TITLE)
            artist_item = self.table.item(row, COL_ARTIST)
            title = (title_item.text() if title_item else "").strip() or Path(video).stem
            artist = (artist_item.text() if artist_item else "").strip()
            rows.append({"path": video, "title": title, "artist": artist})
        return rows

    def apply_theme(self, theme: str):
        is_light = theme == "light"
        bg = "#ffffff" if is_light else "#0d1117"
        text = "#1f2328" if is_light else "#e6edf3"
        muted = "#57606a" if is_light else "#8b949e"
        border = "#d0d7de" if is_light else "#30363d"
        self.setStyleSheet(f"""
            QDialog {{ background-color: {bg}; }}
            QLabel {{ color: {text}; }}
            QLabel#videoHint {{ color: {muted}; font-size: 11px; }}
            QLabel#videoCover {{ background-color: {bg}; border: 1px solid {border}; border-radius: 8px; }}
            QTableWidget {{
                background-color: {bg}; color: {text};
                border: 1px solid {border}; border-radius: 8px;
                gridline-color: {border};
            }}
            QHeaderView::section {{
                background-color: {'#f6f8fa' if is_light else '#161b22'};
                color: {muted}; border: none; border-bottom: 1px solid {border}; padding: 6px;
            }}
            QPushButton {{
                background-color: transparent; color: {text};
                border: 1px solid {border}; border-radius: 6px; padding: 8px 16px;
            }}
            QPushButton:hover {{ background-color: rgba(127,127,127,0.12); }}
            QComboBox {{
                background-color: {bg}; color: {text};
                border: 1px solid {border}; border-radius: 6px; padding: 6px 8px;
            }}
        """)
