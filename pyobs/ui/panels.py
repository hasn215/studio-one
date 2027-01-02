"""Creator Command Deck panels: Voice Changer, Soundboard, Live Stats/Remote, and Discord Video Compressor."""

from __future__ import annotations

import os
import threading
import shutil
import subprocess
import sys
from collections import deque
from typing import Deque, Dict, List, Optional

from PyQt6.QtCore import QRectF, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from pyobs.core.audio import AudioMixer
from pyobs.core.compressor import (
    COMPRESSION_PRESETS,
    CompressionResult,
    compress_video,
    probe_video_info,
)
from pyobs.core.voice_changer import VOICE_PRESETS
from pyobs.models import AudioChannelConfig, SoundPadConfig, VoiceChangerConfig


# ---------------------------------------------------------------------------
# Voice Changer Panel (26 Built-in Voices including Woman & Man Formant DSP)
# ---------------------------------------------------------------------------
class VoiceChangerPanel(QWidget):
    """Right-deck panel for real-time Voice Changer with 26 built-in voice cards."""

    changed = pyqtSignal()

    def __init__(self, mixer: AudioMixer, config: VoiceChangerConfig, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.mixer = mixer
        self.config = config
        self._buttons: Dict[str, QPushButton] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        # Header power bar
        top = QHBoxLayout()
        self.power_btn = QPushButton("🎙 Voice FX: OFF")
        self.power_btn.setCheckable(True)
        self.power_btn.setChecked(config.enabled)
        self.power_btn.clicked.connect(self._on_power_toggled)

        self.test_btn = QPushButton("▶ Test Voice")
        self.test_btn.setToolTip("Hear a real human voice auditioned through the selected voice preset")
        self.test_btn.clicked.connect(self._on_test_voice)

        top.addWidget(self.power_btn, 1)
        top.addWidget(self.test_btn)
        root.addLayout(top)

        opts_row = QHBoxLayout()
        self.hear_cb = QCheckBox("Hear Myself (headphones)")
        self.hear_cb.setToolTip("Use headphones when monitoring your mic to prevent speaker echo")
        self.hear_cb.setChecked(config.hear_myself)
        self.hear_cb.toggled.connect(self._on_hear_toggled)

        self.ptt_cb = QCheckBox("Push-to-Talk FX")
        self.ptt_cb.setToolTip("Only apply Voice Changer while holding the Push-to-Talk button or toggle hotkey")
        self.ptt_cb.setChecked(bool(getattr(config, "push_to_talk", False)))
        self.ptt_cb.toggled.connect(self._on_ptt_toggled)

        self.ptt_hold_btn = QPushButton("Hold PTT")
        self.ptt_hold_btn.setObjectName("toolBtn")
        self.ptt_hold_btn.setVisible(self.ptt_cb.isChecked())
        self.ptt_hold_btn.pressed.connect(lambda: setattr(self.mixer, "ptt_pressed", True))
        self.ptt_hold_btn.released.connect(lambda: setattr(self.mixer, "ptt_pressed", False))

        self.vmic_btn = QPushButton("🎧 Discord Mic Guide")
        self.vmic_btn.setObjectName("toolBtn")
        self.vmic_btn.setToolTip("How to route Studio One's Voice Changer + Soundboard straight into Discord & games")
        self.vmic_btn.clicked.connect(self._show_virtual_mic_guide)

        opts_row.addWidget(self.hear_cb)
        opts_row.addWidget(self.ptt_cb)
        opts_row.addWidget(self.ptt_hold_btn)
        opts_row.addStretch(1)
        opts_row.addWidget(self.vmic_btn)
        root.addLayout(opts_row)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("🔍 Filter 27 voices (Woman, Man, Auto-Tune, Xbox Mic, Anime...)")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._filter_voices)
        root.addWidget(self.search_edit)

        # Scrollable 2-column grid of 26 ready-to-use voice cards
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        grid_host = QWidget()
        grid = QGridLayout(grid_host)
        grid.setContentsMargins(0, 0, 2, 0)
        grid.setSpacing(6)

        self._btn_group = QButtonGroup(self)
        self._btn_group.setExclusive(True)

        for idx, (pid, label, emoji, desc, _pitch) in enumerate(VOICE_PRESETS):
            btn = QPushButton(f"{emoji}  {label}")
            btn.setObjectName("voiceCard")
            btn.setMinimumHeight(36)
            btn.setCheckable(True)
            btn.setProperty("search_key", f"{pid} {label} {desc}".lower())
            btn.setToolTip(f"{desc}  (Right-click for preview & quick options)")
            btn.clicked.connect(lambda checked, p=pid: self._select_preset(p))
            btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            btn.customContextMenuRequested.connect(lambda pos, b=btn, p=pid, lbl=label: self._voice_card_menu(b, pos, p, lbl))
            self._btn_group.addButton(btn)
            self._buttons[pid] = btn
            grid.addWidget(btn, idx // 2, idx % 2)
        grid.setRowStretch((len(VOICE_PRESETS) + 1) // 2, 1)

        scroll.setWidget(grid_host)
        root.addWidget(scroll, 1)

        # Fine-tuning controls
        tune_box = QGroupBox("Voice Fine-Tune")
        tune_form = QFormLayout(tune_box)
        tune_form.setSpacing(6)

        pitch_row = QHBoxLayout()
        self.pitch_slider = QSlider(Qt.Orientation.Horizontal)
        self.pitch_slider.setRange(-12, 12)
        self.pitch_slider.setValue(int(round(config.pitch_semitones)))
        self.pitch_lbl = QLabel(f"{self.pitch_slider.value():+d} st")
        self.pitch_lbl.setMinimumWidth(42)
        self.pitch_slider.valueChanged.connect(self._on_pitch_changed)
        pitch_row.addWidget(self.pitch_slider, 1)
        pitch_row.addWidget(self.pitch_lbl)
        tune_form.addRow("Pitch Trim:", pitch_row)

        mix_row = QHBoxLayout()
        self.mix_slider = QSlider(Qt.Orientation.Horizontal)
        self.mix_slider.setRange(0, 100)
        self.mix_slider.setValue(int(round(config.mix * 100)))
        self.mix_lbl = QLabel(f"{self.mix_slider.value()}%")
        self.mix_lbl.setMinimumWidth(42)
        self.mix_slider.valueChanged.connect(self._on_mix_changed)
        mix_row.addWidget(self.mix_slider, 1)
        mix_row.addWidget(self.mix_lbl)
        tune_form.addRow("Effect Mix:", mix_row)
        root.addWidget(tune_box)

        self.sync_from_config(config)

    def _filter_voices(self, text: str) -> None:
        q = text.strip().lower()
        for btn in self._buttons.values():
            key = str(btn.property("search_key") or "")
            btn.setVisible((not q) or (q in key))

    def _voice_card_menu(self, btn: QPushButton, pos, preset_id: str, label: str) -> None:
        menu = QMenu(self)
        act_use = menu.addAction(f"🎙  Use {label}")
        act_test = menu.addAction(f"▶  Preview {label}")
        menu.addSeparator()
        act_reset = menu.addAction("↺  Reset Pitch Trim && Mix")
        act_off = menu.addAction("🔇  Turn Voice FX Off")
        chosen = menu.exec(btn.mapToGlobal(pos))
        if chosen == act_use:
            self._select_preset(preset_id)
        elif chosen == act_test:
            self.mixer.preview_voice_preset(preset_id)
        elif chosen == act_reset:
            self.pitch_slider.setValue(0)
            self.mix_slider.setValue(100)
        elif chosen == act_off:
            self._on_power_toggled(False)

    def sync_from_config(self, config: VoiceChangerConfig) -> None:
        self.config = config
        self.mixer.voice_changer = config
        self.power_btn.blockSignals(True)
        self.power_btn.setChecked(config.enabled)
        self.power_btn.setText("🎙 Voice FX: ON" if config.enabled else "🎙 Voice FX: OFF")
        self.power_btn.setObjectName("voicePillOn" if config.enabled else "voicePillOff")
        self.power_btn.style().unpolish(self.power_btn)
        self.power_btn.style().polish(self.power_btn)
        self.power_btn.blockSignals(False)

        self.hear_cb.blockSignals(True)
        self.hear_cb.setChecked(config.hear_myself)
        self.hear_cb.blockSignals(False)

        self.ptt_cb.blockSignals(True)
        self.ptt_cb.setChecked(bool(getattr(config, "push_to_talk", False)))
        self.ptt_cb.blockSignals(False)
        self.ptt_hold_btn.setVisible(self.ptt_cb.isChecked())

        btn = self._buttons.get(config.preset, self._buttons.get("normal"))
        if btn is not None:
            btn.setChecked(True)

        self.pitch_slider.blockSignals(True)
        self.pitch_slider.setValue(int(round(config.pitch_semitones)))
        self.pitch_lbl.setText(f"{int(round(config.pitch_semitones)):+d} st")
        self.pitch_slider.blockSignals(False)

        self.mix_slider.blockSignals(True)
        self.mix_slider.setValue(int(round(config.mix * 100)))
        self.mix_lbl.setText(f"{int(round(config.mix * 100))}%")
        self.mix_slider.blockSignals(False)

    def _on_power_toggled(self, checked: bool) -> None:
        self.config.enabled = checked
        if checked and self.config.preset == "normal":
            self.config.preset = "studio_host"
        self.sync_from_config(self.config)
        self.changed.emit()

    def _select_preset(self, preset_id: str) -> None:
        self.config.preset = preset_id
        self.config.enabled = preset_id != "normal"
        self.sync_from_config(self.config)
        self.changed.emit()

    def _on_hear_toggled(self, checked: bool) -> None:
        self.config.hear_myself = checked
        self.changed.emit()

    def _on_ptt_toggled(self, checked: bool) -> None:
        self.config.push_to_talk = bool(checked)
        self.ptt_hold_btn.setVisible(bool(checked))
        if not checked:
            self.mixer.ptt_pressed = False
        self.changed.emit()

    def _show_virtual_mic_guide(self) -> None:
        QMessageBox.information(
            self,
            "Send Voice Changer & Soundboard to Discord / Games",
            "Want friends in Discord, VALORANT, or Fortnite to hear your Voice Changer & 30 Soundboard clips live?\n\n"
            "1. Install the free VB-CABLE Virtual Audio Device (vb-audio.com/Cable).\n"
            "2. Turn ON 'Hear Myself' in Studio One and set Windows default output (or Studio One monitor output) to 'CABLE Input'.\n"
            "3. In Discord → Settings → Voice & Video → Input Device, choose 'CABLE Output'.\n\n"
            "Tip: Assign global hotkeys to your favorite Soundboard pads (right-click any pad) to trigger sounds right inside fullscreen games!",
        )

    def _on_pitch_changed(self, val: int) -> None:
        self.config.pitch_semitones = float(val)
        self.pitch_lbl.setText(f"{val:+d} st")
        self.changed.emit()

    def _on_mix_changed(self, val: int) -> None:
        self.config.mix = val / 100.0
        self.mix_lbl.setText(f"{val}%")
        self.changed.emit()

    def _on_test_voice(self) -> None:
        self.mixer.preview_voice_preset(self.config.preset)


# ---------------------------------------------------------------------------
# Soundboard Panel (30 Real Recorded Pads + Custom WAV/MP3/OGG Loader)
# ---------------------------------------------------------------------------
class SoundboardPanel(QWidget):
    """Clickable broadcast SFX pad grid mixed directly into stream & recording."""

    pad_triggered = pyqtSignal(str)
    hotkeys_changed = pyqtSignal()

    def __init__(self, mixer: AudioMixer, pads: List[SoundPadConfig], parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.mixer = mixer
        self.pads = pads
        self._active_category = "All"

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        hint = QLabel("30 real recorded SFX & voice reactions  •  Right-click any pad to assign a global hotkey, load MP3/WAV, or adjust volume")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #8896b3; font-size: 11px;")
        root.addWidget(hint)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(6)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("🔍 Search 30+ sounds...")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(lambda _: self._render_grid())

        self.cat_combo = QComboBox()
        from pyobs.core.soundboard import SOUNDBOARD_CATEGORIES

        for cat in SOUNDBOARD_CATEGORIES:
            self.cat_combo.addItem(cat, cat)
        self.cat_combo.currentIndexChanged.connect(self._on_category_changed)
        filter_row.addWidget(self.search_edit, 1)
        filter_row.addWidget(self.cat_combo)
        root.addLayout(filter_row)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._grid_host = QWidget()
        self._grid = QGridLayout(self._grid_host)
        self._grid.setContentsMargins(0, 0, 2, 0)
        self._grid.setSpacing(6)
        scroll.setWidget(self._grid_host)
        root.addWidget(scroll, 1)

        bar = QHBoxLayout()
        add_btn = QPushButton("+ Add Custom MP3/WAV")
        add_btn.clicked.connect(self._add_pad)
        reset_btn = QPushButton("↺ 30 Real Sounds")
        reset_btn.setToolTip("Restore all 30 real curated internet soundboard clips")
        reset_btn.clicked.connect(self._restore_defaults)
        stop_btn = QPushButton("⏹ Stop All")
        stop_btn.clicked.connect(self.mixer.soundboard.stop_all)
        bar.addWidget(add_btn, 1)
        bar.addWidget(reset_btn)
        bar.addWidget(stop_btn)
        root.addLayout(bar)

        self.rebuild(pads)

    def _on_category_changed(self) -> None:
        self._active_category = str(self.cat_combo.currentData() or "All")
        self._render_grid()

    def rebuild(self, pads: List[SoundPadConfig]) -> None:
        self.pads = pads
        self._render_grid()

    def _render_grid(self) -> None:
        for r in range(self._grid.rowCount()):
            self._grid.setRowStretch(r, 0)
        while self._grid.count() > 0:
            item = self._grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        q = self.search_edit.text().strip().lower()
        cat = self._active_category
        visible = [
            p for p in self.pads
            if (cat == "All" or p.category == cat)
            and (not q or q in p.name.lower() or q in p.category.lower() or q in p.builtin_sfx.lower())
        ]

        cols = 3
        for idx, pad in enumerate(visible):
            icon = pad.emoji or "🔊"
            hk_tag = f"  [{pad.hotkey}]" if getattr(pad, "hotkey", "") else ""
            btn = QPushButton(f"{icon} {pad.name}{hk_tag}")
            btn.setMinimumHeight(44)
            hk_tip = f" • Hotkey: {pad.hotkey}" if getattr(pad, "hotkey", "") else ""
            btn.setToolTip(f"{pad.name} [{pad.category}] • Vol {int(round(pad.volume * 100))}%{hk_tip} (Right-click for options)")
            btn.setStyleSheet(
                f"QPushButton {{ background-color: #161b28; border: 1px solid #2b354f; "
                f"border-left: 4px solid {pad.color}; border-radius: 8px; padding: 6px 8px; font-weight: 700; font-size: 12px; text-align: left; }}"
                f"QPushButton:hover {{ background-color: #212a3e; border-color: {pad.color}; }}"
                f"QPushButton:pressed {{ background-color: {pad.color}; color: #ffffff; }}"
            )
            btn.clicked.connect(lambda _c, p=pad: self._fire(p))
            btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            btn.customContextMenuRequested.connect(lambda pos, b=btn, p=pad: self._pad_menu(b, pos, p))
            self._grid.addWidget(btn, idx // cols, idx % cols)
        self._grid.setRowStretch((len(visible) + cols - 1) // cols, 1)

    def _fire(self, pad: SoundPadConfig) -> None:
        self.mixer.trigger_soundpad(pad)
        self.pad_triggered.emit(pad.name)

    def _add_pad(self) -> None:
        fn, _ = QFileDialog.getOpenFileName(
            self, "Select Audio Clip for Soundboard", "", "Audio Files (*.wav *.mp3 *.ogg *.flac *.m4a)"
        )
        if not fn:
            return
        name = os.path.splitext(os.path.basename(fn))[0][:20]
        pad = SoundPadConfig(name=name, builtin_sfx="", file_path=fn, color="#38bdf8", category="Custom", emoji="🎵")
        self.pads.append(pad)
        self.rebuild(self.pads)

    def _restore_defaults(self) -> None:
        from pyobs.models import default_soundboard_pads

        custom = [p for p in self.pads if p.file_path]
        self.pads[:] = default_soundboard_pads() + custom
        self.cat_combo.setCurrentIndex(0)
        self.search_edit.clear()
        self.rebuild(self.pads)
        self.hotkeys_changed.emit()

    def _pad_menu(self, btn: QPushButton, pos, pad: SoundPadConfig) -> None:
        menu = QMenu(self)
        act_play = menu.addAction("▶  Play Sound")
        act_stop = menu.addAction("⏹  Stop All SFX")
        menu.addSeparator()
        cur_hk = getattr(pad, "hotkey", "") or "None"
        act_hk = menu.addAction(f"⌨  Assign Global Hotkey ({cur_hk})...")
        act_vol = menu.addAction(f"🔊  Set Pad Volume ({int(round(pad.volume * 100))}%)...")
        act_file = menu.addAction("🎵  Bind Custom MP3/WAV File...")
        act_rename = menu.addAction("✎  Rename Pad...")
        act_color = menu.addAction("🎨  Change Accent Color...")
        menu.addSeparator()
        act_del = menu.addAction("🗑  Remove Pad")
        chosen = menu.exec(btn.mapToGlobal(pos))

        if chosen == act_play:
            self._fire(pad)
        elif chosen == act_stop:
            self.mixer.soundboard.stop_all()
        elif chosen == act_hk:
            hk, ok = QInputDialog.getText(
                self,
                "Assign Global Soundboard Hotkey",
                f"Global hotkey for '{pad.name}' (works in fullscreen games!)\nExamples: Ctrl+Alt+1, Alt+Numpad 1, Ctrl+Shift+A (leave blank to clear):",
                text=getattr(pad, "hotkey", ""),
            )
            if ok:
                pad.hotkey = hk.strip()
                self.rebuild(self.pads)
                self.hotkeys_changed.emit()
        elif chosen == act_vol:
            val, ok = QInputDialog.getInt(
                self, "Pad Volume", f"Volume for {pad.name} (%):", int(round(pad.volume * 100)), 10, 150, 5
            )
            if ok:
                pad.volume = val / 100.0
                self.rebuild(self.pads)
        elif chosen == act_file:
            fn, _ = QFileDialog.getOpenFileName(
                self, "Select Audio Clip", "", "Audio Files (*.wav *.mp3 *.ogg *.flac *.m4a)"
            )
            if fn:
                pad.file_path = fn
                pad.builtin_sfx = ""
                pad.category = "Custom"
                pad.emoji = "🎵"
                self.rebuild(self.pads)
        elif chosen == act_rename:
            name, ok = QInputDialog.getText(self, "Rename Pad", "Pad label:", text=pad.name)
            if ok and name.strip():
                pad.name = name.strip()
                self.rebuild(self.pads)
        elif chosen == act_color:
            col = QColorDialog.getColor(QColor(pad.color), self, "Pad Color")
            if col.isValid():
                pad.color = col.name()
                self.rebuild(self.pads)
        elif chosen == act_del:
            self.pads[:] = [p for p in self.pads if p.id != pad.id]
            self.rebuild(self.pads)
            self.hotkeys_changed.emit()


# ---------------------------------------------------------------------------
# Live Telemetry Sparkline & Phone Remote Panel
# ---------------------------------------------------------------------------
class SparklineWidget(QWidget):
    """Lightweight real-time line chart for FPS and Render Time."""

    def __init__(self, title: str, unit: str, color: str, max_val: float = 65.0, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.title = title
        self.unit = unit
        self.color = QColor(color)
        self.max_val = max_val
        self._data: Deque[float] = deque([0.0] * 60, maxlen=60)
        self.setFixedHeight(68)

    def push(self, val: float) -> None:
        self._data.append(max(0.0, float(val)))
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor("#0d111a"))
        p.setPen(QPen(QColor("#232d42"), 1))
        p.drawRoundedRect(0, 0, w - 1, h - 1, 6, 6)

        cur = self._data[-1] if self._data else 0.0
        p.setPen(QColor("#9aa8c7"))
        p.drawText(8, 16, f"{self.title}:")
        p.setPen(self.color)
        p.drawText(QRectF(8, 2, max(10, w - 16), 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{cur:.1f}{self.unit}")

        vals = list(self._data)
        if len(vals) >= 2:
            top_y = 22.0
            bot_y = h - 6.0
            span = max(1.0, bot_y - top_y)
            ceiling = max(self.max_val, max(vals) * 1.15, 1.0)
            path = QPainterPath()
            for i, v in enumerate(vals):
                x = 6.0 + (w - 12.0) * (i / float(len(vals) - 1))
                y = bot_y - (min(v, ceiling) / ceiling) * span
                if i == 0:
                    path.moveTo(x, y)
                else:
                    path.lineTo(x, y)
            p.setPen(QPen(self.color, 2.0))
            p.drawPath(path)
        p.end()


class LiveStatsRemotePanel(QWidget):
    """Live FPS/Render sparklines, Multi-RTMP summary, and Phone Stream Deck Remote controls."""

    toggle_remote_requested = pyqtSignal(bool)
    open_stream_settings_requested = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(10)

        self.fps_graph = SparklineWidget("Output FPS", " fps", "#38bdf8", max_val=65.0)
        self.render_graph = SparklineWidget("Frame Time", " ms", "#a78bfa", max_val=40.0)
        root.addWidget(self.fps_graph)
        root.addWidget(self.render_graph)

        self.summary_lbl = QLabel("Resolution: 1920x1080  •  Dropped: 0")
        self.summary_lbl.setStyleSheet("color: #9ba8c4; font-size: 11px;")
        root.addWidget(self.summary_lbl)

        # Phone / Tablet Stream Deck Remote box
        rem_box = QGroupBox("Phone / Tablet Web Remote")
        rem_lay = QVBoxLayout(rem_box)
        rem_lay.setSpacing(6)
        self.remote_toggle = QPushButton("📱 Start Wi-Fi Remote Deck")
        self.remote_toggle.setCheckable(True)
        self.remote_toggle.clicked.connect(lambda c: self.toggle_remote_requested.emit(c))
        rem_lay.addWidget(self.remote_toggle)

        url_row = QHBoxLayout()
        self.remote_url_edit = QLineEdit("Stopped — click above to open on your phone")
        self.remote_url_edit.setReadOnly(True)
        self.copy_remote_btn = QPushButton("Copy")
        self.copy_remote_btn.setFixedWidth(54)
        self.copy_remote_btn.setEnabled(False)
        self.copy_remote_btn.clicked.connect(lambda: QApplication.clipboard().setText(self.remote_url_edit.text()))
        url_row.addWidget(self.remote_url_edit, 1)
        url_row.addWidget(self.copy_remote_btn)
        rem_lay.addLayout(url_row)
        root.addWidget(rem_box)

        # Multi-RTMP summary box
        rtmp_box = QGroupBox("Multi-RTMP Restreaming")
        rtmp_lay = QVBoxLayout(rtmp_box)
        self.rtmp_lbl = QLabel("1 destination configured")
        self.rtmp_lbl.setWordWrap(True)
        self.rtmp_lbl.setStyleSheet("color: #9ba8c4; font-size: 11px;")
        rtmp_btn = QPushButton("⚙ Configure Stream Targets...")
        rtmp_btn.clicked.connect(self.open_stream_settings_requested.emit)
        rtmp_lay.addWidget(self.rtmp_lbl)
        rtmp_lay.addWidget(rtmp_btn)
        root.addWidget(rtmp_box)

        root.addStretch(1)

    def update_stats(self, fps: float, render_ms: float, res_str: str, dropped: int, rtmp_summary: str) -> None:
        self.fps_graph.push(fps)
        self.render_graph.push(render_ms)
        self.summary_lbl.setText(f"{res_str}  •  Dropped: {dropped}")
        self.rtmp_lbl.setText(rtmp_summary)

    def set_remote_state(self, running: bool, url: str) -> None:
        self.remote_toggle.blockSignals(True)
        self.remote_toggle.setChecked(running)
        self.remote_toggle.setText("📱 Stop Wi-Fi Remote Deck" if running else "📱 Start Wi-Fi Remote Deck")
        self.remote_toggle.blockSignals(False)
        self.remote_url_edit.setText(url if running else "Stopped — click above to open on your phone")
        self.copy_remote_btn.setEnabled(bool(running and url))


# ---------------------------------------------------------------------------
# Per-Channel Audio DSP Dialog
# ---------------------------------------------------------------------------
class AudioDSPDialog(QDialog):
    """Per-channel Audio Filters: Noise Gate, Compressor, High-Pass, 3-Band EQ, Sync Offset."""

    def __init__(self, channel: AudioChannelConfig, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.channel = channel
        self.dsp = channel.dsp
        self.setWindowTitle(f"Audio DSP & Filters — {channel.name}")
        self.setMinimumWidth(440)

        root = QVBoxLayout(self)

        # Voice Changer routing toggle
        self.vfx_cb = QCheckBox("Route this channel through the Voice Changer")
        self.vfx_cb.setChecked(channel.voice_fx_enabled)
        self.vfx_cb.toggled.connect(lambda v: setattr(self.channel, "voice_fx_enabled", v))
        root.addWidget(self.vfx_cb)

        # AI Noise Suppression + Noise Gate
        gate_box = QGroupBox("AI Noise Suppression & Noise Gate (Cut PC fans, AC hum & keyboard)")
        g_form = QFormLayout(gate_box)
        ai_cb = QCheckBox("Enable Real-Time Spectral AI Noise Suppression (Recommended for Mic)")
        ai_cb.setChecked(bool(getattr(self.dsp, "ai_noise_suppression", False)))
        ai_cb.toggled.connect(lambda v: setattr(self.dsp, "ai_noise_suppression", v))
        g_form.addRow("", ai_cb)
        g_form.addRow(
            "AI Strength:",
            self._slider(20, 100, int(round(getattr(self.dsp, "ai_noise_strength", 0.78) * 100)), "%", lambda v: setattr(self.dsp, "ai_noise_strength", v / 100.0)),
        )
        g_cb = QCheckBox("Enable Noise Gate")
        g_cb.setChecked(self.dsp.noise_gate_enabled)
        g_cb.toggled.connect(lambda v: setattr(self.dsp, "noise_gate_enabled", v))
        g_form.addRow("", g_cb)
        g_form.addRow("Threshold:", self._slider(-60, -10, int(self.dsp.noise_gate_db), " dB", lambda v: setattr(self.dsp, "noise_gate_db", float(v))))
        root.addWidget(gate_box)

        # Compressor
        comp_box = QGroupBox("Broadcast Compressor (Even out loud/quiet speech)")
        c_form = QFormLayout(comp_box)
        c_cb = QCheckBox("Enable Compressor")
        c_cb.setChecked(self.dsp.compressor_enabled)
        c_cb.toggled.connect(lambda v: setattr(self.dsp, "compressor_enabled", v))
        c_form.addRow("", c_cb)
        c_form.addRow("Threshold:", self._slider(-40, -4, int(self.dsp.compressor_threshold_db), " dB", lambda v: setattr(self.dsp, "compressor_threshold_db", float(v))))
        c_form.addRow("Ratio:", self._slider(2, 12, int(round(self.dsp.compressor_ratio)), ":1", lambda v: setattr(self.dsp, "compressor_ratio", float(v))))
        root.addWidget(comp_box)

        # 3-Band EQ & High-Pass
        eq_box = QGroupBox("3-Band Equalizer & Rumble Filter")
        e_form = QFormLayout(eq_box)
        hp_cb = QCheckBox("High-Pass Filter (Cut < 85 Hz desk rumble)")
        hp_cb.setChecked(self.dsp.high_pass_enabled)
        hp_cb.toggled.connect(lambda v: setattr(self.dsp, "high_pass_enabled", v))
        e_form.addRow("", hp_cb)
        e_form.addRow("Bass (Low):", self._slider(-12, 12, int(self.dsp.eq_low_db), " dB", lambda v: setattr(self.dsp, "eq_low_db", float(v))))
        e_form.addRow("Voice (Mid):", self._slider(-12, 12, int(self.dsp.eq_mid_db), " dB", lambda v: setattr(self.dsp, "eq_mid_db", float(v))))
        e_form.addRow("Crisp (High):", self._slider(-12, 12, int(self.dsp.eq_high_db), " dB", lambda v: setattr(self.dsp, "eq_high_db", float(v))))
        root.addWidget(eq_box)

        # Sync Offset
        sync_box = QGroupBox("Lip-Sync Audio Delay")
        s_form = QFormLayout(sync_box)
        s_spin = QSpinBox()
        s_spin.setRange(0, 950)
        s_spin.setSuffix(" ms")
        s_spin.setValue(int(self.dsp.sync_offset_ms))
        s_spin.valueChanged.connect(lambda v: setattr(self.dsp, "sync_offset_ms", int(v)))
        s_form.addRow("Sync Offset:", s_spin)
        root.addWidget(sync_box)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        btns.rejected.connect(self.accept)
        root.addWidget(btns)

    @staticmethod
    def _slider(lo: int, hi: int, val: int, suffix: str, cb) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        sl = QSlider(Qt.Orientation.Horizontal)
        sl.setRange(lo, hi)
        sl.setValue(val)
        lbl = QLabel(f"{val}{suffix}")
        lbl.setMinimumWidth(48)

        def _chg(v: int):
            cb(v)
            lbl.setText(f"{v}{suffix}")

        sl.valueChanged.connect(_chg)
        lay.addWidget(sl, 1)
        lay.addWidget(lbl)
        return w


# ---------------------------------------------------------------------------
# Post-Recording / Post-Stream Discord & Custom Video Compressor Dialog
# ---------------------------------------------------------------------------
class _CompressWorker(QThread):
    progress = pyqtSignal(float, str)
    finished_ok = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, input_path: str, preset_id: str, custom_mb: Optional[float]):
        super().__init__()
        self.input_path = input_path
        self.preset_id = preset_id
        self.custom_mb = custom_mb
        self.cancel_event = threading.Event()

    def run(self) -> None:
        try:
            res = compress_video(
                self.input_path,
                preset_id=self.preset_id,
                custom_target_mb=self.custom_mb,
                progress_callback=lambda pct, msg: self.progress.emit(pct, msg),
                cancel_event=self.cancel_event,
            )
            self.finished_ok.emit(res)
        except Exception as exc:
            self.failed.emit(str(exc))


class _ProbeWorker(QThread):
    probed = pyqtSignal(str, object)

    def __init__(self, path: str):
        super().__init__()
        self.path = path

    def run(self) -> None:
        try:
            info = probe_video_info(self.path)
            self.probed.emit(self.path, info)
        except Exception:
            self.probed.emit(self.path, None)


class VideoCompressorDialog(QDialog):
    """Post-recording/post-stream modal to Keep Normal or Compress for Discord / Custom Size."""

    def __init__(
        self,
        video_path: str = "",
        title: str = "Recording Finished — Compress for Discord or Keep Normal",
        parent: Optional[QWidget] = None,
        project=None,
    ):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(560)
        self._project = project
        self._worker: Optional[_CompressWorker] = None
        self._probe_worker: Optional[_ProbeWorker] = None
        self._last_result: Optional[CompressionResult] = None

        root = QVBoxLayout(self)
        root.setSpacing(10)

        # File selector row
        file_row = QHBoxLayout()
        self.path_edit = QLineEdit(video_path)
        self.path_edit.setPlaceholderText("Choose a recorded video file to compress...")
        self.browse_btn = QPushButton("Browse...")
        self.browse_btn.clicked.connect(self._browse)
        file_row.addWidget(self.path_edit, 1)
        file_row.addWidget(self.browse_btn)
        root.addLayout(file_row)

        self.info_lbl = QLabel("")
        self.info_lbl.setStyleSheet(
            "background-color: #121722; border: 1px solid #263046; border-radius: 8px; padding: 8px 12px; color: #9ec5ff;"
        )
        root.addWidget(self.info_lbl)

        # Preset choices
        self._preset_box = QGroupBox("Choose Output Option")
        b_lay = QVBoxLayout(self._preset_box)
        self._radios: Dict[str, QRadioButton] = {}
        self._radio_group = QButtonGroup(self)

        for idx, preset in enumerate(COMPRESSION_PRESETS):
            rb = QRadioButton(f"{preset.label}  —  {preset.description}")
            if idx == 0:
                rb.setChecked(True)
            self._radio_group.addButton(rb)
            self._radios[preset.id] = rb
            b_lay.addWidget(rb)

        custom_row = QHBoxLayout()
        self.rb_custom = QRadioButton("Custom Target Size:")
        self._radio_group.addButton(self.rb_custom)
        self.custom_mb_spin = QDoubleSpinBox()
        self.custom_mb_spin.setRange(2.0, 2000.0)
        self.custom_mb_spin.setValue(15.0)
        self.custom_mb_spin.setSuffix(" MB")
        custom_row.addWidget(self.rb_custom)
        custom_row.addWidget(self.custom_mb_spin)
        custom_row.addStretch(1)
        b_lay.addLayout(custom_row)
        root.addWidget(self._preset_box)

        opt_row = QHBoxLayout()
        self.replace_cb = QCheckBox("Replace original file after compression")
        self.replace_cb.setChecked(False)
        opt_row.addWidget(self.replace_cb)
        if self._project is not None:
            self.auto_cb = QCheckBox("Ask me after every recording")
            self.auto_cb.setChecked(bool(self._project.recording.prompt_compress_on_finish))
            self.auto_cb.toggled.connect(
                lambda v: setattr(self._project.recording, "prompt_compress_on_finish", v)
            )
            opt_row.addStretch(1)
            opt_row.addWidget(self.auto_cb)
        root.addLayout(opt_row)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setVisible(False)
        root.addWidget(self.progress)

        self.status_lbl = QLabel("")
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setStyleSheet("color: #6ee7b7; font-weight: 600;")
        root.addWidget(self.status_lbl)

        # Action buttons
        btn_row = QHBoxLayout()
        self.btn_keep = QPushButton("Keep Normal (Close)")
        self.btn_keep.clicked.connect(self.accept)

        self.btn_folder = QPushButton("Open Folder")
        self.btn_folder.clicked.connect(self._open_folder)

        self.btn_copy_path = QPushButton("Copy Path")
        self.btn_copy_path.clicked.connect(self._copy_path)

        self.btn_compress = QPushButton("🗜 Compress Video Now")
        self.btn_compress.setObjectName("transitionBtn")
        self.btn_compress.clicked.connect(self._start_compress)

        btn_row.addWidget(self.btn_keep)
        btn_row.addWidget(self.btn_folder)
        btn_row.addWidget(self.btn_copy_path)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_compress)
        root.addLayout(btn_row)

        self._probe_timer = QTimer(self)
        self._probe_timer.setSingleShot(True)
        self._probe_timer.timeout.connect(self._run_probe_async)
        self.path_edit.textChanged.connect(lambda _t: self._probe_timer.start(160))
        self._refresh_info()

    def _set_inputs_enabled(self, enabled: bool) -> None:
        self.path_edit.setEnabled(enabled)
        self.browse_btn.setEnabled(enabled)
        self._preset_box.setEnabled(enabled)
        self.replace_cb.setEnabled(enabled)
        self.btn_compress.setEnabled(enabled)
        self.btn_keep.setEnabled(enabled)

    def _copy_path(self) -> None:
        p = self._last_result.output_path if self._last_result else self.path_edit.text().strip()
        if p:
            QApplication.clipboard().setText(p)
            self.status_lbl.setText(f"Copied path to clipboard: {p}")

    def _browse(self) -> None:
        fn, _ = QFileDialog.getOpenFileName(
            self, "Select Video File", "", "Videos (*.mp4 *.mkv *.mov *.flv *.avi *.webm)"
        )
        if fn:
            self.path_edit.setText(fn)

    def _refresh_info(self) -> None:
        self._probe_timer.stop()
        self._run_probe_async()

    def _run_probe_async(self) -> None:
        p = self.path_edit.text().strip()
        if not p or not os.path.isfile(p):
            self.info_lbl.setText("No video file selected yet.")
            self.btn_compress.setEnabled(False)
            return
        self.info_lbl.setText(f"Inspecting {os.path.basename(p)}...")
        self.btn_compress.setEnabled(True)
        pw = _ProbeWorker(p)
        self._probe_worker = pw

        def _on_probed(path_str: str, info) -> None:
            if path_str != self.path_edit.text().strip():
                return
            if info is not None:
                self.info_lbl.setText(
                    f"File: {os.path.basename(path_str)}   •   Size: {info.size_mb:.2f} MB   •   "
                    f"Duration: {info.duration_sec:.1f}s   •   {info.width}x{info.height}"
                )
            else:
                self.info_lbl.setText(f"File: {os.path.basename(path_str)}")

        pw.probed.connect(_on_probed)
        pw.finished.connect(pw.deleteLater)
        pw.start()

    def _selected_preset(self) -> tuple[str, Optional[float]]:
        if self.rb_custom.isChecked():
            return "custom", float(self.custom_mb_spin.value())
        for pid, rb in self._radios.items():
            if rb.isChecked():
                return pid, None
        return "discord_10mb", None

    def _start_compress(self) -> None:
        src = self.path_edit.text().strip()
        if not src or not os.path.isfile(src):
            QMessageBox.warning(self, "No File", "Please choose a valid video file first.")
            return
        preset_id, custom_mb = self._selected_preset()
        self._set_inputs_enabled(False)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.status_lbl.setText("Starting compression...")

        self._worker = _CompressWorker(src, preset_id, custom_mb)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished_ok.connect(self._on_finished)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def done(self, r: int) -> None:
        self._probe_timer.stop()
        w = self._worker
        if w is not None:
            try:
                if w.isRunning():
                    w.cancel_event.set()
                    w.wait(5000)
            except RuntimeError:
                pass
        pw = self._probe_worker
        if pw is not None:
            try:
                if pw.isRunning():
                    pw.wait(2000)
            except RuntimeError:
                pass
        super().done(r)

    def _on_progress(self, pct: float, msg: str) -> None:
        self.progress.setValue(int(round(pct)))
        self.status_lbl.setText(msg)

    def _on_finished(self, res: CompressionResult) -> None:
        self._last_result = res
        final_path = res.output_path
        replace_err = ""
        if self.replace_cb.isChecked() and os.path.isfile(res.output_path):
            try:
                shutil.move(res.output_path, res.input_path)
                final_path = res.input_path
                res.output_path = final_path
            except Exception as exc:
                replace_err = f"\n(Could not replace original: {exc})"
        orig_mb = res.original_bytes / (1024 * 1024)
        new_mb = res.compressed_bytes / (1024 * 1024)
        self.progress.setValue(100)
        self.status_lbl.setText(
            f"Done! {orig_mb:.2f} MB → {new_mb:.2f} MB ({res.saved_pct:.0f}% smaller)\nSaved: {final_path}{replace_err}"
        )
        self._set_inputs_enabled(True)
        self.btn_keep.setText("Done (Close)")

    def _on_failed(self, err: str) -> None:
        self.status_lbl.setText(f"Error: {err}")
        self._set_inputs_enabled(True)

    def _open_folder(self) -> None:
        p = self._last_result.output_path if self._last_result else self.path_edit.text().strip()
        folder = os.path.dirname(os.path.abspath(p)) if p else os.path.expanduser("~")
        try:
            if sys.platform.startswith("linux"):
                subprocess.Popen(["xdg-open", folder])
            elif sys.platform == "darwin":
                subprocess.Popen(["open", folder])
            elif os.name == "nt":
                os.startfile(folder)  # type: ignore[attr-defined]
        except Exception:
            pass
