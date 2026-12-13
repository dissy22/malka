from typing import Optional

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from malka.config import config


class _ChoiceCard(QFrame):
    clicked = pyqtSignal(bool)

    def __init__(self, include_video: bool, title: str, description: str,
                 parent=None, theme: str = "dark"):
        super().__init__(parent)
        self.include_video = include_video
        self.setObjectName("videoChoiceCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumSize(300, 190)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(8)
        layout.addStretch(1)

        icon = QLabel("🎬" if include_video else "🎵")
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setFont(QFont("Segoe UI Emoji", 30))
        icon.setObjectName("videoChoiceIcon")
        layout.addWidget(icon)

        self.title_label = QLabel(title)
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_label.setFont(QFont("Segoe UI", 13, QFont.Weight.DemiBold))
        self.title_label.setWordWrap(True)
        layout.addWidget(self.title_label)

        self.description_label = QLabel(description)
        self.description_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.description_label.setWordWrap(True)
        layout.addWidget(self.description_label)
        layout.addStretch(1)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.include_video)
        super().mouseReleaseEvent(event)


class VideoImportModeDialog(QDialog):
    """A Malka-styled replacement for the system question dialog."""

    def __init__(self, parent=None, theme: Optional[str] = None):
        super().__init__(parent)
        self.setWindowTitle("Import Video")
        self.setModal(True)
        self.setFixedSize(720, 360)
        self.choice: Optional[bool] = None

        if theme is not None:
            self.theme = theme
        elif hasattr(parent, "theme"):
            self.theme = parent.theme
        else:
            self.theme = getattr(config, "theme", "dark")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 16)
        layout.setSpacing(12)

        title = QLabel("Import video to Unsorted tracks")
        title.setFont(QFont("Segoe UI", 14, QFont.Weight.Bold))
        title.setObjectName("videoModeTitle")
        layout.addWidget(title)

        subtitle = QLabel("Choose what should be kept from this video file.")
        subtitle.setObjectName("videoModeSubtitle")
        layout.addWidget(subtitle)

        cards = QHBoxLayout()
        cards.setSpacing(14)
        self.audio_card = _ChoiceCard(
            False,
            "Import as audio",
            "Only the audio track is extracted and saved in Unsorted tracks.",
            theme=self.theme,
        )
        self.video_card = _ChoiceCard(
            True,
            "Import audio and video",
            "The audio track is extracted and the original video is copied "
            "next to it unchanged as <name>-vid.<ext>.",
            theme=self.theme,
        )
        self.audio_card.clicked.connect(self._choose)
        self.video_card.clicked.connect(self._choose)
        cards.addWidget(self.audio_card, 1)
        cards.addWidget(self.video_card, 1)
        layout.addLayout(cards)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.clicked.connect(self.reject)
        bottom.addWidget(self.btn_cancel)
        layout.addLayout(bottom)

        self.apply_theme(self.theme)

    def _choose(self, include_video: bool):
        self.choice = bool(include_video)
        self.accept()

    def selected_include_video(self) -> Optional[bool]:
        return self.choice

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
            QLabel#videoModeTitle {{ color: {text}; }}
            QLabel#videoModeSubtitle {{ color: {muted}; font-size: 12px; }}
            QFrame#videoChoiceCard {{
                background-color: {card_bg};
                border: 1px solid {border};
                border-radius: 12px;
            }}
            QFrame#videoChoiceCard:hover {{
                background-color: {card_hover};
                border: 1px solid {accent};
            }}
            QPushButton {{
                background-color: transparent; color: {text};
                border: 1px solid {border}; border-radius: 6px; padding: 7px 18px;
            }}
            QPushButton:hover {{ background-color: rgba(127,127,127,0.12); }}
        """)
        for card in (self.audio_card, self.video_card):
            card.title_label.setStyleSheet(f"color: {text}; background: transparent; border: none;")
            card.description_label.setStyleSheet(
                f"color: {muted}; font-size: 11px; background: transparent; border: none;"
            )


def choose_video_import_mode(parent=None, theme: Optional[str] = None) -> Optional[bool]:
    dlg = VideoImportModeDialog(parent, theme)
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return None
    return dlg.selected_include_video()
