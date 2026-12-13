from typing import Optional

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
)

from malka.config import config

MODE_UNSORTED = "unsorted"
MODE_ALBUM = "album"


class _ModeCard(QFrame):
    clicked = pyqtSignal(str)

    def __init__(self, mode: str, icon: str, title: str, subtitle: str, parent=None, theme: str = "dark"):
        super().__init__(parent)
        self.mode = mode
        self.theme = theme
        self.setObjectName("modeCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumSize(360, 260)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 28, 28, 28)
        layout.setSpacing(12)
        layout.addStretch(1)

        icon_label = QLabel(icon)
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_label.setFont(QFont("Segoe UI Emoji", 44))
        icon_label.setStyleSheet("background: transparent; border: none;")
        layout.addWidget(icon_label)

        self.title_label = QLabel(title)
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_label.setFont(QFont("Segoe UI", 13, QFont.Weight.DemiBold))
        self.title_label.setWordWrap(True)
        layout.addWidget(self.title_label)

        self.subtitle_label = QLabel(subtitle)
        self.subtitle_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.subtitle_label.setWordWrap(True)
        layout.addWidget(self.subtitle_label)
        layout.addStretch(1)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.mode)
        super().mouseReleaseEvent(event)


class ImportModeDialog(QDialog):
    """First step of a drag-and-drop import: loose tracks vs. a real album."""

    def __init__(self, folder_name: str = "", parent=None, theme: Optional[str] = None):
        super().__init__(parent)
        self.chosen_mode: Optional[str] = None
        self.setWindowTitle("Import Music")
        self.setModal(True)
        self.setFixedSize(860, 430)

        if theme is not None:
            self.theme = theme
        elif hasattr(parent, "theme"):
            self.theme = parent.theme
        else:
            self.theme = getattr(config, "theme", "dark")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(14)

        title = QLabel("Import Music")
        title.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
        title.setObjectName("modeTitle")
        layout.addWidget(title)

        subtitle = QLabel(
            f"How should “{folder_name}” be added to the library?" if folder_name
            else "How should these files be added to the library?"
        )
        subtitle.setObjectName("modeSubtitle")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        cards = QHBoxLayout()
        cards.setSpacing(16)

        self.unsorted_card = _ModeCard(
            MODE_UNSORTED,
            "🎵",
            "Import to Unsorted tracks",
            "For loose singles and downloads.\nAlbum and album artist are fixed; "
            "track numbers continue automatically.",
            theme=self.theme,
        )
        self.album_card = _ModeCard(
            MODE_ALBUM,
            "💿",
            "Import as an Album",
            "Regular album import: full metadata and the usual quality "
            "and destination options.",
            theme=self.theme,
        )
        self.unsorted_card.clicked.connect(self._choose)
        self.album_card.clicked.connect(self._choose)
        cards.addWidget(self.unsorted_card, 1)
        cards.addWidget(self.album_card, 1)
        layout.addLayout(cards)

        self.apply_theme(self.theme)

    def _choose(self, mode: str):
        self.chosen_mode = mode
        self.accept()

    def apply_theme(self, theme: str):
        self.theme = theme
        is_light = theme == "light"
        bg = "#f6f8fa" if is_light else "#0d1117"
        card_bg = "#ffffff" if is_light else "#161b22"
        card_hover = "#f3f4f6" if is_light else "#1c2430"
        border = "#d0d7de" if is_light else "#30363d"
        accent = "#0969da" if is_light else "#58a6ff"
        text = "#1f2328" if is_light else "#e6edf3"
        muted = "#656d76" if is_light else "#8b949e"

        self.setStyleSheet(f"""
            QDialog {{ background-color: {bg}; }}
            QLabel#modeTitle {{ color: {text}; }}
            QLabel#modeSubtitle {{ color: {muted}; font-size: 12px; }}
            QFrame#modeCard {{
                background-color: {card_bg};
                border: 1px solid {border};
                border-radius: 12px;
            }}
            QFrame#modeCard:hover {{
                background-color: {card_hover};
                border: 1px solid {accent};
            }}
        """)
        for card in (self.unsorted_card, self.album_card):
            card.title_label.setStyleSheet(f"color: {text}; background: transparent; border: none;")
            card.subtitle_label.setStyleSheet(
                f"color: {muted}; font-size: 11px; background: transparent; border: none;"
            )
