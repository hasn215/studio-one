"""Single-Monitor Always-On-Top Click-Through Game HUD (Live Chat + Stream Health + Mic Status)."""

from __future__ import annotations

from typing import List, Optional

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from pyobs.core.live_chat import ChatMessage


class GameHUDOverlay(QWidget):
    """Translucent click-through corner HUD that floats over fullscreen games without stealing focus."""

    def __init__(self, opacity: float = 0.84, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setWindowOpacity(max(0.35, min(1.0, float(opacity))))
        self.setFixedWidth(340)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        self._card = QFrame()
        self._card.setStyleSheet(
            "QFrame { background-color: rgba(11, 15, 26, 218); border: 1px solid rgba(83, 252, 24, 150); "
            "border-radius: 12px; }"
        )
        c_lay = QVBoxLayout(self._card)
        c_lay.setContentsMargins(12, 10, 12, 10)
        c_lay.setSpacing(6)

        hdr = QHBoxLayout()
        self.lbl_health = QLabel("● OFFLINE")
        self.lbl_health.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 800; border: none; background: transparent;")
        self.lbl_mic = QLabel("🎙 ON")
        self.lbl_mic.setStyleSheet("color: #4ade80; font-size: 11px; font-weight: 800; border: none; background: transparent;")
        hdr.addWidget(self.lbl_health, 1)
        hdr.addWidget(self.lbl_mic)
        c_lay.addLayout(hdr)

        self.lbl_chat = QLabel("Waiting for Kick / Twitch chat...")
        self.lbl_chat.setWordWrap(True)
        self.lbl_chat.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_chat.setStyleSheet(
            "color: #e2e8f0; font-size: 12px; line-height: 1.35; border: none; background: transparent;"
        )
        c_lay.addWidget(self.lbl_chat)
        root.addWidget(self._card)

    def position_corner(self) -> None:
        from PyQt6.QtWidgets import QApplication

        scr = QApplication.primaryScreen()
        if scr is not None:
            geo = scr.availableGeometry()
            self.move(geo.left() + 20, geo.top() + 24)

    def update_hud(
        self,
        health_text: str,
        health_color: str,
        mic_muted: bool,
        messages: List[ChatMessage],
    ) -> None:
        self.lbl_health.setText(health_text)
        self.lbl_health.setStyleSheet(
            f"color: {health_color}; font-size: 11px; font-weight: 800; border: none; background: transparent;"
        )
        if mic_muted:
            self.lbl_mic.setText("🔇 MUTED")
            self.lbl_mic.setStyleSheet("color: #f87171; font-size: 11px; font-weight: 800; border: none; background: transparent;")
        else:
            self.lbl_mic.setText("🎙 LIVE")
            self.lbl_mic.setStyleSheet("color: #53fc18; font-size: 11px; font-weight: 800; border: none; background: transparent;")

        if not messages:
            self.lbl_chat.setText("<span style='color:#64748b;'>Connect Kick or Twitch chat in Studio One...</span>")
        else:
            lines: List[str] = []
            for m in messages[-6:]:
                safe_u = m.user.replace("<", "&lt;").replace(">", "&gt;")
                safe_t = m.text.replace("<", "&lt;").replace(">", "&gt;")
                badge_html = (
                    f"<span style='background:#1e293b;color:#53fc18;font-size:10px;'>[{m.badge}]</span> "
                    if m.badge
                    else ""
                )
                lines.append(f"{badge_html}<b style='color:{m.color};'>{safe_u}:</b> {safe_t}")
            self.lbl_chat.setText("<br/>".join(lines))
        self.adjustSize()
