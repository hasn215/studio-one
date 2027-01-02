"""Clean, spacious Crust-inspired pages: Recording, Audio & Voice, Hotkeys, and App Settings."""

from __future__ import annotations

import webbrowser
from typing import Optional

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QKeySequence
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from pyobs import __version__
from pyobs.core.audio import AudioMixer
from pyobs.core.clips import (
    check_github_updates,
    optimize_performance,
    set_start_with_windows,
)
from pyobs.core.sources import ScreenCaptureSource
from pyobs.core.stream_optimizer import (
    STREAM_PRESETS,
    apply_stream_preset,
    run_stream_optimizer,
)
from pyobs.models import QUALITY_MODE_PRESETS, StudioProject, sanitize_stream_key
from pyobs.ui.audio_mixer_widget import AudioMixerWidget
from pyobs.ui.dialogs import STREAM_SERVICES
from pyobs.ui.panels import LiveStatsRemotePanel, SoundboardPanel, VoiceChangerPanel
from pyobs.ui.theme import THEME_PALETTES
from pyobs.ui.widgets import SettingsCard, ToggleSwitch


def _scroll_page(title_text: str, subtitle: str = "") -> tuple[QWidget, QVBoxLayout]:
    """Create a calm, generously padded scrollable page with a clean header."""
    outer = QWidget()
    outer_lay = QVBoxLayout(outer)
    outer_lay.setContentsMargins(0, 0, 0, 0)

    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)

    inner = QWidget()
    lay = QVBoxLayout(inner)
    lay.setContentsMargins(28, 22, 28, 28)
    lay.setSpacing(18)

    hdr = QLabel(title_text)
    hdr.setObjectName("pageTitle")
    lay.addWidget(hdr)
    if subtitle:
        sub = QLabel(subtitle)
        sub.setStyleSheet("color: #8e99b3; font-size: 13px; background: transparent;")
        lay.addWidget(sub)

    scroll.setWidget(inner)
    outer_lay.addWidget(scroll)
    return outer, lay


# ---------------------------------------------------------------------------
# 1. Recording & Quality Page (Crust-inspired!)
# ---------------------------------------------------------------------------
class RecordingQualityPage(QWidget):
    settings_changed = pyqtSignal()

    def __init__(self, project: StudioProject, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.project = project
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        page, lay = _scroll_page("Recording", "Crisp, lag-free settings for instant replays and full recordings.")
        root.addWidget(page)

        # Card 1: Instant Replay
        rep_card = SettingsCard("Instant replay")
        rep_block = QWidget()
        rep_lay = QVBoxLayout(rep_block)
        rep_lay.setContentsMargins(0, 0, 0, 0)
        rep_lay.setSpacing(6)
        top_r = QHBoxLayout()
        r_title = QLabel("Replay length")
        r_title.setStyleSheet("font-size: 13px; font-weight: 600;")
        self.rep_val_lbl = QLabel("")
        self.rep_val_lbl.setStyleSheet("font-size: 13px; font-weight: 700;")
        top_r.addWidget(r_title)
        top_r.addStretch(1)
        top_r.addWidget(self.rep_val_lbl)
        rep_lay.addLayout(top_r)

        self.rep_ram_lbl = QLabel("")
        self.rep_ram_lbl.setStyleSheet("color: #838ea8; font-size: 11px;")
        rep_lay.addWidget(self.rep_ram_lbl)

        self.rep_slider = QSlider(Qt.Orientation.Horizontal)
        self.rep_slider.setRange(10, 300)
        self.rep_slider.setSingleStep(5)
        self.rep_slider.valueChanged.connect(self._on_replay_slider)
        rep_lay.addWidget(self.rep_slider)
        rep_card.add_widget_block(rep_block)

        self.rep_storage = QComboBox()
        self.rep_storage.addItem("RAM (fastest)", "ram")
        self.rep_storage.addItem("Disk (low RAM)", "disk")
        self.rep_storage.currentIndexChanged.connect(
            lambda _: (setattr(self.project.recording, "replay_storage", str(self.rep_storage.currentData())), self.settings_changed.emit())
        )
        rep_card.add_row("Keep replay in", self.rep_storage)

        self.auto_replay_toggle = ToggleSwitch(bool(getattr(project.recording, "auto_replay_on_game", False)))
        self.auto_replay_toggle.toggled.connect(
            lambda v: (setattr(self.project.recording, "auto_replay_on_game", bool(v)), self.settings_changed.emit())
        )
        rep_card.add_row(
            "Auto-Replay when a game launches",
            self.auto_replay_toggle,
            "Starts Instant Replay automatically when a game opens and idles on Desktop (Medal.tv style)",
        )

        self.toast_toggle = ToggleSwitch(bool(getattr(project.recording, "show_floating_toast", True)))
        self.toast_toggle.toggled.connect(
            lambda v: (setattr(self.project.recording, "show_floating_toast", bool(v)), self.settings_changed.emit())
        )
        rep_card.add_row(
            "Floating corner HUD toast",
            self.toast_toggle,
            "Click-through corner notifications for Replay Saved, Discord Copy & global hotkeys",
        )
        lay.addWidget(rep_card)

        # Card 2: Display
        disp_card = SettingsCard("Display")
        self.monitor_combo = QComboBox()
        monitors = ScreenCaptureSource.list_monitors()
        if monitors:
            for m in monitors:
                lbl = "All Monitors" if m["index"] == 0 else f"Monitor {m['index']} ({m['width']}×{m['height']})"
                self.monitor_combo.addItem(lbl, m["index"])
        else:
            self.monitor_combo.addItem("Primary Monitor (Monitor 1)", 1)
            self.monitor_combo.addItem("All Monitors", 0)
        self.monitor_combo.currentIndexChanged.connect(self._on_monitor_changed)
        disp_card.add_row("Monitor to record", self.monitor_combo)

        self.stretch_toggle = ToggleSwitch(project.recording.stretch_to_fill)
        self.stretch_toggle.toggled.connect(
            lambda v: (setattr(self.project.recording, "stretch_to_fill", v), self.settings_changed.emit())
        )
        disp_card.add_row("Stretch to fill", self.stretch_toggle, "Fill widescreen frame cleanly with stretched game resolutions")

        self.mouse_toggle = ToggleSwitch(project.recording.show_mouse)
        self.mouse_toggle.toggled.connect(self._on_mouse_toggled)
        disp_card.add_row("Show the mouse", self.mouse_toggle)

        self.cap_engine_combo = QComboBox()
        dxgi_avail = ScreenCaptureSource.is_dxgi_available()
        self.cap_engine_combo.addItem(
            "⚡ Auto (DXGI GPU Active)" if dxgi_avail else "Auto (DXGI GPU on Windows / MSS)",
            "auto",
        )
        self.cap_engine_combo.addItem("⚡ DXGI GPU (Desktop Duplication)", "dxgi")
        self.cap_engine_combo.addItem("MSS Compatibility Mode", "mss")
        self.cap_engine_combo.currentIndexChanged.connect(self._on_capture_engine_changed)
        disp_card.add_row(
            "Capture engine",
            self.cap_engine_combo,
            "DXGI GPU captures games directly from Windows DWM at up to 240 FPS with minimal CPU",
        )
        lay.addWidget(disp_card)

        # Card 3: Quality (for replays and recordings)
        qual_card = SettingsCard("Quality  •  For replays and recordings")
        self.qmode_combo = QComboBox()
        for qk, info in QUALITY_MODE_PRESETS.items():
            self.qmode_combo.addItem(info["label"], qk)
        self.qmode_combo.currentIndexChanged.connect(self._on_qmode_changed)
        qual_card.add_row("Quality mode preset", self.qmode_combo, "1-click sharp desktop & gaming presets")

        br_block = QWidget()
        br_lay = QVBoxLayout(br_block)
        br_lay.setContentsMargins(0, 0, 0, 0)
        br_lay.setSpacing(6)
        br_top = QHBoxLayout()
        br_t = QLabel("Bit rate")
        br_t.setStyleSheet("font-size: 13px; font-weight: 600;")
        self.br_lbl = QLabel("12 Mbps")
        self.br_lbl.setStyleSheet("font-size: 13px; font-weight: 700;")
        br_top.addWidget(br_t)
        br_top.addStretch(1)
        br_top.addWidget(self.br_lbl)
        br_lay.addLayout(br_top)

        self.br_slider = QSlider(Qt.Orientation.Horizontal)
        self.br_slider.setRange(4, 60)
        self.br_slider.valueChanged.connect(self._on_bitrate_slider)
        br_lay.addWidget(self.br_slider)
        qual_card.add_widget_block(br_block)

        self.res_combo = QComboBox()
        for lbl, key in (
            ("4K (3840×2160)", "3840x2160"),
            ("1440p (2560×1440)", "2560x1440"),
            ("1080p (1920×1080)", "1920x1080"),
            ("720p (1280×720)", "1280x720"),
        ):
            self.res_combo.addItem(lbl, key)
        self.res_combo.currentIndexChanged.connect(self._on_res_changed)
        qual_card.add_row("Resolution", self.res_combo)

        self.fps_combo = QComboBox()
        for fps in (30, 60, 120, 144, 240):
            self.fps_combo.addItem(f"{fps} FPS", fps)
        self.fps_combo.currentIndexChanged.connect(self._on_fps_changed)
        qual_card.add_row("Frame rate", self.fps_combo)

        self.hevc_toggle = ToggleSwitch(project.recording.use_hevc)
        self.hevc_toggle.toggled.connect(self._on_hevc_toggled)
        qual_card.add_row("Smaller video (HEVC / H.265)", self.hevc_toggle, "Higher compression efficiency for smaller recordings")

        lay.addWidget(qual_card)
        lay.addStretch(1)
        self.sync_from_project()

    def _iter_screen_sources(self):
        from pyobs.models import SourceType

        for sc in self.project.scenes:
            for src in sc.sources:
                if src.source_type == SourceType.SCREEN.value:
                    yield src

    def _on_monitor_changed(self) -> None:
        mon_idx = self.monitor_combo.currentData()
        if mon_idx is None:
            return
        mon_int = int(mon_idx)
        for src in self._iter_screen_sources():
            src.settings["monitor_index"] = mon_int
        self.settings_changed.emit()

    def _on_mouse_toggled(self, visible: bool) -> None:
        self.project.recording.show_mouse = bool(visible)
        for src in self._iter_screen_sources():
            src.settings["capture_cursor"] = bool(visible)
        self.settings_changed.emit()

    def _on_capture_engine_changed(self) -> None:
        eng = str(self.cap_engine_combo.currentData() or "auto")
        for src in self._iter_screen_sources():
            src.settings["capture_backend"] = eng
        self.settings_changed.emit()

    def sync_from_project(self) -> None:
        rec = self.project.recording
        v = self.project.video

        self.rep_slider.blockSignals(True)
        self.rep_slider.setValue(max(10, min(300, int(rec.replay_buffer_seconds))))
        self.rep_slider.blockSignals(False)
        self._update_replay_labels(self.rep_slider.value())

        si = self.rep_storage.findData(rec.replay_storage)
        if si >= 0:
            self.rep_storage.blockSignals(True)
            self.rep_storage.setCurrentIndex(si)
            self.rep_storage.blockSignals(False)

        self.auto_replay_toggle.blockSignals(True)
        self.auto_replay_toggle.setChecked(bool(getattr(rec, "auto_replay_on_game", False)))
        self.auto_replay_toggle.blockSignals(False)

        self.toast_toggle.blockSignals(True)
        self.toast_toggle.setChecked(bool(getattr(rec, "show_floating_toast", True)))
        self.toast_toggle.blockSignals(False)

        first_screen = next(self._iter_screen_sources(), None)
        if first_screen is not None:
            mi = self.monitor_combo.findData(int(first_screen.settings.get("monitor_index", 1)))
            if mi >= 0:
                self.monitor_combo.blockSignals(True)
                self.monitor_combo.setCurrentIndex(mi)
                self.monitor_combo.blockSignals(False)

        self.stretch_toggle.blockSignals(True)
        self.stretch_toggle.setChecked(rec.stretch_to_fill)
        self.stretch_toggle.blockSignals(False)

        self.mouse_toggle.blockSignals(True)
        self.mouse_toggle.setChecked(rec.show_mouse)
        self.mouse_toggle.blockSignals(False)

        qi = self.qmode_combo.findData(v.quality_mode)
        if qi >= 0:
            self.qmode_combo.blockSignals(True)
            self.qmode_combo.setCurrentIndex(qi)
            self.qmode_combo.blockSignals(False)

        mbps = max(4, min(60, int(round(rec.video_bitrate_kbps / 1000.0))))
        self.br_slider.blockSignals(True)
        self.br_slider.setValue(mbps)
        self.br_slider.blockSignals(False)
        self.br_lbl.setText(f"{mbps} Mbps")

        ri = self.res_combo.findData(f"{v.output_width}x{v.output_height}")
        if ri >= 0:
            self.res_combo.blockSignals(True)
            self.res_combo.setCurrentIndex(ri)
            self.res_combo.blockSignals(False)

        fi = self.fps_combo.findData(v.fps)
        if fi >= 0:
            self.fps_combo.blockSignals(True)
            self.fps_combo.setCurrentIndex(fi)
            self.fps_combo.blockSignals(False)

        self.hevc_toggle.blockSignals(True)
        self.hevc_toggle.setChecked(rec.use_hevc)
        self.hevc_toggle.blockSignals(False)

    def _update_replay_labels(self, sec: int) -> None:
        m, s = divmod(sec, 60)
        self.rep_val_lbl.setText(f"{m}:{s:02d}")
        est_mb = int(sec * (self.project.video.fps / 30.0) * 1.8)
        self.rep_ram_lbl.setText(f"Up to ~{est_mb} MB of RAM")

    def _on_replay_slider(self, sec: int) -> None:
        self.project.recording.replay_buffer_seconds = sec
        self._update_replay_labels(sec)
        self.settings_changed.emit()

    def _on_qmode_changed(self) -> None:
        qk = str(self.qmode_combo.currentData())
        if qk:
            self.project.apply_quality_mode(qk)
            self.sync_from_project()
            self.settings_changed.emit()

    def _on_bitrate_slider(self, mbps: int) -> None:
        self.project.recording.video_bitrate_kbps = mbps * 1000
        self.br_lbl.setText(f"{mbps} Mbps")
        self.settings_changed.emit()

    def _on_res_changed(self) -> None:
        key = str(self.res_combo.currentData() or "")
        if "x" in key:
            w_s, h_s = key.split("x", 1)
            w, h = int(w_s), int(h_s)
            self.project.video.canvas_width = w
            self.project.video.canvas_height = h
            self.project.video.output_width = w
            self.project.video.output_height = h
            self.settings_changed.emit()

    def _on_fps_changed(self) -> None:
        fps = self.fps_combo.currentData()
        if fps:
            fps_i = int(fps)
            self.project.video.fps = fps_i
            for src in self._iter_screen_sources():
                src.settings["target_fps"] = fps_i
            self._update_replay_labels(self.rep_slider.value())
            self.settings_changed.emit()

    def _on_hevc_toggled(self, checked: bool) -> None:
        self.project.recording.use_hevc = checked
        cur = self.project.recording.video_codec or "libx264"
        hw_to_hevc = {
            "h264_nvenc": "hevc_nvenc",
            "h264_videotoolbox": "hevc_videotoolbox",
            "h264_qsv": "hevc_qsv",
            "h264_amf": "hevc_amf",
        }
        hw_to_h264 = {v: k for k, v in hw_to_hevc.items()}
        if checked:
            self.project.recording.video_codec = hw_to_hevc.get(cur, "libx265")
        else:
            self.project.recording.video_codec = hw_to_h264.get(cur, "libx264")
        self.settings_changed.emit()


# ---------------------------------------------------------------------------
# 2. Audio & Voice Changer Page (Crust Audio + 12-Voice Changer + Soundboard)
# ---------------------------------------------------------------------------
class AudioVoicePage(QWidget):
    voice_changed = pyqtSignal()
    status_message = pyqtSignal(str)

    def __init__(self, project: StudioProject, mixer: AudioMixer, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.project = project
        self.mixer = mixer

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(12)

        title = QLabel("Audio & Voice")
        title.setObjectName("pageTitle")
        sub = QLabel("Live audio mixer, 27-voice STFT changer, AI spectral noise removal, Smart Auto-Ducking & 30 real sounds.")
        sub.setStyleSheet("color: #8e99b3; font-size: 13px;")
        root.addWidget(title)
        root.addWidget(sub)

        # Broadcast Auto-Ducking quick strip
        duck_card = QFrame()
        duck_card.setObjectName("settingsCardBox")
        d_lay = QHBoxLayout(duck_card)
        d_lay.setContentsMargins(14, 8, 14, 8)
        d_lbl = QLabel("🎙 <b>Smart Auto-Ducking</b> — Automatically lowers game/music volume while you speak")
        self.duck_toggle = ToggleSwitch(project.audio.auto_ducking_enabled)
        self.duck_toggle.toggled.connect(self._on_ducking_toggled)
        self.duck_db_spin = QSpinBox()
        self.duck_db_spin.setRange(-20, -3)
        self.duck_db_spin.setSuffix(" dB")
        self.duck_db_spin.setValue(int(round(project.audio.auto_ducking_db)))
        self.duck_db_spin.valueChanged.connect(self._on_duck_db_changed)
        d_lay.addWidget(d_lbl, 1)
        d_lay.addWidget(self.duck_db_spin)
        d_lay.addWidget(self.duck_toggle)
        root.addWidget(duck_card)

        self.tabs = QTabWidget()

        # Tab 1: Voice Changer (12 built-in voices!)
        self.voice_panel = VoiceChangerPanel(mixer, project.voice_changer)
        self.voice_panel.changed.connect(self.voice_changed.emit)
        self.tabs.addTab(self.voice_panel, "🎙  Voice Changer (12 Voices)")

        # Tab 2: Easy Audio Mixer + Crust audio toggles
        mixer_tab = QWidget()
        m_lay = QVBoxLayout(mixer_tab)
        m_lay.setContentsMargins(10, 10, 10, 10)
        m_lay.setSpacing(12)

        opts = SettingsCard("Recording Audio Options")
        self.sep_toggle = ToggleSwitch(project.recording.separate_audio_tracks)
        self.sep_toggle.toggled.connect(lambda v: setattr(self.project.recording, "separate_audio_tracks", v))
        opts.add_row("Separate audio tracks", self.sep_toggle, "Keep game/desktop audio and microphone separate for editing")

        self.notif_toggle = ToggleSwitch(project.recording.notification_sounds)
        self.notif_toggle.toggled.connect(lambda v: setattr(self.project.recording, "notification_sounds", v))
        opts.add_row("Notification sounds", self.notif_toggle, "Play a gentle chime when a clip or screenshot is saved")
        m_lay.addWidget(opts)

        self.mixer_widget = AudioMixerWidget(mixer, project.audio_channels)
        m_lay.addWidget(self.mixer_widget, 1)
        self.tabs.addTab(mixer_tab, "🎚  Audio Mixer && DSP")

        # Tab 3: Soundboard Pads
        self.soundboard_panel = SoundboardPanel(mixer, project.soundboard)
        self.soundboard_panel.pad_triggered.connect(lambda n: self.status_message.emit(f"🔊 Soundboard: {n}"))
        self.tabs.addTab(self.soundboard_panel, "🎛  Soundboard")

        root.addWidget(self.tabs, 1)

    def _on_ducking_toggled(self, enabled: bool) -> None:
        self.project.audio.auto_ducking_enabled = enabled
        self.mixer.auto_ducking_enabled = enabled
        self.status_message.emit(f"Smart Auto-Ducking {'ON' if enabled else 'OFF'} ({self.project.audio.auto_ducking_db:.0f} dB)")

    def _on_duck_db_changed(self, val: int) -> None:
        self.project.audio.auto_ducking_db = float(val)
        self.mixer.auto_ducking_db = float(val)


# ---------------------------------------------------------------------------
# 3. Hotkeys Page (Crust-style clean key rebinding!)
# ---------------------------------------------------------------------------
class HotkeysPage(QWidget):
    hotkeys_changed = pyqtSignal()

    def __init__(self, project: StudioProject, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.project = project
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        page, lay = _scroll_page("Hotkeys", "Click any shortcut box and press your preferred key combo.")
        root.addWidget(page)

        card = SettingsCard("Global & Studio Shortcuts")
        self._edits = {}
        fields = [
            ("save_replay", "Save instant replay", "Save the last buffered replay seconds"),
            ("toggle_recording", "Start / stop recording", "Begin or finish a full video recording"),
            ("copy_for_discord", "Copy last clip for Discord", "Compress if needed and copy file to clipboard (Ctrl+V)"),
            ("take_snapshot", "Take a screenshot", "Capture a crisp PNG into your Screenshots gallery"),
            ("mute_all", "Mute / unmute microphone & audio", "Quick mute toggle during games or streams"),
            ("toggle_voice_changer", "Toggle Voice Changer", "Instantly turn your active Voice FX on or off"),
            ("toggle_streaming", "Start / stop live stream", "Go live to your configured RTMP destinations"),
            ("toggle_studio_mode", "Toggle Dual Stage", "Switch between simple view and Preview + Program"),
            ("trigger_transition", "Trigger scene transition", "Smoothly switch to the staged scene"),
        ]
        for attr, lbl, sub in fields:
            edit = QKeySequenceEdit(QKeySequence(getattr(project.hotkeys, attr, "")))
            edit.setFixedWidth(180)
            edit.keySequenceChanged.connect(
                lambda seq, a=attr: (setattr(self.project.hotkeys, a, seq.toString()), self.hotkeys_changed.emit())
            )
            self._edits[attr] = edit
            card.add_row(lbl, edit, sub)

        lay.addWidget(card)

        reset_btn = QPushButton("Reset hotkeys to defaults")
        reset_btn.setFixedWidth(210)
        reset_btn.clicked.connect(self._reset_defaults)
        lay.addWidget(reset_btn)
        lay.addStretch(1)

    def sync_from_project(self) -> None:
        for attr, edit in self._edits.items():
            edit.blockSignals(True)
            edit.setKeySequence(QKeySequence(getattr(self.project.hotkeys, attr, "")))
            edit.blockSignals(False)

    def _reset_defaults(self) -> None:
        from pyobs.models import HotkeySettings

        fresh = HotkeySettings()
        for attr, edit in self._edits.items():
            val = getattr(fresh, attr)
            setattr(self.project.hotkeys, attr, val)
            edit.blockSignals(True)
            edit.setKeySequence(QKeySequence(val))
            edit.blockSignals(False)
        self.hotkeys_changed.emit()


# ---------------------------------------------------------------------------
# 4. App Settings Page (Crust Settings + Multi-RTMP + Updates + Remote + Themes)
# ---------------------------------------------------------------------------
class AppSettingsPage(QWidget):
    theme_changed = pyqtSignal(str)
    language_changed = pyqtSignal(str)
    settings_changed = pyqtSignal()
    status_message = pyqtSignal(str)
    open_advanced_stream_requested = pyqtSignal()
    toggle_remote_requested = pyqtSignal(bool)

    def __init__(self, project: StudioProject, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.project = project
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        page, lay = _scroll_page("Settings", "Files, Discord auto-compression, streaming, performance, and updates.")
        root.addWidget(page)

        # Start card
        start_card = SettingsCard("Start")
        self.autostart_toggle = ToggleSwitch(project.recording.start_with_windows)
        self.autostart_toggle.toggled.connect(self._on_autostart)
        start_card.add_row("Start with Windows", self.autostart_toggle, "Launch automatically when you sign in to Windows")
        lay.addWidget(start_card)

        # Files card
        files_card = SettingsCard("Files")
        self.dir_btn = QPushButton(project.recording.output_dir or "Choose folder...")
        self.dir_btn.setObjectName("linkBtn")
        self.dir_btn.clicked.connect(self._pick_folder)
        files_card.add_row("Save to", self.dir_btn, "Clips, replays, and screenshots are saved here")

        self.sort_toggle = ToggleSwitch(project.recording.sort_by_game)
        self.sort_toggle.toggled.connect(lambda v: setattr(self.project.recording, "sort_by_game", v))
        files_card.add_row("Sort clips by game / app", self.sort_toggle, "Automatically organize clips into folders per game or Desktop")
        lay.addWidget(files_card)

        # Discord card
        disc_card = SettingsCard("Discord")
        self.disc_size = QComboBox()
        for lbl, mb in (
            ("Discord Free (< 10 MB)", 9.5),
            ("Discord 20 MB Target", 19.5),
            ("Discord Basic (< 25 MB)", 23.8),
            ("Discord Nitro (< 50 MB)", 47.5),
        ):
            self.disc_size.addItem(lbl, mb)
        di = self.disc_size.findData(project.recording.discord_copy_max_mb)
        if di >= 0:
            self.disc_size.setCurrentIndex(di)
        self.disc_size.currentIndexChanged.connect(
            lambda _: setattr(self.project.recording, "discord_copy_max_mb", float(self.disc_size.currentData()))
        )
        disc_card.add_row("Copy for Discord limit", self.disc_size, "H.264 MP4 that plays everywhere inside Discord")

        self.prompt_cmp_toggle = ToggleSwitch(project.recording.prompt_compress_on_finish)
        self.prompt_cmp_toggle.toggled.connect(lambda v: setattr(self.project.recording, "prompt_compress_on_finish", v))
        disc_card.add_row("Ask to compress after recording", self.prompt_cmp_toggle, "Show quick Discord / Keep Normal dialog when you stop recording")
        lay.addWidget(disc_card)

        # Streaming card
        st_card = SettingsCard("Live Streaming & Stability (Kick / Twitch / YouTube — Anti-UNSTABLE)")
        self.svc_combo = QComboBox()
        for sname in STREAM_SERVICES:
            self.svc_combo.addItem(sname)
        self.svc_combo.setCurrentText(project.stream.service)
        self.svc_combo.currentTextChanged.connect(self._on_service_changed)
        st_card.add_row("Primary service", self.svc_combo)

        self.url_edit = QLineEdit(project.stream.server_url)
        self.url_edit.setPlaceholderText("Paste Kick / Twitch / YouTube Stream URL (rtmps://...)")
        self.url_edit.setFixedWidth(252)
        self.url_edit.textChanged.connect(
            lambda t: setattr(self.project.stream, "server_url", t.strip())
        )
        st_card.add_row(
            "Stream URL (Server)",
            self.url_edit,
            "Kick: paste Stream URL from Kick Dashboard → Settings → Stream Key",
        )

        key_wrap = QWidget()
        key_lay = QHBoxLayout(key_wrap)
        key_lay.setContentsMargins(0, 0, 0, 0)
        key_lay.setSpacing(6)
        self.key_edit = QLineEdit(project.stream.stream_key)
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText("Paste stream key")
        self.key_edit.setFixedWidth(190)
        self.key_edit.textChanged.connect(
            lambda t: setattr(self.project.stream, "stream_key", sanitize_stream_key(t, self.project.stream.server_url))
        )
        self.key_show_btn = QPushButton("Show")
        self.key_show_btn.setCheckable(True)
        self.key_show_btn.setFixedWidth(56)
        self.key_show_btn.toggled.connect(
            lambda c: (
                self.key_edit.setEchoMode(QLineEdit.EchoMode.Normal if c else QLineEdit.EchoMode.Password),
                self.key_show_btn.setText("Hide" if c else "Show"),
            )
        )
        key_lay.addWidget(self.key_edit)
        key_lay.addWidget(self.key_show_btn)
        st_card.add_row("Stream key", key_wrap)

        self.stream_preset_combo = QComboBox()
        for pkey, pcfg in STREAM_PRESETS.items():
            self.stream_preset_combo.addItem(pcfg["label"], pkey)
        self.stream_preset_combo.addItem("Custom Settings", "custom")
        sp_idx = self.stream_preset_combo.findData(project.stream.stream_profile)
        self.stream_preset_combo.setCurrentIndex(sp_idx if sp_idx >= 0 else self.stream_preset_combo.count() - 1)
        self.stream_preset_combo.currentIndexChanged.connect(self._on_stream_preset_changed)
        st_card.add_row("Recommended preset", self.stream_preset_combo, "1-click safe Kick / Twitch / YouTube CBR + H.264 Main profile")

        self.stream_vbr_spin = QSpinBox()
        self.stream_vbr_spin.setRange(800, 30000)
        self.stream_vbr_spin.setSingleStep(250)
        self.stream_vbr_spin.setSuffix(" kbps")
        self.stream_vbr_spin.setValue(project.stream.video_bitrate_kbps)
        self.stream_vbr_spin.valueChanged.connect(lambda v: setattr(self.project.stream, "video_bitrate_kbps", int(v)))
        st_card.add_row("Stream bitrate (CBR)", self.stream_vbr_spin, "Kick: 4500–8000 kbps CBR (max 8000) • Twitch: 4500–6000 kbps")

        self.auto_opt_stream_btn = QPushButton("⚡ Auto-Optimize (Speed & Ping Test)")
        self.auto_opt_stream_btn.clicked.connect(self._run_stream_optimize)
        st_card.add_row(
            "Connection optimizer",
            self.auto_opt_stream_btn,
            "Measures real upload speed & pings Kick / Twitch ingest to pick safest CBR bitrate",
        )

        self.reconnect_toggle = ToggleSwitch(project.stream.auto_reconnect)
        self.reconnect_toggle.toggled.connect(lambda v: setattr(self.project.stream, "auto_reconnect", v))
        st_card.add_row("Auto-Reconnect on drop", self.reconnect_toggle, "Automatically recovers your live stream if internet hiccups")

        self.arch_toggle = ToggleSwitch(project.stream.auto_archive_stream)
        self.arch_toggle.toggled.connect(lambda v: setattr(self.project.stream, "auto_archive_stream", v))
        st_card.add_row("Save local copy when streaming", self.arch_toggle, "Lets you compress or trim your stream right after ending")

        adv_btn = QPushButton("Multi-RTMP, Encoder & Advanced Stream Settings...")
        adv_btn.clicked.connect(self.open_advanced_stream_requested.emit)
        st_card.add_row("Advanced streaming", adv_btn, "Resolution/FPS cap, GPU Encoder, Multi-RTMP & Bitrate Advisor")
        lay.addWidget(st_card)

        # Performance card
        perf_card = SettingsCard("Performance")
        self.opt_btn = QPushButton("Optimize now")
        self.opt_btn.clicked.connect(self._run_optimize)
        perf_card.add_row("Maximum performance", self.opt_btn, "Boosts studio priority and checks for competing heavy recorders")

        self.prio_toggle = ToggleSwitch(project.recording.high_priority)
        self.prio_toggle.toggled.connect(lambda v: setattr(self.project.recording, "high_priority", v))
        perf_card.add_row("High priority when busy", self.prio_toggle)
        lay.addWidget(perf_card)

        # Appearance & Phone Remote card
        app_card = SettingsCard("Appearance & Phone Remote")
        self.theme_combo = QComboBox()
        for k, pal in THEME_PALETTES.items():
            self.theme_combo.addItem(pal["label"], k)
        ti = self.theme_combo.findData(project.theme)
        if ti >= 0:
            self.theme_combo.setCurrentIndex(ti)
        self.theme_combo.currentIndexChanged.connect(lambda _: self.theme_changed.emit(str(self.theme_combo.currentData())))
        app_card.add_row("App theme", self.theme_combo)

        from pyobs.core.i18n import SUPPORTED_LANGUAGES

        self.lang_combo = QComboBox()
        for code, lbl in SUPPORTED_LANGUAGES:
            self.lang_combo.addItem(lbl, code)
        li = self.lang_combo.findData(getattr(project, "language", "en"))
        if li >= 0:
            self.lang_combo.setCurrentIndex(li)
        self.lang_combo.currentIndexChanged.connect(
            lambda _: self.language_changed.emit(str(self.lang_combo.currentData()))
        )
        app_card.add_row("Language / اللغة", self.lang_combo, "Switch instantly between English and Arabic (RTL)")

        self.remote_toggle = ToggleSwitch(False)
        self.remote_toggle.toggled.connect(self.toggle_remote_requested.emit)
        app_card.add_row("Phone / Tablet Wi-Fi Remote", self.remote_toggle, "Control scenes, voice changer & soundboard from your phone")

        url_wrap = QWidget()
        url_lay = QHBoxLayout(url_wrap)
        url_lay.setContentsMargins(0, 0, 0, 0)
        self.remote_url = QLineEdit("Remote server is off")
        self.remote_url.setReadOnly(True)
        self.remote_copy_btn = QPushButton("Copy URL")
        self.remote_copy_btn.setEnabled(False)
        self.remote_copy_btn.clicked.connect(lambda: QApplication.clipboard().setText(self.remote_url.text()))
        url_lay.addWidget(self.remote_url, 1)
        url_lay.addWidget(self.remote_copy_btn)
        app_card.add_widget_block(url_wrap)
        lay.addWidget(app_card)

        # Live Telemetry Graphs card
        self.stats_panel = LiveStatsRemotePanel()
        self.stats_panel.toggle_remote_requested.connect(self.toggle_remote_requested.emit)
        self.stats_panel.open_stream_settings_requested.connect(self.open_advanced_stream_requested.emit)
        lay.addWidget(self.stats_panel)

        # Update card
        upd_card = SettingsCard("Update")
        self.upd_btn = QPushButton("Check for updates")
        self.upd_btn.clicked.connect(self._check_updates)
        upd_card.add_row(f"Version {__version__}", self.upd_btn, "Checks GitHub Releases for new standalone builds")
        lay.addWidget(upd_card)

        lay.addStretch(1)

    def sync_from_project(self) -> None:
        rec = self.project.recording
        st = self.project.stream
        self.dir_btn.setText(rec.output_dir or "Choose folder...")
        self.prompt_cmp_toggle.blockSignals(True)
        self.prompt_cmp_toggle.setChecked(rec.prompt_compress_on_finish)
        self.prompt_cmp_toggle.blockSignals(False)

        self.svc_combo.blockSignals(True)
        self.svc_combo.setCurrentText(st.service)
        self.svc_combo.blockSignals(False)

        self.url_edit.blockSignals(True)
        self.url_edit.setText(st.server_url)
        self.url_edit.blockSignals(False)

        self.key_edit.blockSignals(True)
        self.key_edit.setText(st.stream_key)
        self.key_edit.blockSignals(False)

        self.stream_preset_combo.blockSignals(True)
        pi = self.stream_preset_combo.findData(st.stream_profile)
        self.stream_preset_combo.setCurrentIndex(pi if pi >= 0 else self.stream_preset_combo.count() - 1)
        self.stream_preset_combo.blockSignals(False)

        self.stream_vbr_spin.blockSignals(True)
        self.stream_vbr_spin.setValue(st.video_bitrate_kbps)
        self.stream_vbr_spin.blockSignals(False)

        self.reconnect_toggle.blockSignals(True)
        self.reconnect_toggle.setChecked(st.auto_reconnect)
        self.reconnect_toggle.blockSignals(False)

        self.arch_toggle.blockSignals(True)
        self.arch_toggle.setChecked(st.auto_archive_stream)
        self.arch_toggle.blockSignals(False)

    def set_remote_state(self, running: bool, url: str) -> None:
        self.remote_toggle.blockSignals(True)
        self.remote_toggle.setChecked(running)
        self.remote_toggle.blockSignals(False)
        self.remote_url.setText(url if running else "Remote server is off")
        self.remote_copy_btn.setEnabled(bool(running and url))
        self.stats_panel.set_remote_state(running, url)

    def _pick_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Choose Save Folder", self.project.recording.output_dir)
        if d:
            self.project.recording.output_dir = d
            self.dir_btn.setText(d)
            self.settings_changed.emit()

    def _on_autostart(self, enabled: bool) -> None:
        ok, msg = set_start_with_windows(enabled)
        if ok:
            self.project.recording.start_with_windows = enabled
        else:
            self.project.recording.start_with_windows = not enabled
            self.autostart_toggle.blockSignals(True)
            self.autostart_toggle.setChecked(not enabled)
            self.autostart_toggle.blockSignals(False)
        self.status_message.emit(msg)

    def _on_service_changed(self, svc: str) -> None:
        self.project.stream.service = svc
        if svc in STREAM_SERVICES:
            self.project.stream.server_url = STREAM_SERVICES[svc]
            self.url_edit.blockSignals(True)
            self.url_edit.setText(self.project.stream.server_url)
            self.url_edit.blockSignals(False)

    def _on_stream_preset_changed(self) -> None:
        key = str(self.stream_preset_combo.currentData() or "")
        if apply_stream_preset(self.project.stream, key):
            self.stream_vbr_spin.blockSignals(True)
            self.stream_vbr_spin.setValue(self.project.stream.video_bitrate_kbps)
            self.stream_vbr_spin.blockSignals(False)
            self.status_message.emit(f"Applied stream preset: {STREAM_PRESETS[key]['label']}")
            self.settings_changed.emit()

    def _run_stream_optimize(self) -> None:
        from PyQt6.QtCore import QThread, pyqtSignal

        svc = self.project.stream.service
        cur_url = self.project.stream.server_url
        self.auto_opt_stream_btn.setEnabled(False)
        self.auto_opt_stream_btn.setText("⏳ Testing speed & ping...")
        self.status_message.emit(f"Running upload speed test & pinging {svc} ingest server...")

        class _StreamOptWorker(QThread):
            done = pyqtSignal(object)

            def run(self_inner) -> None:
                self_inner.done.emit(
                    run_stream_optimizer(service=svc, timeout=5.0, current_server_url=cur_url)
                )

        worker = _StreamOptWorker(self)
        self._stream_opt_worker = worker

        def _done(report) -> None:
            self.auto_opt_stream_btn.setEnabled(True)
            self.auto_opt_stream_btn.setText("⚡ Auto-Optimize (Speed & Ping Test)")
            rec = report.recommendation
            apply_stream_preset(self.project.stream, rec.preset_key)
            self.project.stream.video_bitrate_kbps = int(rec.video_bitrate_kbps)
            self.project.stream.rate_control = "cbr"
            self.project.stream.low_latency = True
            self.project.stream.auto_reconnect = True
            if "twitch" in self.project.stream.service.lower() and report.best_ingest is not None:
                self.project.stream.server_url = report.best_ingest.url
            self.sync_from_project()
            self.status_message.emit(f"⚡ {report.summary}")
            self.settings_changed.emit()

        worker.done.connect(_done)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _run_optimize(self) -> None:
        ans = QMessageBox.question(
            self,
            "Boost Performance",
            "Raise Studio One's priority and close competing apps (OBS, Medal, Overwolf)?\n"
            "Choose No to only raise priority.",
        )
        close_apps = ans == QMessageBox.StandardButton.Yes
        from PyQt6.QtCore import QThread, pyqtSignal

        class _OptWorker(QThread):
            done = pyqtSignal(str)

            def run(self_inner) -> None:
                try:
                    self_inner.done.emit(optimize_performance(set_high_priority=True, close_competing=close_apps))
                except Exception as exc:
                    self_inner.done.emit(f"Optimize error: {exc}")

        self.opt_btn.setEnabled(False)
        self.opt_btn.setText("Optimizing...")
        worker = _OptWorker(self)
        self._opt_worker = worker

        def _done(msg: str) -> None:
            self.opt_btn.setEnabled(True)
            self.opt_btn.setText("Optimized ✓")
            self.status_message.emit(msg)

        worker.done.connect(_done)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _check_updates(self) -> None:
        from PyQt6.QtCore import QThread, pyqtSignal
        from pyobs.core.updater import check_for_updates

        class _UpdWorker(QThread):
            result = pyqtSignal(object, str)

            def run(self_inner) -> None:
                try:
                    info, msg = check_for_updates(current_version=__version__)
                    self_inner.result.emit(info, msg)
                except Exception as exc:  # pragma: no cover - network
                    self_inner.result.emit(None, f"Update check failed: {exc}")

        btn = self.sender()
        if btn is not None and hasattr(btn, "setEnabled"):
            btn.setEnabled(False)
        worker = _UpdWorker(self)
        self._upd_worker = worker

        def _done(info, msg: str) -> None:
            if btn is not None and hasattr(btn, "setEnabled"):
                btn.setEnabled(True)
            self._show_update_result(info, msg)

        worker.result.connect(_done)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def shutdown(self) -> None:
        for attr in ("_upd_worker", "_opt_worker", "_stream_opt_worker"):
            w = getattr(self, attr, None)
            try:
                if w is not None and w.isRunning():
                    w.wait(3000)
            except RuntimeError:
                pass

    def _show_update_result(self, info, msg: str) -> None:
        if info is not None:
            from PyQt6.QtWidgets import QApplication
            from pyobs.ui.dialogs import UpdateDialog

            dlg = UpdateDialog(info, current_version=__version__, parent=self)
            dlg.exec()
            if dlg.should_exit_app:
                app = QApplication.instance()
                if app is not None:
                    app.quit()
        else:
            QMessageBox.information(self, "Studio One Updates", msg)
