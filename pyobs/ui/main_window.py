"""Studio One v3.0 — Calm, User-Friendly Crust-Inspired Sidebar App (Live Studio, Clips & Trimmer, Screenshots, Audio & Voice, Recording, Hotkeys, Settings)."""

from __future__ import annotations

import copy
import functools
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import cv2
import psutil
from PyQt6.QtCore import QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from pyobs import __app_name__, __version__
from pyobs.core.audio import AudioMixer
from pyobs.core.clips import detect_foreground_category, scan_clips
from pyobs.core.compositor import SceneCompositor
from pyobs.core.output import OutputManager, find_ffmpeg
from pyobs.core.remote import RemoteDeckServer
from pyobs.core.replay import ReplayBuffer
from pyobs.core.soundboard import synthesize_builtin_sfx
from pyobs.core.voice_changer import VOICE_PRESETS, VOICE_PRESET_MAP
from pyobs.models import (
    QUALITY_MODE_PRESETS,
    AudioChannelConfig,
    FilterConfig,
    FilterType,
    SceneConfig,
    SourceConfig,
    SourceType,
    StudioProject,
    TransitionType,
)
from pyobs.persistence import default_recordings_dir, load_project, save_project
from pyobs.ui.audio_mixer_widget import StereoVUMeterWidget
from pyobs.ui.canvas import BroadcastCanvasWidget
from pyobs.ui.clips_page import ClipsGalleryPage, ScreenshotsGalleryPage, _open_folder
from pyobs.ui.dialogs import AddSourceDialog, FiltersDialog, SettingsDialog, SourcePropertiesDialog
from pyobs.ui.pages import (
    AppSettingsPage,
    AudioVoicePage,
    HotkeysPage,
    RecordingQualityPage,
)
from pyobs.ui.panels import VideoCompressorDialog
from pyobs.ui.theme import get_theme_qss


class _BgTaskWorker(QThread):
    """Generic background worker so stopping recordings/streams and saving replays never stall the UI."""

    succeeded = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, fn: Callable[[], Any]):
        super().__init__()
        self._fn = fn

    def run(self) -> None:
        try:
            self.succeeded.emit(self._fn())
        except Exception as exc:
            self.failed.emit(str(exc))


TRANSITION_LABELS = [
    ("Cut", TransitionType.CUT.value),
    ("Fade", TransitionType.FADE.value),
    ("Slide Left", TransitionType.SLIDE_LEFT.value),
    ("Slide Right", TransitionType.SLIDE_RIGHT.value),
    ("Slide Up", TransitionType.SLIDE_UP.value),
    ("Slide Down", TransitionType.SLIDE_DOWN.value),
    ("Wipe Left", TransitionType.WIPE_LEFT.value),
    ("Wipe Right", TransitionType.WIPE_RIGHT.value),
    ("Dip to Black", TransitionType.DIP_TO_BLACK.value),
    ("Zoom", TransitionType.ZOOM.value),
    ("🟢 Stinger: Kick Green", TransitionType.STINGER_KICK.value),
    ("⚡ Stinger: Cyber Neon", TransitionType.STINGER_CYBER.value),
    ("🏆 Stinger: Esports Gold", TransitionType.STINGER_GOLD.value),
]


def _format_hms(seconds: float) -> str:
    sec = max(0, int(seconds))
    h = sec // 3600
    m = (sec % 3600) // 60
    s = sec % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


@functools.lru_cache(maxsize=1)
def _make_app_icon() -> QIcon:
    import sys as _sys

    candidates = []
    meipass = getattr(_sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "assets" / "studio_one.png")
    candidates.append(Path(__file__).resolve().parents[2] / "assets" / "studio_one.png")
    for icon_path in candidates:
        if icon_path.is_file():
            ico = QIcon(str(icon_path))
            if not ico.isNull():
                return ico

    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setBrush(QColor("#f97316"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(4, 4, 56, 56, 16, 16)
    p.setBrush(QColor("#ffffff"))
    from PyQt6.QtCore import QPointF
    from PyQt6.QtGui import QPolygonF
    tri = QPolygonF([QPointF(24, 18), QPointF(46, 32), QPointF(24, 46)])
    p.drawPolygon(tri)
    p.end()
    return QIcon(pix)


class _SourceRowWidget(QWidget):
    """Compact layer row inside the collapsible Scenes & Layers drawer."""

    def __init__(self, source: SourceConfig, on_toggle_vis, on_toggle_lock, parent=None):
        super().__init__(parent)
        self.source = source
        self.setMinimumHeight(28)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 2, 4, 2)
        lay.setSpacing(5)

        type_icons = {
            SourceType.SCREEN.value: "🖥",
            SourceType.WEBCAM.value: "📷",
            SourceType.IMAGE.value: "🖼",
            SourceType.TEXT.value: "T",
            SourceType.COLOR.value: "■",
            SourceType.MEDIA.value: "▶",
            SourceType.TEST_PATTERN.value: "▤",
            SourceType.TIMER.value: "⏱",
            SourceType.TICKER.value: "📰",
            SourceType.SLIDESHOW.value: "🎞",
            SourceType.BROWSER.value: "🌐",
            SourceType.CHAT.value: "💬",
            SourceType.INPUT_OVERLAY.value: "⌨",
        }
        icon_lbl = QLabel(type_icons.get(source.source_type, "•"))
        icon_lbl.setFixedWidth(18)
        icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_lbl.setStyleSheet("color: #fb923c; background: transparent; font-weight: 700;")

        self.name_lbl = QLabel(source.name)
        self.name_lbl.setMinimumWidth(40)
        self.name_lbl.setStyleSheet(
            f"background: transparent; color: {'#f1f4fb' if source.visible else '#6b7690'};"
        )
        lay.addWidget(icon_lbl)
        lay.addWidget(self.name_lbl, 1)

        enabled_fx = sum(1 for f in source.filters if f.enabled)
        if enabled_fx > 0:
            fx_lbl = QLabel(f"{enabled_fx} fx")
            fx_lbl.setStyleSheet(
                "background-color: #2f261e; color: #fb923c; border-radius: 4px; "
                "padding: 1px 5px; font-size: 10px; font-weight: 700;"
            )
            lay.addWidget(fx_lbl)

        self.vis_btn = QPushButton("👁" if source.visible else "✕")
        self.vis_btn.setFixedSize(22, 20)
        self.vis_btn.setStyleSheet("QPushButton { background: transparent; border: none; padding: 0; }")
        self.vis_btn.clicked.connect(lambda: on_toggle_vis(source.id))

        self.lock_btn = QPushButton("🔒" if source.locked else "🔓")
        self.lock_btn.setFixedSize(22, 20)
        self.lock_btn.setStyleSheet("QPushButton { background: transparent; border: none; padding: 0; }")
        self.lock_btn.clicked.connect(lambda: on_toggle_lock(source.id))

        lay.addWidget(self.vis_btn)
        lay.addWidget(self.lock_btn)


class MainWindow(QMainWindow):
    """Calm, user-friendly Studio One main window."""

    _remote_action_sig = pyqtSignal(str, dict)
    _global_hotkey_sig = pyqtSignal(str)
    _plugin_notify_sig = pyqtSignal(str)

    def __init__(self, project: Optional[StudioProject] = None, auto_start_engines: bool = True):
        super().__init__()
        self.project = project or load_project()
        if not self.project.recording.output_dir:
            self.project.recording.output_dir = default_recordings_dir()

        from pyobs.core.live_chat import get_live_chat_bus
        from pyobs.core.macros import MacroEngine
        from pyobs.core.plugin_system import PluginManager
        from pyobs.core.vertical_engine import DualVerticalOutput
        from pyobs.ui.game_hud import GameHUDOverlay

        self.compositor = SceneCompositor(self.project)
        self.mixer = AudioMixer(
            self.project.audio_channels,
            sample_rate=self.project.audio.sample_rate,
            num_channels=self.project.audio.channels,
            voice_changer=self.project.voice_changer,
        )
        self.mixer.auto_ducking_enabled = bool(self.project.audio.auto_ducking_enabled)
        self.mixer.auto_ducking_db = float(self.project.audio.auto_ducking_db)

        self.plugin_manager = PluginManager(enabled_map=self.project.enabled_plugins)
        self.compositor.plugin_manager = self.plugin_manager
        self.mixer.plugin_manager = self.plugin_manager
        self._plugin_notify_sig.connect(self._set_status)
        self.plugin_manager.add_notify_callback(lambda msg: self._plugin_notify_sig.emit(msg))
        self.plugin_manager.set_host_callback("play_sound", self._play_sound_by_key)
        self.plugin_manager.set_host_callback("switch_scene", self._switch_scene_by_name)
        self.plugin_manager.set_host_callback("save_replay", lambda: self._remote_action_sig.emit("save_replay", {}))

        self.chat_manager = get_live_chat_bus()
        self._chat_sfx_last: Dict[str, float] = {}
        self.chat_manager.add_listener(self._on_chat_message_received)
        self.game_hud = GameHUDOverlay(opacity=self.project.chat.hud_opacity)

        self.outputs = OutputManager(self.compositor, self.mixer)
        self.vertical_output = DualVerticalOutput(self.compositor, self.mixer)
        self.macro_engine = MacroEngine(
            lambda act, param: self._remote_action_sig.emit("macro_step", {"step_action": act, "param": param})
        )
        self.replay_buffer = ReplayBuffer(
            self.compositor, self.mixer, duration_sec=self.project.recording.replay_buffer_seconds
        )
        self.remote_server = RemoteDeckServer(
            get_state=self._build_remote_state,
            dispatch_action=lambda act, data: self._remote_action_sig.emit(act, data),
            port=self.project.remote_port,
        )
        self._remote_action_sig.connect(self._handle_remote_action)

        self._selected_source_id: str = ""
        self._shortcuts: List[QShortcut] = []
        self._undo_stack: List[Dict[str, Any]] = []
        self._redo_stack: List[Dict[str, Any]] = []
        self._tray: Optional[QSystemTrayIcon] = None
        self._bg_workers: List[_BgTaskWorker] = []
        self._pending_update = None
        self._auto_replay_started_by_watcher: bool = False
        self._last_detected_game: str = ""
        self._last_switcher_game_state: Optional[bool] = None

        from pyobs.core.global_hotkeys import GlobalHotkeyManager
        from pyobs.ui.toast import FloatingToastOverlay

        self._toast = FloatingToastOverlay()
        self._global_hotkey_sig.connect(self._on_global_hotkey)
        self._global_hotkeys = GlobalHotkeyManager(lambda action_id: self._global_hotkey_sig.emit(action_id))

        self._proc_monitor = psutil.Process(os.getpid())
        self._proc_monitor.cpu_percent(interval=None)
        self._cpu_cores: int = max(1, psutil.cpu_count() or 1)
        self._last_cpu_pct: float = 0.0
        self._cpu_tick: int = 0

        self.setWindowTitle(f"{__app_name__} v{__version__}")
        self.setWindowIcon(_make_app_icon())
        self.resize(1360, 860)

        self._build_shell()
        self._setup_system_tray()
        self._bind_hotkeys()

        self._refresh_all_ui()
        self._apply_studio_mode_layout()
        self._update_voice_pill()
        if getattr(self.project, "language", "en") != "en":
            self._apply_language(self.project.language)

        self._game_watch_timer = QTimer(self)
        self._game_watch_timer.timeout.connect(self._poll_auto_game_replay)

        if auto_start_engines:
            self.compositor.start()
            self.mixer.start()
            QTimer.singleShot(3000, self._check_for_updates_silent)
            self._game_watch_timer.start(3000)

        self._ui_timer = QTimer(self)
        self._ui_timer.timeout.connect(self._on_ui_tick)
        self._ui_timer.start(33)

    def _run_bg_task(self, fn: Callable[[], Any], on_ok: Callable[[Any], None], on_err: Callable[[str], None]) -> None:
        worker = _BgTaskWorker(fn)
        self._bg_workers.append(worker)
        worker.succeeded.connect(on_ok)
        worker.failed.connect(on_err)

        def _cleanup() -> None:
            if worker in self._bg_workers:
                self._bg_workers.remove(worker)
            worker.deleteLater()

        worker.finished.connect(_cleanup)
        worker.start()

    # ------------------------------------------------------------------
    # Crust-inspired Left Sidebar + Clean Stacked Pages Shell
    # ------------------------------------------------------------------
    def _build_shell(self) -> None:
        root_w = QWidget()
        root_lay = QHBoxLayout(root_w)
        root_lay.setContentsMargins(0, 0, 0, 0)
        root_lay.setSpacing(0)

        # LEFT NAVIGATION SIDEBAR
        sidebar = QFrame()
        sidebar.setObjectName("navSidebar")
        sidebar.setFixedWidth(218)
        sb_lay = QVBoxLayout(sidebar)
        sb_lay.setContentsMargins(14, 18, 14, 16)
        sb_lay.setSpacing(6)

        # Brand Logo Row
        logo_row = QHBoxLayout()
        logo_badge = QLabel("▶")
        logo_badge.setFixedSize(30, 30)
        logo_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo_badge.setStyleSheet(
            "background-color: #f97316; color: #ffffff; border-radius: 8px; font-weight: 900; font-size: 14px;"
        )
        logo_text = QLabel(__app_name__)
        logo_text.setStyleSheet("font-size: 17px; font-weight: 800; color: #f8fafc; background: transparent; padding-left: 4px;")
        logo_row.addWidget(logo_badge)
        logo_row.addWidget(logo_text, 1)
        sb_lay.addLayout(logo_row)
        sb_lay.addSpacing(14)

        # Navigation buttons
        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        nav_items = [
            ("●   Live Studio", 0),
            ("▶   Clips", 1),
            ("🖼   Screenshots", 2),
            ("🎙   Audio && Voice", 3),
            ("🎚   Recording", 4),
            ("⌨   Hotkeys", 5),
            ("⚙   Settings", 6),
            ("🧩   Plugins && Packs", 7),
        ]
        self._nav_buttons: List[QPushButton] = []
        for label, idx in nav_items:
            btn = QPushButton(label)
            btn.setObjectName("navItem")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c, i=idx: self._switch_page(i))
            self._nav_group.addButton(btn)
            self._nav_buttons.append(btn)
            sb_lay.addWidget(btn)
        self._nav_buttons[0].setChecked(True)

        sb_lay.addStretch(1)

        # Bottom sidebar status card (Voice FX quick pill + Master Meter + REC/LIVE pill)
        sb_foot = QFrame()
        sb_foot.setObjectName("settingsCardBox")
        sf_lay = QVBoxLayout(sb_foot)
        sf_lay.setContentsMargins(10, 10, 10, 10)
        sf_lay.setSpacing(8)

        self.btn_voice_pill = QPushButton("🎙 Voice FX: Off")
        self.btn_voice_pill.setObjectName("voicePillOff")
        self.btn_voice_pill.setToolTip("Left-click to toggle ON/OFF • Right-click to pick any of the 27 voices")
        self.btn_voice_pill.clicked.connect(self.toggle_voice_changer)
        self.btn_voice_pill.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.btn_voice_pill.customContextMenuRequested.connect(self._show_voice_pill_menu)
        sf_lay.addWidget(self.btn_voice_pill)

        self.master_meter = StereoVUMeterWidget()
        sf_lay.addWidget(self.master_meter)

        stat_row = QHBoxLayout()
        self.lbl_rec = QLabel("● READY")
        self.lbl_rec.setStyleSheet("color: #8e99b3; font-size: 11px; font-weight: 800; background: transparent;")
        self.lbl_fps = QLabel("0 FPS")
        self.lbl_fps.setStyleSheet("color: #8e99b3; font-size: 11px; background: transparent;")
        self.lbl_fps.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        stat_row.addWidget(self.lbl_rec)
        stat_row.addWidget(self.lbl_fps)
        sf_lay.addLayout(stat_row)
        sb_lay.addWidget(sb_foot)

        # RIGHT CONTENT STACK
        right_wrap = QWidget()
        right_lay = QVBoxLayout(right_wrap)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.setSpacing(0)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_live_studio_page())

        self.clips_page = ClipsGalleryPage(
            get_dir_fn=lambda: self.project.recording.output_dir or default_recordings_dir(),
            get_discord_mb_fn=lambda: self.project.recording.discord_copy_max_mb,
        )
        self.clips_page.status_message.connect(self._set_status)
        self.clips_page.compress_requested.connect(lambda p: self.open_compressor_dialog(p))
        self.pages.addWidget(self.clips_page)

        self.screenshots_page = ScreenshotsGalleryPage(
            get_dir_fn=lambda: self.project.recording.output_dir or default_recordings_dir(),
        )
        self.screenshots_page.status_message.connect(self._set_status)
        self.pages.addWidget(self.screenshots_page)

        self.audio_voice_page = AudioVoicePage(self.project, self.mixer)
        self.audio_voice_page.voice_changed.connect(self._on_voice_changed)
        self.audio_voice_page.status_message.connect(self._set_status)
        self.voice_panel = self.audio_voice_page.voice_panel
        self.audio_mixer_widget = self.audio_voice_page.mixer_widget
        self.soundboard_panel = self.audio_voice_page.soundboard_panel
        self.soundboard_panel.hotkeys_changed.connect(self._bind_hotkeys)
        self.pages.addWidget(self.audio_voice_page)

        self.recording_page = RecordingQualityPage(self.project)
        self.recording_page.settings_changed.connect(self._on_recording_page_changed)
        self.pages.addWidget(self.recording_page)

        self.hotkeys_page = HotkeysPage(self.project)
        self.hotkeys_page.hotkeys_changed.connect(self._bind_hotkeys)
        self.pages.addWidget(self.hotkeys_page)

        self.settings_page = AppSettingsPage(self.project)
        self.settings_page.theme_changed.connect(self._apply_theme)
        self.settings_page.language_changed.connect(self._apply_language)
        self.settings_page.settings_changed.connect(self._refresh_all_ui)
        self.settings_page.status_message.connect(self._set_status)
        self.settings_page.open_advanced_stream_requested.connect(lambda: self._open_settings(0))
        self.settings_page.toggle_remote_requested.connect(self._toggle_remote_server)
        self.theme_combo = self.settings_page.theme_combo
        self.stats_panel = self.settings_page.stats_panel
        self.pages.addWidget(self.settings_page)

        from pyobs.ui.plugins_page import PluginsHubPage

        self.plugins_page = PluginsHubPage(self.project, self.plugin_manager, self.chat_manager)
        self.plugins_page.status_message.connect(self._set_status)
        self.plugins_page.plugins_changed.connect(lambda: save_project(self.project))
        self.plugins_page.stream_pack_requested.connect(self._install_stream_pack)
        self.plugins_page.macro_triggered.connect(self._run_macro_by_id)
        self.plugins_page.game_hud_toggled.connect(self._toggle_game_hud)
        self.plugins_page.add_chat_layer_requested.connect(lambda: self._add_quick_overlay(SourceType.CHAT))
        self.plugins_page.add_input_layer_requested.connect(lambda: self._add_quick_overlay(SourceType.INPUT_OVERLAY))
        self.plugins_page.vertical_record_toggled.connect(self._toggle_vertical_record)
        self.plugins_page.vertical_stream_toggled.connect(self._toggle_vertical_stream)
        self.plugins_page.studio_pack_imported.connect(self._import_studio_pack)
        self.pages.addWidget(self.plugins_page)

        right_lay.addWidget(self.pages, 1)

        # Clean slim bottom toast bar
        toast_bar = QFrame()
        toast_bar.setFixedHeight(30)
        toast_bar.setStyleSheet("background-color: #0d101a; border-top: 1px solid #222a3d;")
        t_lay = QHBoxLayout(toast_bar)
        t_lay.setContentsMargins(18, 0, 18, 0)
        self.lbl_status_msg = QLabel("Ready — right-click anything for quick options • Ctrl+F10 replay • Ctrl+F9 record • Ctrl+F7 Discord copy")
        self.lbl_status_msg.setStyleSheet("color: #8e99b3; font-size: 11px; background: transparent;")
        self.lbl_live = QLabel("● OFFLINE")
        self.lbl_live.setStyleSheet("color: #6b7285; font-size: 11px; font-weight: 700; background: transparent;")
        self.lbl_cpu = QLabel("CPU 0%")
        self.lbl_cpu.setStyleSheet("color: #7c87a3; font-size: 11px; background: transparent;")
        t_lay.addWidget(self.lbl_status_msg, 1)
        t_lay.addWidget(self.lbl_live)
        t_lay.addSpacing(12)
        t_lay.addWidget(self.lbl_cpu)
        right_lay.addWidget(toast_bar)

        root_lay.addWidget(sidebar)
        root_lay.addWidget(right_wrap, 1)
        self.setCentralWidget(root_w)

    # ------------------------------------------------------------------
    # Page 0: Clean, User-Friendly Live Studio (Zero OBS Clutter!)
    # ------------------------------------------------------------------
    def _build_live_studio_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(22, 16, 22, 16)
        lay.setSpacing(12)

        # Friendly header bar
        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        title = QLabel("Live Studio")
        title.setObjectName("pageTitle")
        hdr.addWidget(title)

        hdr.addStretch(1)

        self.quality_combo = QComboBox()
        self.quality_combo.setMinimumWidth(190)
        for qk, info in QUALITY_MODE_PRESETS.items():
            self.quality_combo.addItem(info["label"], qk)
        self.quality_combo.currentIndexChanged.connect(self._on_quality_mode_changed)
        hdr.addWidget(self.quality_combo)

        self.btn_studio_mode = QPushButton("Dual Stage")
        self.btn_studio_mode.setCheckable(True)
        self.btn_studio_mode.setChecked(self.project.studio_mode)
        self.btn_studio_mode.clicked.connect(self.set_studio_mode)
        hdr.addWidget(self.btn_studio_mode)

        self.btn_vertical = QPushButton("9:16")
        self.btn_vertical.setCheckable(True)
        self.btn_vertical.setChecked(self.project.video.vertical_mode)
        self.btn_vertical.setToolTip("Switch between 16:9 widescreen and 9:16 TikTok/Shorts")
        self.btn_vertical.clicked.connect(self._toggle_vertical_mode)
        hdr.addWidget(self.btn_vertical)

        self.btn_update_pill = QPushButton("⬇  Update Available")
        self.btn_update_pill.setObjectName("accentActionBtn")
        self.btn_update_pill.setToolTip("Download and install the latest Studio One update directly from GitHub")
        self.btn_update_pill.setVisible(False)
        self.btn_update_pill.clicked.connect(self.open_update_dialog)
        hdr.addWidget(self.btn_update_pill)

        self.btn_drawer = QPushButton("⊞  Scenes && Layers")
        self.btn_drawer.setCheckable(True)
        self.btn_drawer.setChecked(True)
        self.btn_drawer.clicked.connect(lambda c: self.studio_drawer.setVisible(c))
        hdr.addWidget(self.btn_drawer)
        lay.addLayout(hdr)

        # Main Stage + Clean Collapsible Scenes/Layers Drawer
        mid = QHBoxLayout()
        mid.setSpacing(14)

        # Center clean canvas area
        stage_col = QVBoxLayout()
        stage_col.setSpacing(10)

        vp_row = QHBoxLayout()
        vp_row.setSpacing(10)

        self.preview_panel = QFrame()
        self.preview_panel.setObjectName("settingsCardBox")
        prev_lay = QVBoxLayout(self.preview_panel)
        prev_lay.setContentsMargins(4, 4, 4, 4)
        prev_lay.setSpacing(0)

        self.preview_header = QLabel("PREVIEW")
        self.preview_header.setObjectName("viewportHeaderPreview")
        self.preview_header.setAlignment(Qt.AlignmentFlag.AlignCenter)
        prev_lay.addWidget(self.preview_header)

        self.preview_canvas = BroadcastCanvasWidget(interactive=True)
        self.preview_canvas.source_selected.connect(self._on_canvas_source_selected)
        self.preview_canvas.source_transformed.connect(self._on_canvas_source_transformed)
        self.preview_canvas.action_requested.connect(self._handle_source_action)
        self.preview_canvas.canvas_action_requested.connect(self._handle_canvas_action)
        prev_lay.addWidget(self.preview_canvas, 1)

        self.studio_mid_panel = QFrame()
        self.studio_mid_panel.setObjectName("settingsCardBox")
        self.studio_mid_panel.setFixedWidth(122)
        m_lay = QVBoxLayout(self.studio_mid_panel)
        m_lay.setContentsMargins(8, 16, 8, 16)
        m_lay.setSpacing(10)
        m_lay.addStretch(1)
        self.btn_studio_transition = QPushButton("Transition ➔")
        self.btn_studio_transition.setObjectName("accentActionBtn")
        self.btn_studio_transition.clicked.connect(self.trigger_studio_transition)
        self.btn_studio_cut = QPushButton("Cut")
        self.btn_studio_cut.clicked.connect(self._trigger_quick_cut)
        self.chk_swap_scenes = QCheckBox("Swap")
        self.chk_swap_scenes.setChecked(True)
        m_lay.addWidget(self.btn_studio_transition)
        m_lay.addWidget(self.btn_studio_cut)
        m_lay.addWidget(self.chk_swap_scenes)
        m_lay.addStretch(1)

        self.program_panel = QFrame()
        self.program_panel.setObjectName("settingsCardBox")
        prog_lay = QVBoxLayout(self.program_panel)
        prog_lay.setContentsMargins(4, 4, 4, 4)
        prog_lay.setSpacing(0)
        self.program_header = QLabel("LIVE OUTPUT")
        self.program_header.setObjectName("viewportHeaderProgram")
        self.program_header.setAlignment(Qt.AlignmentFlag.AlignCenter)
        prog_lay.addWidget(self.program_header)
        self.program_canvas = BroadcastCanvasWidget(interactive=False)
        prog_lay.addWidget(self.program_canvas, 1)

        vp_row.addWidget(self.preview_panel, 1)
        vp_row.addWidget(self.studio_mid_panel)
        vp_row.addWidget(self.program_panel, 1)
        stage_col.addLayout(vp_row, 1)

        # Big, Simple, Friendly Action Bar under the preview!
        act_card = QFrame()
        act_card.setObjectName("settingsCardBox")
        act_lay = QHBoxLayout(act_card)
        act_lay.setContentsMargins(14, 10, 14, 10)
        act_lay.setSpacing(10)

        self.btn_record = QPushButton("⏺  Record")
        self.btn_record.setObjectName("accentActionBtn")
        self.btn_record.setToolTip("Start / stop recording (Ctrl+F9) • Right-click for folder & quality presets")
        self.btn_record.clicked.connect(self.toggle_recording)
        self.btn_record.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.btn_record.customContextMenuRequested.connect(self._show_record_btn_menu)

        self.btn_pause_rec = QPushButton("⏸")
        self.btn_pause_rec.setObjectName("toolBtn")
        self.btn_pause_rec.setFixedSize(36, 36)
        self.btn_pause_rec.setVisible(False)
        self.btn_pause_rec.clicked.connect(self._toggle_pause_recording)

        self.btn_replay = QPushButton(f"⏪  Replay ({self.project.recording.replay_buffer_seconds}s)")
        self.btn_replay.setToolTip("Start / save instant replay (Ctrl+F10) • Right-click to pick replay length")
        self.btn_replay.clicked.connect(self.handle_replay_button)
        self.btn_replay.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.btn_replay.customContextMenuRequested.connect(self._show_replay_btn_menu)

        self.btn_stop_replay = QPushButton("✕")
        self.btn_stop_replay.setObjectName("toolBtn")
        self.btn_stop_replay.setFixedSize(30, 36)
        self.btn_stop_replay.setVisible(False)
        self.btn_stop_replay.setToolTip("Turn off Replay Buffer")
        self.btn_stop_replay.clicked.connect(self._stop_replay_buffer)

        self.btn_copy_discord = QPushButton("📋  Copy for Discord")
        self.btn_copy_discord.setToolTip("Compress last clip under Discord limit & copy to clipboard (Ctrl+F7)")
        self.btn_copy_discord.clicked.connect(self.copy_last_clip_for_discord)

        self.btn_snapshot = QPushButton("📸  Snap")
        self.btn_snapshot.setToolTip("Take PNG screenshot (Ctrl+F11)")
        self.btn_snapshot.clicked.connect(self.take_snapshot)

        self.btn_virtual_cam = QPushButton("📷  Virtual Cam")
        self.btn_virtual_cam.setToolTip("Send Studio One directly into Discord, Zoom, Meet, or Teams as a webcam")
        self.btn_virtual_cam.clicked.connect(self.toggle_virtual_cam)

        self.btn_stream = QPushButton("📡  Go Live")
        self.btn_stream.setObjectName("primaryStreamBtn")
        self.btn_stream.clicked.connect(self.toggle_streaming)

        self.btn_compress = QPushButton("🗜  Compress")
        self.btn_compress.clicked.connect(lambda: self.open_compressor_dialog(self.outputs.last_recording_path))

        for w in (
            self.btn_record, self.btn_pause_rec, self.btn_replay, self.btn_stop_replay,
            self.btn_copy_discord, self.btn_snapshot, self.btn_compress,
        ):
            act_lay.addWidget(w)
        act_lay.addStretch(1)
        act_lay.addWidget(self.btn_virtual_cam)
        act_lay.addWidget(self.btn_stream)
        stage_col.addWidget(act_card)

        # Right collapsible Scenes & Layers Drawer (clean, calm, optional!)
        self.studio_drawer = QFrame()
        self.studio_drawer.setObjectName("settingsCardBox")
        self.studio_drawer.setFixedWidth(268)
        d_lay = QVBoxLayout(self.studio_drawer)
        d_lay.setContentsMargins(12, 12, 12, 12)
        d_lay.setSpacing(8)

        # Scenes section
        sc_hdr = QHBoxLayout()
        sc_t = QLabel("SCENES")
        sc_t.setObjectName("sectionTitle")
        b_add_sc = QPushButton("+ New")
        b_add_sc.setObjectName("toolBtn")
        b_add_sc.clicked.connect(self._add_scene)
        sc_hdr.addWidget(sc_t)
        sc_hdr.addStretch(1)
        sc_hdr.addWidget(b_add_sc)
        d_lay.addLayout(sc_hdr)

        self.scenes_list = QListWidget()
        self.scenes_list.setMaximumHeight(140)
        self.scenes_list.setToolTip("Click to switch scene • Right-click to rename, duplicate, reorder, or delete")
        self.scenes_list.itemClicked.connect(self._on_scene_clicked)
        self.scenes_list.itemDoubleClicked.connect(self._on_scene_double_clicked)
        self.scenes_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.scenes_list.customContextMenuRequested.connect(self._show_scenes_context_menu)
        d_lay.addWidget(self.scenes_list)

        # Quick transition row
        tr_row = QHBoxLayout()
        self.trans_combo = QComboBox()
        for lbl, val in TRANSITION_LABELS:
            self.trans_combo.addItem(lbl, val)
        self.trans_combo.currentIndexChanged.connect(self._on_transition_changed)
        self.trans_dur_spin = QSpinBox()
        self.trans_dur_spin.setRange(50, 5000)
        self.trans_dur_spin.setSingleStep(50)
        self.trans_dur_spin.setSuffix(" ms")
        self.trans_dur_spin.setFixedWidth(82)
        self.trans_dur_spin.valueChanged.connect(self._on_transition_changed)
        tr_row.addWidget(self.trans_combo, 1)
        tr_row.addWidget(self.trans_dur_spin)
        d_lay.addLayout(tr_row)

        # Layers section
        ly_hdr = QHBoxLayout()
        ly_t = QLabel("LAYERS")
        ly_t.setObjectName("sectionTitle")
        b_add_ly = QPushButton("+ Add")
        b_add_ly.setObjectName("toolBtn")
        b_add_ly.clicked.connect(self._add_source)
        ly_hdr.addWidget(ly_t)
        ly_hdr.addStretch(1)
        ly_hdr.addWidget(b_add_ly)
        d_lay.addLayout(ly_hdr)

        self.sources_list = QListWidget()
        self.sources_list.setObjectName("sourcesList")
        self.sources_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.sources_list.setToolTip("Double-click for properties • Right-click any layer for effects, transform, order & more")
        self.sources_list.currentRowChanged.connect(self._on_source_row_changed)
        self.sources_list.itemDoubleClicked.connect(
            lambda _: self._handle_source_action("properties", self._selected_source_id)
        )
        self.sources_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.sources_list.customContextMenuRequested.connect(self._show_sources_context_menu)
        d_lay.addWidget(self.sources_list, 1)

        ly_btns = QHBoxLayout()
        ly_btns.setSpacing(4)
        for txt, tip, cb in (
            ("⚙", "Properties", lambda: self._handle_source_action("properties", self._selected_source_id)),
            ("✨", "Effects & Chroma Key", lambda: self._handle_source_action("filters", self._selected_source_id)),
            ("Fit", "Fit to screen", lambda: self._handle_source_action("fit_screen", self._selected_source_id)),
            ("▲", "Bring forward", lambda: self._handle_source_action("move_up", self._selected_source_id)),
            ("▼", "Send backward", lambda: self._handle_source_action("move_down", self._selected_source_id)),
            ("🗑", "Delete layer", lambda: self._handle_source_action("remove", self._selected_source_id)),
        ):
            b = QPushButton(txt)
            b.setObjectName("toolBtn")
            b.setToolTip(tip)
            b.clicked.connect(cb)
            ly_btns.addWidget(b)
        d_lay.addLayout(ly_btns)

        mid.addLayout(stage_col, 1)
        mid.addWidget(self.studio_drawer)
        lay.addLayout(mid, 1)
        return page

    # ------------------------------------------------------------------
    # System Tray Icon (Crust-style quick menu near the clock!)
    # ------------------------------------------------------------------
    def _setup_system_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(_make_app_icon(), self)
        tray.setToolTip(f"{__app_name__} v{__version__}")
        menu = QMenu(self)
        self._tray_menu = menu
        menu.addAction("Open Studio One", self._restore_window)
        menu.addSeparator()
        menu.addAction("Save Replay", self.handle_replay_button)
        menu.addAction("Start / Stop Recording", self.toggle_recording)
        menu.addAction("Copy Last Clip for Discord", self.copy_last_clip_for_discord)
        menu.addAction("Take Screenshot", self.take_snapshot)
        menu.addSeparator()
        menu.addAction("Quit", self.close)
        tray.setContextMenu(menu)
        tray.activated.connect(lambda reason: self._restore_window() if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
        tray.show()
        self._tray = tray

    def _restore_window(self) -> None:
        self.showNormal()
        self.activateWindow()
        self.raise_()

    def _switch_page(self, index: int) -> None:
        if index != 1:
            self.clips_page.close_trimmer_if_open()
        self.pages.setCurrentIndex(index)
        if 0 <= index < len(self._nav_buttons):
            self._nav_buttons[index].setChecked(True)
        if index == 1:
            self.clips_page.refresh()
        elif index == 2:
            self.screenshots_page.refresh()
        elif index == 4:
            self.recording_page.sync_from_project()
        elif index == 5:
            self.hotkeys_page.sync_from_project()
        elif index == 6:
            self.settings_page.sync_from_project()

    def _set_status(self, msg: str) -> None:
        self.lbl_status_msg.setText(msg)

    def _play_chime(self) -> None:
        if self.project.recording.notification_sounds:
            try:
                self.mixer.soundboard.trigger_raw_pcm(synthesize_builtin_sfx("chime", self.mixer.sample_rate), volume=0.45)
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Output Path Helpers (with Crust-style Game Folder Sorting)
    # ------------------------------------------------------------------
    def _next_output_dir(self) -> str:
        base = self.project.recording.output_dir or default_recordings_dir()
        if self.project.recording.sort_by_game:
            cat = detect_foreground_category()
            target = os.path.join(base, cat)
            os.makedirs(target, exist_ok=True)
            return target
        os.makedirs(base, exist_ok=True)
        return base

    # ------------------------------------------------------------------
    # Theme, Quality Mode, Voice FX
    # ------------------------------------------------------------------
    def _apply_theme(self, theme_key: str) -> None:
        self.project.theme = theme_key
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(get_theme_qss(theme_key))

    def _on_theme_changed(self) -> None:
        self._apply_theme(str(self.theme_combo.currentData() or "ember"))

    def _on_quality_mode_changed(self) -> None:
        qk = str(self.quality_combo.currentData())
        if qk and qk != self.project.video.quality_mode:
            self.project.apply_quality_mode(qk)
            self.recording_page.sync_from_project()
            self._sync_canvas_scene()
            self._set_status(f"Quality → {QUALITY_MODE_PRESETS.get(qk, {}).get('label', qk)}")

    def _on_recording_page_changed(self) -> None:
        self._refresh_quality_combo()
        self._sync_canvas_scene()
        self._update_output_buttons()

    def _toggle_vertical_mode(self, enabled: bool) -> None:
        self._push_undo_state()
        self.project.video.vertical_mode = bool(enabled)
        self.project.apply_quality_mode(self.project.video.quality_mode)
        self.recording_page.sync_from_project()
        self._sync_canvas_scene()

    def _on_voice_changed(self) -> None:
        self._update_voice_pill()
        vc = self.project.voice_changer
        info = VOICE_PRESET_MAP.get(vc.preset)
        if vc.enabled and info:
            self._set_status(f"Voice Changer Active: {info[2]} {info[1]}")
        else:
            self._set_status("Voice Changer Bypassed (Normal)")

    def toggle_voice_changer(self) -> None:
        vc = self.project.voice_changer
        vc.enabled = not vc.enabled
        if vc.enabled and vc.preset == "normal":
            vc.preset = "studio_host"
        self.voice_panel.sync_from_config(vc)
        self._on_voice_changed()

    def _update_voice_pill(self) -> None:
        vc = self.project.voice_changer
        info = VOICE_PRESET_MAP.get(vc.preset)
        if vc.enabled and info:
            self.btn_voice_pill.setText(f"{info[2]} {info[1]}")
            self.btn_voice_pill.setObjectName("voicePillOn")
        else:
            self.btn_voice_pill.setText("🎙 Voice FX: Off")
            self.btn_voice_pill.setObjectName("voicePillOff")
        self.btn_voice_pill.style().unpolish(self.btn_voice_pill)
        self.btn_voice_pill.style().polish(self.btn_voice_pill)

    # ------------------------------------------------------------------
    # Hotkeys & Undo/Redo
    # ------------------------------------------------------------------
    def _bind_hotkeys(self) -> None:
        for sc in self._shortcuts:
            sc.setEnabled(False)
            sc.deleteLater()
        self._shortcuts.clear()

        hk = self.project.hotkeys
        bindings = [
            ("toggle_recording", hk.toggle_recording, self.toggle_recording),
            ("toggle_streaming", hk.toggle_streaming, self.toggle_streaming),
            ("toggle_studio_mode", hk.toggle_studio_mode, lambda: self.set_studio_mode(not self.project.studio_mode)),
            ("trigger_transition", hk.trigger_transition, self.trigger_studio_transition),
            ("mute_all", hk.mute_all, self.audio_mixer_widget.toggle_mute_all),
            ("save_replay", hk.save_replay, self.handle_replay_button),
            ("take_snapshot", hk.take_snapshot, self.take_snapshot),
            ("copy_for_discord", hk.copy_for_discord, self.copy_last_clip_for_discord),
            ("toggle_voice_changer", hk.toggle_voice_changer, self.toggle_voice_changer),
        ]
        global_map: Dict[str, str] = {}
        for action_id, seq_str, slot in bindings:
            if seq_str:
                sc = QShortcut(QKeySequence(seq_str), self)
                sc.activated.connect(slot)
                self._shortcuts.append(sc)
                global_map[action_id] = seq_str

        # Local-only editor shortcuts
        for seq_str, slot in (("Ctrl+Z", self.undo), ("Ctrl+Y", self.redo), ("Ctrl+S", self._save_project_now)):
            sc = QShortcut(QKeySequence(seq_str), self)
            sc.activated.connect(slot)
            self._shortcuts.append(sc)

        # Per-pad Soundboard hotkeys (both in-app and OS-level global!)
        for pad in self.project.soundboard:
            phk = (getattr(pad, "hotkey", "") or "").strip()
            if phk:
                act_id = f"pad:{pad.id}"
                global_map[act_id] = phk
                sc = QShortcut(QKeySequence(phk), self)
                sc.activated.connect(lambda p=pad: self._trigger_soundpad_with_toast(p))
                self._shortcuts.append(sc)

        self._global_hotkeys.set_bindings(global_map)

    def _show_toast(self, message: str, accent_color: str = "#f97316") -> None:
        if not bool(getattr(self.project.recording, "show_floating_toast", True)):
            return
        if os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
            return
        try:
            self._toast.show_toast(message, accent_color=accent_color)
        except Exception:
            pass

    def _trigger_soundpad_with_toast(self, pad) -> None:
        self.mixer.trigger_soundpad(pad)
        icon = getattr(pad, "emoji", "") or "🔊"
        self._set_status(f"Soundboard: {icon} {pad.name}")
        self._show_toast(f"{icon}  {pad.name}", accent_color=getattr(pad, "color", "#f97316"))

    def _on_global_hotkey(self, action_id: str) -> None:
        if action_id.startswith("pad:"):
            pid = action_id[4:]
            pad = next((p for p in self.project.soundboard if p.id == pid), None)
            if pad is not None:
                self._trigger_soundpad_with_toast(pad)
            return

        dispatch = {
            "toggle_recording": (self.toggle_recording, "⏺  Recording toggled", "#f97316"),
            "toggle_streaming": (self.toggle_streaming, "📡  Stream toggled", "#ef4444"),
            "toggle_studio_mode": (lambda: self.set_studio_mode(not self.project.studio_mode), "⊞  Dual Stage toggled", "#38bdf8"),
            "trigger_transition": (self.trigger_studio_transition, "⇄  Scene Transition", "#38bdf8"),
            "mute_all": (self.audio_mixer_widget.toggle_mute_all, "🔇  Audio Mute toggled", "#eab308"),
            "save_replay": (self.handle_replay_button, "⏪  Replay triggered!", "#a855f7"),
            "take_snapshot": (self.take_snapshot, "📸  Screenshot saved!", "#22c55e"),
            "copy_for_discord": (self.copy_last_clip_for_discord, "📋  Copying clip for Discord...", "#5865f2"),
            "toggle_voice_changer": (self.toggle_voice_changer, "🎙  Voice Changer toggled", "#ec4899"),
        }
        entry = dispatch.get(action_id)
        if entry is not None:
            fn, toast_msg, color = entry
            fn()
            self._show_toast(toast_msg, accent_color=color)

    def _poll_auto_game_replay(self) -> None:
        want_replay = bool(getattr(self.project.recording, "auto_replay_on_game", False))
        sw_cfg = getattr(self.project, "auto_switcher", None)
        want_switch = bool(sw_cfg and sw_cfg.enabled)
        if not want_replay and not want_switch:
            return
        from pyobs.core.clips import detect_active_game

        game = detect_active_game()
        if want_replay:
            if game:
                if not self.replay_buffer.is_active:
                    self.replay_buffer.duration_sec = self.project.recording.replay_buffer_seconds
                    self.replay_buffer.start(self.project.video)
                    self._auto_replay_started_by_watcher = True
                    self._last_detected_game = game
                    self._update_output_buttons()
                    self._set_status(f"Auto-Replay ON for {game}")
                    self._show_toast(f"🎮  {game} detected — Replay Buffer ON", accent_color="#22c55e")
            elif self._auto_replay_started_by_watcher and self.replay_buffer.is_active:
                self.replay_buffer.stop()
                self._auto_replay_started_by_watcher = False
                self._update_output_buttons()
                self._set_status(f"Auto-Replay paused ({self._last_detected_game or 'Game'} closed)")

        if want_switch and sw_cfg is not None:
            is_in_game = bool(game)
            if is_in_game != self._last_switcher_game_state:
                self._last_switcher_game_state = is_in_game
                target_name = sw_cfg.game_scene_name if is_in_game else sw_cfg.idle_scene_name
                if target_name and self._switch_scene_by_name(target_name):
                    self._show_toast(f"🎬  Auto-switched → {target_name}", accent_color="#53fc18")

    def _push_undo_state(self) -> None:
        snap = {
            "scenes": [s.to_dict() for s in self.project.scenes],
            "prog": self.project.active_program_scene_id,
            "prev": self.project.active_preview_scene_id,
        }
        self._undo_stack.append(snap)
        if len(self._undo_stack) > 35:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    def _apply_snapshot(self, snap: Dict[str, Any]) -> None:
        self.project.scenes = [SceneConfig.from_dict(d) for d in snap["scenes"]]
        self.project.active_program_scene_id = snap["prog"]
        self.project.active_preview_scene_id = snap["prev"]
        self.compositor.prune_unused_sources()
        self._refresh_all_ui()

    def undo(self) -> None:
        if not self._undo_stack:
            return
        self._redo_stack.append(
            {"scenes": [s.to_dict() for s in self.project.scenes], "prog": self.project.active_program_scene_id, "prev": self.project.active_preview_scene_id}
        )
        self._apply_snapshot(self._undo_stack.pop())

    def redo(self) -> None:
        if not self._redo_stack:
            return
        self._undo_stack.append(
            {"scenes": [s.to_dict() for s in self.project.scenes], "prog": self.project.active_program_scene_id, "prev": self.project.active_preview_scene_id}
        )
        self._apply_snapshot(self._redo_stack.pop())

    # ------------------------------------------------------------------
    # Scene / Layer Sync & CRUD
    # ------------------------------------------------------------------
    def _editable_scene(self) -> Optional[SceneConfig]:
        sid = self.project.active_preview_scene_id if self.project.studio_mode else self.project.active_program_scene_id
        return self.project.get_scene(sid)

    def _refresh_all_ui(self) -> None:
        self._refresh_scenes_list()
        self._refresh_sources_list()
        self._refresh_transition_controls()
        self._refresh_quality_combo()
        self._sync_canvas_scene()

    def _refresh_quality_combo(self) -> None:
        self.quality_combo.blockSignals(True)
        idx = self.quality_combo.findData(self.project.video.quality_mode)
        if idx >= 0:
            self.quality_combo.setCurrentIndex(idx)
        self.quality_combo.blockSignals(False)

    def _sync_canvas_scene(self) -> None:
        self.preview_canvas.set_scene(self._editable_scene(), self.project.video.canvas_width, self.project.video.canvas_height)
        self.preview_canvas.set_selected_source(self._selected_source_id)

    def _refresh_scenes_list(self) -> None:
        self.scenes_list.blockSignals(True)
        self.scenes_list.clear()
        editable_id = self.project.active_preview_scene_id if self.project.studio_mode else self.project.active_program_scene_id
        sel_row = 0
        for idx, sc in enumerate(self.project.scenes):
            badges = []
            if sc.id == self.project.active_program_scene_id:
                badges.append("LIVE")
            if self.project.studio_mode and sc.id == self.project.active_preview_scene_id:
                badges.append("PRV")
            suffix = f"  [{'/'.join(badges)}]" if badges else ""
            item = QListWidgetItem(f"{sc.name}{suffix}")
            item.setData(Qt.ItemDataRole.UserRole, sc.id)
            self.scenes_list.addItem(item)
            if sc.id == editable_id:
                sel_row = idx
        if self.scenes_list.count() > 0:
            self.scenes_list.setCurrentRow(sel_row)
        self.scenes_list.blockSignals(False)

    def _refresh_sources_list(self) -> None:
        scene = self._editable_scene()
        self.sources_list.blockSignals(True)
        self.sources_list.clear()
        sel_row = -1
        if scene is not None:
            for row_idx, src in enumerate(reversed(scene.sources)):
                item = QListWidgetItem()
                item.setData(Qt.ItemDataRole.UserRole, src.id)
                row_w = _SourceRowWidget(
                    src,
                    on_toggle_vis=lambda sid: self._handle_source_action("toggle_visible", sid),
                    on_toggle_lock=lambda sid: self._handle_source_action("toggle_lock", sid),
                )
                item.setSizeHint(QSize(0, 30))
                self.sources_list.addItem(item)
                self.sources_list.setItemWidget(item, row_w)
                if src.id == self._selected_source_id:
                    sel_row = row_idx
        if sel_row >= 0:
            self.sources_list.setCurrentRow(sel_row)
        else:
            self._selected_source_id = ""
        self.sources_list.blockSignals(False)
        self.preview_canvas.set_selected_source(self._selected_source_id)

    def _refresh_transition_controls(self) -> None:
        t = self.project.transition
        self.trans_combo.blockSignals(True)
        idx = self.trans_combo.findData(t.transition_type)
        if idx >= 0:
            self.trans_combo.setCurrentIndex(idx)
        self.trans_combo.blockSignals(False)
        self.trans_dur_spin.blockSignals(True)
        self.trans_dur_spin.setValue(int(t.duration_ms))
        self.trans_dur_spin.blockSignals(False)

    def set_studio_mode(self, enabled: bool) -> None:
        self.project.studio_mode = bool(enabled)
        self.btn_studio_mode.blockSignals(True)
        self.btn_studio_mode.setChecked(self.project.studio_mode)
        self.btn_studio_mode.blockSignals(False)
        self._apply_studio_mode_layout()
        self._refresh_all_ui()

    def _apply_studio_mode_layout(self) -> None:
        is_studio = self.project.studio_mode
        self.studio_mid_panel.setVisible(is_studio)
        self.program_panel.setVisible(is_studio)
        self.preview_header.setVisible(is_studio)

    def _on_transition_changed(self) -> None:
        self.project.transition.transition_type = str(self.trans_combo.currentData())
        self.project.transition.duration_ms = int(self.trans_dur_spin.value())

    def trigger_studio_transition(self) -> None:
        if self.project.studio_mode:
            self.compositor.transition_preview_to_program(swap=self.chk_swap_scenes.isChecked())
        elif len(self.project.scenes) > 1:
            ids = [s.id for s in self.project.scenes]
            cur = ids.index(self.project.active_program_scene_id) if self.project.active_program_scene_id in ids else 0
            self.compositor.trigger_transition(ids[(cur + 1) % len(ids)])
        self._refresh_all_ui()

    def _trigger_quick_cut(self) -> None:
        if self.project.studio_mode:
            old_prog = self.project.active_program_scene_id
            self.compositor.trigger_transition(self.project.active_preview_scene_id, transition_type=TransitionType.CUT.value, duration_ms=0)
            if self.chk_swap_scenes.isChecked() and old_prog:
                self.project.active_preview_scene_id = old_prog
            self._refresh_all_ui()

    def _on_scene_clicked(self, item: QListWidgetItem) -> None:
        sid = str(item.data(Qt.ItemDataRole.UserRole))
        if self.project.studio_mode:
            self.project.active_preview_scene_id = sid
        else:
            self.compositor.trigger_transition(sid)
            self.project.active_preview_scene_id = sid
        self._selected_source_id = ""
        self._refresh_all_ui()

    def _on_scene_double_clicked(self, item: QListWidgetItem) -> None:
        if self.project.studio_mode:
            self.project.active_preview_scene_id = str(item.data(Qt.ItemDataRole.UserRole))
            self.trigger_studio_transition()

    def _add_scene(self) -> None:
        name, ok = QInputDialog.getText(self, "New Scene", "Scene name:", text=f"Scene {len(self.project.scenes) + 1}")
        if not ok or not name.strip():
            return
        self._push_undo_state()
        sc = SceneConfig(name=name.strip())
        self.project.scenes.append(sc)
        if self.project.studio_mode:
            self.project.active_preview_scene_id = sc.id
        else:
            self.compositor.trigger_transition(sc.id)
        self._refresh_all_ui()

    def _show_scenes_context_menu(self, pos) -> None:
        item = self.scenes_list.itemAt(pos)
        menu = QMenu(self)
        if item is None:
            act_new = menu.addAction("+  New Scene...")
            chosen = menu.exec(self.scenes_list.mapToGlobal(pos))
            if chosen == act_new:
                self._add_scene()
            return

        sid = str(item.data(Qt.ItemDataRole.UserRole))
        idx = next((i for i, s in enumerate(self.project.scenes) if s.id == sid), -1)
        if idx < 0:
            return
        sc = self.project.scenes[idx]

        act_switch = menu.addAction("▶  Switch to Scene")
        menu.addSeparator()
        act_new = menu.addAction("+  New Scene...")
        act_dup = menu.addAction("⧉  Duplicate Scene")
        act_ren = menu.addAction("✎  Rename Scene...")
        menu.addSeparator()
        act_up = menu.addAction("▲  Move Up")
        act_dn = menu.addAction("▼  Move Down")
        act_up.setEnabled(idx > 0)
        act_dn.setEnabled(idx < len(self.project.scenes) - 1)
        menu.addSeparator()
        act_del = menu.addAction("🗑  Delete Scene")
        act_del.setEnabled(len(self.project.scenes) > 1)

        chosen = menu.exec(self.scenes_list.mapToGlobal(pos))
        if chosen == act_switch:
            self._on_scene_clicked(item)
        elif chosen == act_new:
            self._add_scene()
        elif chosen == act_dup:
            self._push_undo_state()
            d = copy.deepcopy(sc.to_dict())
            d.pop("id", None)
            d["name"] = f"{sc.name} (Copy)"
            for sdict in d.get("sources", []):
                sdict.pop("id", None)
            dup = SceneConfig.from_dict(d)
            self.project.scenes.insert(idx + 1, dup)
            self._refresh_all_ui()
            self._set_status(f"Duplicated scene → {dup.name}")
        elif chosen == act_ren:
            new_name, ok = QInputDialog.getText(self, "Rename Scene", "Scene name:", text=sc.name)
            if ok and new_name.strip():
                self._push_undo_state()
                sc.name = new_name.strip()
                self._refresh_scenes_list()
        elif chosen == act_up and idx > 0:
            self._push_undo_state()
            self.project.scenes[idx], self.project.scenes[idx - 1] = self.project.scenes[idx - 1], self.project.scenes[idx]
            self._refresh_scenes_list()
        elif chosen == act_dn and idx < len(self.project.scenes) - 1:
            self._push_undo_state()
            self.project.scenes[idx], self.project.scenes[idx + 1] = self.project.scenes[idx + 1], self.project.scenes[idx]
            self._refresh_scenes_list()
        elif chosen == act_del and len(self.project.scenes) > 1:
            self._push_undo_state()
            self.project.scenes.pop(idx)
            fallback_id = self.project.scenes[max(0, idx - 1)].id
            if self.project.active_program_scene_id == sid:
                self.project.active_program_scene_id = fallback_id
            if self.project.active_preview_scene_id == sid:
                self.project.active_preview_scene_id = fallback_id
            self.compositor.prune_unused_sources()
            self._refresh_all_ui()

    def _show_sources_context_menu(self, pos) -> None:
        item = self.sources_list.itemAt(pos)
        menu = QMenu(self)
        if item is None:
            def _add_c(parent_menu: QMenu, label: str, key: str) -> None:
                act = QAction(label, menu)
                act.triggered.connect(lambda: self._handle_canvas_action(key))
                parent_menu.addAction(act)

            _add_c(menu, "+  Add Source...", "add_source")
            q_menu = menu.addMenu("⚡  Quick Add Layer")
            _add_c(q_menu, "🖥  Display / Screen Capture", "quick_add:screen")
            _add_c(q_menu, "📷  Webcam / Camera", "quick_add:webcam")
            _add_c(q_menu, "🌐  Browser Source (Alerts / Chat)", "quick_add:browser")
            _add_c(q_menu, "▶  Video / Starting Soon", "quick_add:media")
            _add_c(q_menu, "T  Text Overlay", "quick_add:text")
            _add_c(q_menu, "🖼  Image / Logo", "quick_add:image")
            menu.exec(self.sources_list.mapToGlobal(pos))
            return

        sid = str(item.data(Qt.ItemDataRole.UserRole))
        self._selected_source_id = sid
        self.sources_list.setCurrentItem(item)
        scene = self._editable_scene()
        src = next((s for s in scene.sources if s.id == sid), None) if scene else None
        if src is None:
            return

        def _add(parent_menu: QMenu, label: str, action_key: str) -> None:
            act = QAction(label, menu)
            act.triggered.connect(lambda: self._handle_source_action(action_key, sid))
            parent_menu.addAction(act)

        if src.source_type == SourceType.BROWSER.value:
            _add(menu, "🔄  Reload Browser Page", "reload_browser")
            _add(menu, "🖱  Interact with Browser...", "interact_browser")
            menu.addSeparator()

        _add(menu, "⚙  Properties...", "properties")
        _add(menu, "✨  Filters && Effects...", "filters")
        fx_menu = menu.addMenu("⚡  Quick Add Effect")
        _add(fx_menu, "🟩  Green Screen (Chroma Key)", "quick_filter:chroma_key")
        _add(fx_menu, "⭕  Circle / Rounded Cam Mask", "quick_filter:shape_mask")
        _add(fx_menu, "🎨  Color Correction", "quick_filter:color_correction")
        _add(fx_menu, "🌫  Background Blur", "quick_filter:bg_blur")
        _add(fx_menu, "🎬  Cinematic Vignette", "quick_filter:vignette")
        _add(menu, "✎  Rename Layer...", "rename")
        menu.addSeparator()

        t_menu = menu.addMenu("📐  Transform")
        _add(t_menu, "Fit to Screen", "fit_screen")
        _add(t_menu, "Stretch to Screen", "stretch_screen")
        _add(t_menu, "Center on Screen", "center_screen")
        _add(t_menu, "Rotate 90° CW", "rotate_cw")
        _add(t_menu, "Rotate 90° CCW", "rotate_ccw")
        _add(t_menu, "Reset Transform", "reset_transform")

        o_menu = menu.addMenu("↕  Order")
        _add(o_menu, "Move Up", "move_up")
        _add(o_menu, "Move Down", "move_down")
        _add(o_menu, "Move to Top", "move_top")
        _add(o_menu, "Move to Bottom", "move_bottom")

        menu.addSeparator()
        _add(menu, "🔓  Unlock Layer" if src.locked else "🔒  Lock Layer", "toggle_lock")
        _add(menu, "🙈  Hide Layer" if src.visible else "👁  Show Layer", "toggle_visible")
        _add(menu, "⧉  Duplicate Layer", "duplicate")
        menu.addSeparator()
        _add(menu, "🗑  Remove Layer", "remove")

        menu.exec(self.sources_list.mapToGlobal(pos))

    def _show_voice_pill_menu(self, pos) -> None:
        menu = QMenu(self)
        vc = self.project.voice_changer
        for pid, label, emoji, _desc, _pitch in VOICE_PRESETS:
            active = (vc.enabled and vc.preset == pid) or (not vc.enabled and pid == "normal")
            prefix = "✓ " if active else "   "
            act = QAction(f"{prefix}{emoji}  {label}", menu)

            def _pick(_checked=False, preset_id=pid):
                self.project.voice_changer.preset = preset_id
                self.project.voice_changer.enabled = preset_id != "normal"
                self.voice_panel.sync_from_config(self.project.voice_changer)
                self._on_voice_changed()

            act.triggered.connect(_pick)
            menu.addAction(act)
        menu.addSeparator()
        act_test = menu.addAction("▶  Preview Current Voice")
        act_open = menu.addAction("🎙  Open Voice Changer Page")
        chosen = menu.exec(self.btn_voice_pill.mapToGlobal(pos))
        if chosen == act_test:
            self.mixer.preview_voice_preset(vc.preset)
        elif chosen == act_open:
            self._switch_page(3)

    def _show_replay_btn_menu(self, pos) -> None:
        menu = QMenu(self)
        cur_s = int(self.project.recording.replay_buffer_seconds)
        len_menu = menu.addMenu(f"⏱  Replay Length ({cur_s}s)")
        for sec in (15, 30, 60, 120, 300):
            lbl = f"{'✓ ' if sec == cur_s else '   '}{sec} seconds"
            act = QAction(lbl, menu)

            def _set_sec(_c=False, s=sec):
                self.project.recording.replay_buffer_seconds = s
                if self.replay_buffer.is_active:
                    self.replay_buffer.start(self.project.video, s)
                self.recording_page.sync_from_project()
                self._update_output_buttons()
                self._set_status(f"Replay buffer set to {s}s")

            act.triggered.connect(_set_sec)
            len_menu.addAction(act)
        menu.addSeparator()
        act_toggle = menu.addAction("💾  Save Replay Now" if self.replay_buffer.is_active else "▶  Start Replay Buffer")
        act_off = menu.addAction("✕  Turn Off Replay Buffer")
        act_off.setEnabled(self.replay_buffer.is_active)
        act_clips = menu.addAction("▶  Open Clips Gallery")
        chosen = menu.exec(self.btn_replay.mapToGlobal(pos))
        if chosen == act_toggle:
            self.handle_replay_button()
        elif chosen == act_off:
            self._stop_replay_buffer()
        elif chosen == act_clips:
            self._switch_page(1)

    def _show_record_btn_menu(self, pos) -> None:
        menu = QMenu(self)
        q_menu = menu.addMenu("⚡  Quality Mode")
        cur_q = self.project.video.quality_mode
        for qk, info in QUALITY_MODE_PRESETS.items():
            act = QAction(f"{'✓ ' if qk == cur_q else '   '}{info['label']}", menu)

            def _set_q(_c=False, key=qk):
                self.project.apply_quality_mode(key)
                self.recording_page.sync_from_project()
                self._refresh_quality_combo()
                self._sync_canvas_scene()
                self._set_status(f"Quality → {QUALITY_MODE_PRESETS.get(key, {}).get('label', key)}")

            act.triggered.connect(_set_q)
            q_menu.addAction(act)
        menu.addSeparator()
        act_fold = menu.addAction("📂  Open Recordings Folder")
        act_comp = menu.addAction("🗜  Open Video Compressor...")
        act_rec_pg = menu.addAction("🎚  Recording Settings")
        chosen = menu.exec(self.btn_record.mapToGlobal(pos))
        if chosen == act_fold:
            _open_folder(self.project.recording.output_dir or default_recordings_dir())
        elif chosen == act_comp:
            self.open_compressor_dialog(self.outputs.last_recording_path)
        elif chosen == act_rec_pg:
            self._switch_page(4)

    def _handle_canvas_action(self, action: str) -> None:
        if action == "add_source":
            self._add_source()
        elif action.startswith("quick_add:"):
            kind = action.split(":", 1)[1]
            self._quick_add_source(kind)
        elif action == "toggle_studio_mode":
            self.set_studio_mode(not self.project.studio_mode)
        elif action == "toggle_vertical":
            new_v = not self.project.video.vertical_mode
            self.btn_vertical.setChecked(new_v)
            self._toggle_vertical_mode(new_v)
        elif action == "take_snapshot":
            self.take_snapshot()
        elif action == "save_replay":
            self.handle_replay_button()
        elif action == "undo":
            self.undo()
        elif action == "redo":
            self.redo()

    def _quick_add_source(self, type_val: str) -> None:
        scene = self._editable_scene()
        if scene is None:
            return
        type_map = {
            "screen": (SourceType.SCREEN, "Display Capture"),
            "webcam": (SourceType.WEBCAM, "Webcam"),
            "browser": (SourceType.BROWSER, "Browser Alerts"),
            "media": (SourceType.MEDIA, "Video / Starting Soon"),
            "text": (SourceType.TEXT, "Text Overlay"),
            "image": (SourceType.IMAGE, "Image / Logo"),
        }
        entry = type_map.get(type_val)
        if entry is None:
            return
        stype, base_name = entry
        count = sum(1 for s in scene.sources if s.source_type == stype.value) + 1
        name = base_name if count == 1 else f"{base_name} {count}"
        self._create_and_configure_source(scene, stype, name)

    def _on_source_row_changed(self, row: int) -> None:
        item = self.sources_list.item(row)
        self._selected_source_id = str(item.data(Qt.ItemDataRole.UserRole)) if item else ""
        self.preview_canvas.set_selected_source(self._selected_source_id)

    def _on_canvas_source_selected(self, source_id: str) -> None:
        self._selected_source_id = source_id
        self.sources_list.blockSignals(True)
        matched = -1
        for i in range(self.sources_list.count()):
            if str(self.sources_list.item(i).data(Qt.ItemDataRole.UserRole)) == source_id:
                matched = i
                break
        if matched >= 0:
            self.sources_list.setCurrentRow(matched)
        else:
            self.sources_list.clearSelection()
        self.sources_list.blockSignals(False)

    def _on_canvas_source_transformed(self, source_id: str) -> None:
        scene = self._editable_scene()
        src = next((s for s in scene.sources if s.id == source_id), None) if scene else None
        if src:
            self._set_status(f"{src.name}  ({src.x:.0f}, {src.y:.0f})  {src.width:.0f}×{src.height:.0f}")

    def _add_source(self) -> None:
        scene = self._editable_scene()
        if scene is None:
            return
        dlg = AddSourceDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        stype, name = dlg.selected_source()
        self._create_and_configure_source(scene, stype, name)

    def _create_and_configure_source(self, scene: SceneConfig, stype: SourceType, name: str) -> None:
        self._push_undo_state()
        cw, ch = float(self.project.video.canvas_width), float(self.project.video.canvas_height)
        if stype in (SourceType.SCREEN, SourceType.COLOR):
            x, y, w, h = 0.0, 0.0, cw, ch
        elif stype == SourceType.TICKER:
            w, h = cw - 96.0, 74.0
            x, y = 48.0, ch - h - 36.0
        elif stype == SourceType.TIMER:
            w, h = min(760.0, cw * 0.5), 160.0
            x, y = (cw - w) / 2.0, (ch - h) / 2.0
        elif stype == SourceType.BROWSER:
            w, h = min(800.0, cw * 0.55), min(450.0, ch * 0.45)
            x, y = (cw - w) / 2.0, max(24.0, ch * 0.08)
        else:
            w, h = cw * 0.5, ch * 0.5
            x, y = (cw - w) / 2.0, (ch - h) / 2.0

        src = SourceConfig(name=name, source_type=stype.value, x=x, y=y, width=w, height=h, settings=SourceConfig.default_settings(stype))
        scene.sources.append(src)
        self._selected_source_id = src.id
        self._refresh_sources_list()
        if stype in (
            SourceType.IMAGE,
            SourceType.MEDIA,
            SourceType.TEXT,
            SourceType.COLOR,
            SourceType.WEBCAM,
            SourceType.TIMER,
            SourceType.TICKER,
            SourceType.SLIDESHOW,
            SourceType.BROWSER,
        ):
            res = SourcePropertiesDialog(src, self).exec()
            if res != QDialog.DialogCode.Accepted:
                if src in scene.sources:
                    scene.sources.remove(src)
                self.compositor.prune_unused_sources()
                self._selected_source_id = ""
                if self._undo_stack:
                    self._undo_stack.pop()
            self._refresh_sources_list()
            self._sync_canvas_scene()

    def _add_greenscreen_demo(self) -> None:
        scene = self._editable_scene()
        if scene is None:
            return
        chroma = FilterConfig.create_default(FilterType.CHROMA_KEY, name="Chroma Key (Green)")
        src = SourceConfig(
            name="Green Screen Host (Demo)",
            source_type=SourceType.TEST_PATTERN.value,
            x=1320.0, y=520.0, width=520.0, height=460.0,
            settings={"mode": "green_screen", "label": "CHROMA KEY DEMO", "show_clock": False},
            filters=[chroma],
        )
        scene.sources.append(src)
        self._selected_source_id = src.id
        self._refresh_sources_list()

    def _handle_source_action(self, action: str, source_id: str) -> None:
        scene = self._editable_scene()
        if scene is None or not source_id:
            return
        idx = next((i for i, s in enumerate(scene.sources) if s.id == source_id), -1)
        if idx < 0:
            return
        src = scene.sources[idx]
        cw, ch = float(self.project.video.canvas_width), float(self.project.video.canvas_height)
        if action not in ("properties", "filters", "rename", "reload_browser", "interact_browser"):
            self._push_undo_state()

        if action == "properties":
            SourcePropertiesDialog(src, self).exec()
        elif action == "filters":
            FiltersDialog(src, self).exec()
        elif action == "reload_browser":
            src.settings["reload_nonce"] = int(src.settings.get("reload_nonce", 0)) + 1
            be = self.compositor.get_source_backend(src.id)
            if be is not None and hasattr(be, "reload"):
                be.reload()
            self._set_status(f"🔄 Reloaded browser layer: {src.name}")
        elif action == "interact_browser":
            be = self.compositor.get_source_backend(src.id)
            if be is not None and hasattr(be, "open_interact_window") and be.open_interact_window():
                self._set_status(f"🖱 Interacting with {src.name}")
            else:
                self._set_status("Interactive Chromium view is starting — try again in a second")
        elif action == "rename":
            new_name, ok = QInputDialog.getText(self, "Rename Layer", "Layer name:", text=src.name)
            if ok and new_name.strip():
                self._push_undo_state()
                src.name = new_name.strip()
        elif action.startswith("quick_filter:"):
            ftype_str = action.split(":", 1)[1]
            try:
                ftype = FilterType(ftype_str)
                flt = FilterConfig.create_default(ftype)
                src.filters.append(flt)
                self._set_status(f"✨ Added {flt.name} to {src.name}")
            except Exception:
                pass
        elif action == "fit_screen":
            aspect = src.width / max(1.0, src.height)
            if cw / ch > aspect:
                src.height, src.width = ch, round(ch * aspect, 1)
            else:
                src.width, src.height = cw, round(cw / aspect, 1)
            src.x, src.y = round((cw - src.width) / 2.0, 1), round((ch - src.height) / 2.0, 1)
        elif action == "stretch_screen":
            src.x, src.y, src.width, src.height = 0.0, 0.0, cw, ch
        elif action == "center_screen":
            src.x, src.y = round((cw - src.width) / 2.0, 1), round((ch - src.height) / 2.0, 1)
        elif action == "rotate_cw":
            src.rotation = (src.rotation + 90.0) % 360.0
        elif action == "rotate_ccw":
            src.rotation = (src.rotation - 90.0) % 360.0
        elif action == "reset_transform":
            src.x, src.y, src.width, src.height, src.rotation, src.opacity = 0.0, 0.0, cw, ch, 0.0, 1.0
        elif action == "move_up" and idx < len(scene.sources) - 1:
            scene.sources[idx], scene.sources[idx + 1] = scene.sources[idx + 1], scene.sources[idx]
        elif action == "move_down" and idx > 0:
            scene.sources[idx], scene.sources[idx - 1] = scene.sources[idx - 1], scene.sources[idx]
        elif action == "move_top":
            scene.sources.append(scene.sources.pop(idx))
        elif action == "move_bottom":
            scene.sources.insert(0, scene.sources.pop(idx))
        elif action == "toggle_lock":
            src.locked = not src.locked
        elif action == "toggle_visible":
            src.visible = not src.visible
        elif action == "duplicate":
            d = copy.deepcopy(src.to_dict())
            d.pop("id", None)
            d["name"] = f"{src.name} (Copy)"
            d["x"] = src.x + 28.0
            d["y"] = src.y + 28.0
            dup = SourceConfig.from_dict(d)
            scene.sources.append(dup)
            self._selected_source_id = dup.id
        elif action == "remove":
            scene.sources.pop(idx)
            self.compositor.prune_unused_sources()
            self._selected_source_id = ""

        self._refresh_sources_list()
        self._sync_canvas_scene()

    # ------------------------------------------------------------------
    # Recording, Replay, Copy for Discord, Snapshot, Streaming & Compressor
    # ------------------------------------------------------------------
    def open_compressor_dialog(self, video_path: str = "", title: str = "Video Compressor — Discord or Normal") -> None:
        VideoCompressorDialog(video_path=video_path, title=title, parent=self, project=self.project).exec()

    def copy_last_clip_for_discord(self) -> None:
        target = self.outputs.last_recording_path
        if not target or not os.path.isfile(target):
            clips = scan_clips(self.project.recording.output_dir or default_recordings_dir(), generate_thumbs=False)
            target = clips[0].path if clips else ""
        if not target:
            self._set_status("No clips found yet — record or save a replay first!")
            return
        self.clips_page.copy_for_discord(target)

    def toggle_recording(self) -> None:
        if self.outputs.is_recording:
            if not self.btn_record.isEnabled():
                return
            self.btn_record.setEnabled(False)
            self.btn_record.setText("⏳ Finishing...")
            self.btn_pause_rec.setEnabled(False)
            self._set_status("Finalizing recording...")

            def _done(path: str) -> None:
                self.btn_record.setEnabled(True)
                self.btn_pause_rec.setEnabled(True)
                self._update_output_buttons()
                self._play_chime()
                self._set_status(f"Saved clip: {os.path.basename(path)}" if path else "Recording stopped")
                if self.project.recording.prompt_compress_on_finish and path and os.path.isfile(path):
                    self.open_compressor_dialog(path, title="Recording Complete — Compress for Discord or Keep Normal")

            def _err(msg: str) -> None:
                self.btn_record.setEnabled(True)
                self.btn_pause_rec.setEnabled(True)
                self._update_output_buttons()
                self._set_status(f"Stop recording error: {msg}")

            self._run_bg_task(self.outputs.stop_recording, _done, _err)
            return

        if not find_ffmpeg():
            QMessageBox.critical(self, "FFmpeg Missing", "FFmpeg is required to record.")
            return
        try:
            out_dir = self._next_output_dir()
            stem = datetime.now().strftime(self.project.recording.filename_pattern or "recording_%Y-%m-%d_%H-%M-%S")
            ext = (self.project.recording.container or "mp4").lstrip(".")
            explicit = os.path.join(out_dir, f"{stem}.{ext}")
            path = self.outputs.start_recording(self.project.video, self.project.recording, self.project.audio, explicit_path=explicit)
            self._update_output_buttons()
            self._set_status(f"Recording → {os.path.basename(path)}")
        except Exception as exc:
            QMessageBox.critical(self, "Recording Error", str(exc))

    def _toggle_pause_recording(self) -> None:
        paused = self.outputs.toggle_pause_recording()
        self.btn_pause_rec.setText("▶" if paused else "⏸")

    def toggle_streaming(self) -> None:
        if self.outputs.is_streaming:
            if not self.btn_stream.isEnabled():
                return
            self.btn_stream.setEnabled(False)
            self.btn_stream.setText("⏳ Ending...")
            self._set_status("Ending live stream cleanly...")

            def _done(archived: str) -> None:
                self.btn_stream.setEnabled(True)
                self._update_output_buttons()
                self.plugin_manager.emit_stream_stop()
                self._set_status("Stream ended")
                if archived and self.project.recording.prompt_compress_on_finish and os.path.isfile(archived):
                    self.open_compressor_dialog(archived, title="Stream Saved — Compress for Discord or Keep Normal")

            def _err(msg: str) -> None:
                self.btn_stream.setEnabled(True)
                self._update_output_buttons()
                self._set_status(f"End stream error: {msg}")

            self._run_bg_task(self.outputs.stop_streaming, _done, _err)
            return

        if not find_ffmpeg():
            QMessageBox.critical(self, "FFmpeg Missing", "FFmpeg is required to stream.")
            return
        from pyobs.models import sanitize_stream_key

        self.project.stream.stream_key = sanitize_stream_key(
            self.project.stream.stream_key, self.project.stream.server_url
        )
        if not self.project.stream.active_urls():
            self._switch_page(6)
            self._set_status("Enter your Twitch/YouTube stream key under Settings → Live Streaming")
            return
        try:
            save_project(self.project)
            urls = self.outputs.start_streaming(
                self.project.video, self.project.stream, self.project.audio, rec=self.project.recording
            )
            self._update_output_buttons()
            sw, sh, sfps = self.project.stream.resolved_resolution_fps(self.project.video)
            self.plugin_manager.emit_stream_start(
                {
                    "service": self.project.stream.service,
                    "resolution": f"{sw}x{sh}",
                    "fps": sfps,
                    "bitrate_kbps": self.project.stream.video_bitrate_kbps,
                    "destinations": len(urls),
                }
            )
            bw_tag = " [BANDWIDTH TEST]" if self.project.stream.bandwidth_test_mode else ""
            rc_lbl = (self.project.stream.rate_control or "cbr").upper()
            self._set_status(
                f"LIVE{bw_tag} • {sw}x{sh}@{sfps} • {self.project.stream.video_bitrate_kbps} kbps {rc_lbl} • {len(urls)} destination(s)"
            )
        except Exception as exc:
            QMessageBox.critical(self, "Streaming Error", str(exc))

    def handle_replay_button(self) -> None:
        if not self.replay_buffer.is_active:
            self.replay_buffer.start(self.project.video, self.project.recording.replay_buffer_seconds)
            self._update_output_buttons()
            self._set_status(f"Instant Replay ON ({self.project.recording.replay_buffer_seconds}s rolling)")
            return
        if not self.btn_replay.isEnabled():
            return
        out_dir = self._next_output_dir()
        out_path = os.path.join(out_dir, datetime.now().strftime("replay_%Y-%m-%d_%H-%M-%S.mp4"))
        self.btn_replay.setEnabled(False)
        self.btn_replay.setText("⏳ Saving...")
        self._set_status("Saving Instant Replay in background...")

        video_cfg = copy.deepcopy(self.project.video)
        rec_cfg = copy.deepcopy(self.project.recording)
        audio_cfg = copy.deepcopy(self.project.audio)

        def _save_job() -> str:
            return self.replay_buffer.save_replay(video_cfg, rec_cfg, audio_cfg, explicit_path=out_path)

        def _done(saved: str) -> None:
            self.btn_replay.setEnabled(True)
            self._update_output_buttons()
            self.outputs.last_recording_path = saved
            self._play_chime()
            self._set_status(f"⏪ Replay saved: {os.path.basename(saved)} (check Clips tab or press Ctrl+F7 for Discord!)")
            if self.project.vertical_dual.auto_vertical_replay and os.path.isfile(saved):
                from pyobs.core.clips import export_vertical_shorts, probe_video_duration

                def _vert_job() -> str:
                    dur = max(1.0, probe_video_duration(saved))
                    return export_vertical_shorts(saved, 0.0, dur)

                self._run_bg_task(
                    _vert_job,
                    lambda vp: self._set_status(f"📱 Auto 9:16 Vertical Replay ready: {os.path.basename(vp)}"),
                    lambda _e: None,
                )

        def _err(msg: str) -> None:
            self.btn_replay.setEnabled(True)
            self._update_output_buttons()
            self._set_status(msg)

        self._run_bg_task(_save_job, _done, _err)

    def _stop_replay_buffer(self) -> None:
        self.replay_buffer.stop()
        self._update_output_buttons()
        self._set_status("Instant Replay turned off")

    def take_snapshot(self) -> None:
        prog, _ = self.compositor.get_latest_frames()
        if prog is None:
            return
        out_dir = self._next_output_dir()
        fn = os.path.join(out_dir, datetime.now().strftime("snapshot_%Y-%m-%d_%H-%M-%S.png"))
        # Fast zlib level-1 PNG (~5x faster than default) + Windows Unicode-safe write
        ok, buf = cv2.imencode(".png", prog, [int(cv2.IMWRITE_PNG_COMPRESSION), 1])
        if not ok:
            return
        Path(fn).write_bytes(buf.tobytes())
        self._play_chime()
        self._set_status(f"📸 Screenshot saved: {os.path.basename(fn)} (view in Screenshots tab)")

    @staticmethod
    def _set_btn_object_name(btn: QPushButton, name: str) -> None:
        if btn.objectName() != name:
            btn.setObjectName(name)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _update_output_buttons(self) -> None:
        if self.outputs.is_recording:
            self.btn_record.setText("⏹  Stop Rec")
            self._set_btn_object_name(self.btn_record, "primaryRecordBtnActive")
            self.btn_pause_rec.setVisible(True)
            self.btn_pause_rec.setText("▶" if self.outputs.is_recording_paused else "⏸")
        else:
            self.btn_record.setText("⏺  Record")
            self._set_btn_object_name(self.btn_record, "accentActionBtn")
            self.btn_pause_rec.setVisible(False)

        if self.outputs.is_streaming:
            if self.outputs.is_reconnecting:
                self.btn_stream.setText("⏹  Cancel Reconnect")
            else:
                cnt = self.outputs.active_stream_count
                self.btn_stream.setText(f"⏹  End Live ({cnt})" if cnt > 1 else "⏹  End Live")
            self._set_btn_object_name(self.btn_stream, "primaryStreamBtnActive")
        else:
            self.btn_stream.setText("📡  Go Live")
            self._set_btn_object_name(self.btn_stream, "primaryStreamBtn")

        if self.replay_buffer.is_active:
            self.btn_replay.setText(f"💾  Save Replay ({self.replay_buffer.buffered_seconds:.0f}s)")
            self._set_btn_object_name(self.btn_replay, "replayBtnActive")
            self.btn_stop_replay.setVisible(True)
        else:
            self.btn_replay.setText(f"⏪  Replay ({self.project.recording.replay_buffer_seconds}s)")
            self._set_btn_object_name(self.btn_replay, "replayBtn")
            self.btn_stop_replay.setVisible(False)

        if hasattr(self, "btn_virtual_cam"):
            if self.outputs.is_virtual_cam_active:
                self.btn_virtual_cam.setText("📷  Virtual Cam ON")
                self._set_btn_object_name(self.btn_virtual_cam, "replayBtnActive")
            else:
                self.btn_virtual_cam.setText("📷  Virtual Cam")
                self._set_btn_object_name(self.btn_virtual_cam, "toolBtn")

    def toggle_virtual_cam(self) -> None:
        if self.outputs.is_virtual_cam_active:
            self.outputs.stop_virtual_cam()
            self._set_status("Virtual Camera stopped")
            self._update_output_buttons()
            return
        ok, msg = self.outputs.start_virtual_cam(self.project.video)
        self._update_output_buttons()
        if ok:
            self._set_status(msg)
        else:
            self._set_status("Virtual Camera unavailable")
            QMessageBox.information(self, "Studio One Virtual Camera", msg)

    def _check_for_updates_silent(self) -> None:
        from pyobs.core.updater import check_for_updates

        def _work():
            return check_for_updates(current_version=__version__, timeout=6.0)

        def _ok(res) -> None:
            info, _msg = res
            if info is not None:
                self._pending_update = info
                self.btn_update_pill.setText(f"⬇  Update v{info.version}")
                self.btn_update_pill.setVisible(True)
                self._set_status(f"New update available: Studio One v{info.version} — click 'Update' in the top bar!")

        self._run_bg_task(_work, _ok, lambda _e: None)

    def open_update_dialog(self) -> None:
        from pyobs.core.updater import check_for_updates
        from pyobs.ui.dialogs import UpdateDialog

        if self._pending_update is not None:
            dlg = UpdateDialog(self._pending_update, current_version=__version__, parent=self)
            dlg.exec()
            if dlg.should_exit_app:
                QApplication.instance().quit()
            return

        self._set_status("Checking GitHub for Studio One updates...")
        self.btn_update_pill.setEnabled(False)

        def _ok(res) -> None:
            self.btn_update_pill.setEnabled(True)
            info, msg = res
            if info is not None:
                self._pending_update = info
                self.btn_update_pill.setText(f"⬇  Update v{info.version}")
                self.btn_update_pill.setVisible(True)
                dlg = UpdateDialog(info, current_version=__version__, parent=self)
                dlg.exec()
                if dlg.should_exit_app:
                    QApplication.instance().quit()
            else:
                self._set_status(msg)
                QMessageBox.information(self, "Studio One Updates", msg)

        def _err(err: str) -> None:
            self.btn_update_pill.setEnabled(True)
            self._set_status(f"Update check failed: {err}")

        self._run_bg_task(lambda: check_for_updates(current_version=__version__), _ok, _err)

    def _open_settings(self, initial_tab: int = 0) -> None:
        dlg = SettingsDialog(self.project, self)
        if isinstance(initial_tab, int):
            dlg.tabs.setCurrentIndex(initial_tab)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._bind_hotkeys()
            self.recording_page.sync_from_project()
            self.hotkeys_page.sync_from_project()
            self.settings_page.sync_from_project()
            self._refresh_all_ui()
            save_project(self.project)

    def _save_project_now(self) -> None:
        save_project(self.project)
        self._set_status("Settings & studio scenes saved")

    # ------------------------------------------------------------------
    # Phone Web Remote & Keyboard Nudging
    # ------------------------------------------------------------------
    def _toggle_remote_server(self, enable: bool) -> None:
        if enable:
            try:
                self.remote_server.port = self.project.remote_port
                url = self.remote_server.start()
                self.settings_page.set_remote_state(True, url)
                self._set_status(f"📱 Phone Remote Deck live at {url}")
            except Exception as exc:
                self.settings_page.set_remote_state(False, "")
                QMessageBox.warning(self, "Remote Deck Error", str(exc))
        else:
            self.remote_server.stop()
            self.settings_page.set_remote_state(False, "")

    def _build_remote_state(self) -> Dict[str, Any]:
        vc = self.project.voice_changer
        tel = self.outputs.get_stream_telemetry()
        return {
            "is_recording": self.outputs.is_recording,
            "is_streaming": self.outputs.is_streaming,
            "stream_health": tel["health"],
            "stream_bitrate_kbps": tel["bitrate_kbps"],
            "is_vertical_active": self.vertical_output.is_recording or self.vertical_output.is_streaming,
            "game_hud_visible": self.game_hud.isVisible(),
            "scenes": [{"id": s.id, "name": s.name, "active": s.id == self.project.active_program_scene_id} for s in self.project.scenes],
            "macros": [{"id": m.id, "name": m.name, "emoji": m.emoji, "color": m.color} for m in self.project.macros],
            "voices": [{"id": pid, "short": lbl.split(" ")[0], "emoji": em, "active": (vc.enabled and vc.preset == pid) or (not vc.enabled and pid == "normal")} for pid, lbl, em, _d, _p in VOICE_PRESETS[:9]],
            "pads": [{"id": p.id, "name": p.name, "color": p.color} for p in self.project.soundboard],
            "chat_messages": [m.to_dict() for m in self.chat_manager.get_recent_messages(15)],
        }

    def _handle_remote_action(self, action: str, data: Dict[str, Any]) -> None:
        if action == "toggle_recording":
            self.toggle_recording()
        elif action == "toggle_streaming":
            self.toggle_streaming()
        elif action == "save_replay":
            self.handle_replay_button()
        elif action == "take_snapshot":
            self.take_snapshot()
        elif action == "trigger_transition":
            self.trigger_studio_transition()
        elif action == "toggle_mute_all":
            self.audio_mixer_widget.toggle_mute_all()
        elif action == "toggle_vertical_dual":
            self._toggle_vertical_record()
        elif action == "toggle_game_hud":
            self._toggle_game_hud(not self.game_hud.isVisible())
        elif action == "run_macro":
            self._run_macro_by_id(str(data.get("id", "")))
        elif action == "macro_step":
            self._dispatch_macro_action(str(data.get("step_action", "")), str(data.get("param", "")))
        elif action == "select_scene":
            sid = str(data.get("id", ""))
            if sid:
                self.compositor.trigger_transition(sid)
                sc = self.project.get_scene(sid)
                if sc is not None:
                    self.plugin_manager.emit_scene_change(sc.name)
                self._refresh_all_ui()
        elif action == "set_voice":
            preset = str(data.get("preset", "normal"))
            self.project.voice_changer.preset = preset
            self.project.voice_changer.enabled = preset != "normal"
            self.voice_panel.sync_from_config(self.project.voice_changer)
            self._on_voice_changed()
        elif action == "trigger_pad":
            pid = str(data.get("id", ""))
            pad = next((p for p in self.project.soundboard if p.id == pid), None)
            if pad:
                self.mixer.trigger_soundpad(pad)

    # ------------------------------------------------------------------
    # Studio One v4.0.0 Features (Plugins, Chat, Packs, Macros, 9:16, i18n)
    # ------------------------------------------------------------------
    def _play_sound_by_key(self, name_or_sfx: str) -> bool:
        key = (name_or_sfx or "").strip().lower()
        for pad in self.project.soundboard:
            if (pad.builtin_sfx or "").lower() == key or pad.name.lower() == key:
                self.mixer.trigger_soundpad(pad)
                return True
        return False

    def _switch_scene_by_name(self, name: str) -> bool:
        low = (name or "").strip().lower()
        for sc in self.project.scenes:
            if sc.name.lower() == low or low in sc.name.lower():
                if sc.id != self.project.active_program_scene_id:
                    self.compositor.trigger_transition(sc.id)
                    self.plugin_manager.emit_scene_change(sc.name)
                    self._refresh_all_ui()
                return True
        return False

    def _on_chat_message_received(self, msg) -> None:
        self.plugin_manager.emit_chat_message(msg.to_dict())
        if not self.project.chat.chat_sound_triggers:
            return
        txt = (msg.text or "").strip().lower()
        if not txt.startswith("!"):
            return
        cmd = txt.split()[0]
        cmd_map = {
            "!horn": "airhorn", "!airhorn": "airhorn",
            "!clap": "applause", "!applause": "applause",
            "!bruh": "sad_trombone", "!laugh": "crowd_laugh",
            "!gg": "victory", "!boom": "explosion",
        }
        sfx = cmd_map.get(cmd)
        if not sfx:
            return
        now = time.perf_counter()
        cd = max(1, int(self.project.chat.trigger_cooldown_sec))
        if now - self._chat_sfx_last.get(cmd, 0.0) >= cd:
            self._chat_sfx_last[cmd] = now
            self._play_sound_by_key(sfx)

    def _install_stream_pack(self, pack_id: str) -> None:
        from pyobs.core.stream_packs import apply_stream_pack

        self._push_undo_state()
        name = apply_stream_pack(self.project, pack_id)
        self._apply_theme(self.project.theme)
        self.compositor.prune_unused_sources()
        self._refresh_all_ui()
        save_project(self.project)
        self._set_status(f"✨ Installed '{name}' 4-Scene Animated Stream Pack!")
        self._switch_page(0)

    def _run_macro_by_id(self, macro_id: str) -> None:
        macro = next((m for m in self.project.macros if m.id == macro_id), None)
        if macro is not None:
            self.macro_engine.run_macro(macro)
            self._set_status(f"{macro.emoji} Running macro: {macro.name}")

    def _dispatch_macro_action(self, action: str, param: str) -> None:
        if action == "play_sound":
            self._play_sound_by_key(param)
        elif action == "switch_scene":
            self._switch_scene_by_name(param)
        elif action == "toggle_voice":
            self.toggle_voice_changer()
        elif action == "set_voice_preset":
            self.project.voice_changer.preset = param or "normal"
            self.project.voice_changer.enabled = (param or "normal") != "normal"
            self.voice_panel.sync_from_config(self.project.voice_changer)
            self._on_voice_changed()
        elif action == "toggle_mute":
            self.audio_mixer_widget.toggle_mute_all()
        elif action == "save_replay":
            self.handle_replay_button()
        elif action == "take_snapshot":
            self.take_snapshot()

    def _toggle_game_hud(self, visible: bool) -> None:
        self.project.chat.show_game_hud = bool(visible)
        if visible:
            self.game_hud.position_corner()
            self.game_hud.show()
            self._set_status("🎮 Single-Monitor Game HUD ON (click-through, always on top)")
        else:
            self.game_hud.hide()
            self._set_status("🎮 Single-Monitor Game HUD OFF")

    def _add_quick_overlay(self, source_type: SourceType) -> None:
        sc = self._editable_scene()
        if sc is None:
            return
        self._push_undo_state()
        if source_type == SourceType.CHAT:
            src = SourceConfig(
                name="On-Screen Live Chat",
                source_type=SourceType.CHAT.value,
                x=1480, y=320, width=400, height=400,
                settings=SourceConfig.default_settings(SourceType.CHAT),
            )
        else:
            src = SourceConfig(
                name="Keyboard & Mouse HUD",
                source_type=SourceType.INPUT_OVERLAY.value,
                x=40, y=870, width=360, height=170,
                settings=SourceConfig.default_settings(SourceType.INPUT_OVERLAY),
            )
        sc.sources.append(src)
        self._refresh_all_ui()
        save_project(self.project)
        self._set_status(f"Added '{src.name}' to scene '{sc.name}'")
        self._switch_page(0)

    def _toggle_vertical_record(self) -> None:
        if self.vertical_output.is_recording:
            p = self.vertical_output.stop_vertical_recording()
            self.plugins_page.btn_vert_rec.setText("⏺ Start 9:16 Dual Recording")
            self._set_status(f"📱 Vertical 9:16 saved → {os.path.basename(p)}")
            return
        try:
            p = self.vertical_output.start_vertical_recording(
                self.project.video, self.project.recording, self.project.audio, self.project.vertical_dual
            )
            self.plugins_page.btn_vert_rec.setText("⏹ Stop 9:16 Dual Recording")
            self._set_status(f"📱 Recording 9:16 Vertical → {os.path.basename(p)}")
        except Exception as exc:
            QMessageBox.critical(self, "Dual 9:16 Error", str(exc))

    def _toggle_vertical_stream(self) -> None:
        if self.vertical_output.is_streaming:
            self.vertical_output.stop_vertical_stream()
            self.plugins_page.btn_vert_stream.setText("📡 Start 9:16 Dual Live Stream")
            self._set_status("📱 Vertical 9:16 Live Stream stopped")
            return
        try:
            self.vertical_output.start_vertical_stream(
                self.project.video, self.project.audio, self.project.vertical_dual
            )
            self.plugins_page.btn_vert_stream.setText("⏹ Stop 9:16 Dual Live Stream")
            self._set_status("📱 LIVE on Vertical 9:16 Dual Stream (1080×1920 CBR)!")
        except Exception as exc:
            QMessageBox.critical(self, "Dual 9:16 Stream Error", str(exc))

    def _import_studio_pack(self, new_proj: StudioProject) -> None:
        self._push_undo_state()
        self.project.scenes = new_proj.scenes
        self.project.active_program_scene_id = new_proj.active_program_scene_id
        self.project.active_preview_scene_id = new_proj.active_preview_scene_id
        self.project.macros = new_proj.macros
        self.project.theme = new_proj.theme
        self.plugin_manager.discover_and_load()
        self.plugins_page.refresh_plugins_list()
        self.plugins_page.refresh_macros()
        self._apply_theme(self.project.theme)
        self.compositor.prune_unused_sources()
        self._refresh_all_ui()
        save_project(self.project)

    def _apply_language(self, lang: str) -> None:
        from pyobs.core.i18n import is_rtl, tr

        code = "ar" if (lang or "en").lower().startswith("ar") else "en"
        self.project.language = code
        direction = Qt.LayoutDirection.RightToLeft if is_rtl(code) else Qt.LayoutDirection.LeftToRight
        self.setLayoutDirection(direction)
        nav_keys = [
            ("●   ", "nav_studio"), ("▶   ", "nav_clips"), ("🖼   ", "nav_screenshots"),
            ("🎙   ", "nav_audio"), ("🎚   ", "nav_recording"), ("⌨   ", "nav_hotkeys"),
            ("⚙   ", "nav_settings"), ("🧩   ", "nav_plugins"),
        ]
        for idx, (ico, key) in enumerate(nav_keys):
            if idx < len(self._nav_buttons):
                self._nav_buttons[idx].setText(f"{ico}{tr(key, code).replace('&', '&&')}")
        self.btn_copy_discord.setText(tr("btn_copy_discord", code))
        self.btn_snapshot.setText(tr("btn_snap", code))
        self.btn_compress.setText(tr("btn_compress", code))
        self._set_status("تم التبديل إلى اللغة العربية (RTL)" if code == "ar" else "Switched to English (LTR)")
        save_project(self.project)

    def keyPressEvent(self, event) -> None:
        fw = QApplication.focusWidget()
        if isinstance(fw, (QSpinBox,)) or (fw is not None and fw.metaObject().className() in ("QLineEdit", "QPlainTextEdit", "QKeySequenceEdit")):
            super().keyPressEvent(event)
            return
        if self.pages.currentIndex() == 0 and self._selected_source_id:
            scene = self._editable_scene()
            src = next((s for s in scene.sources if s.id == self._selected_source_id), None) if scene else None
            key = event.key()
            if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
                if src is not None and not src.locked:
                    self._handle_source_action("remove", self._selected_source_id)
                return
            nudge = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}.get(key)
            if nudge and src is not None and not src.locked:
                step = 10.0 if (event.modifiers() & Qt.KeyboardModifier.ShiftModifier) else 1.0
                src.x = round(src.x + nudge[0] * step, 1)
                src.y = round(src.y + nudge[1] * step, 1)
                self._on_canvas_source_transformed(src.id)
                self.preview_canvas.update()
                return
        super().keyPressEvent(event)

    # ------------------------------------------------------------------
    # Live UI Tick (~30 Hz)
    # ------------------------------------------------------------------
    def _on_ui_tick(self) -> None:
        visible = self.isVisible() and not self.isMinimized()
        page_idx = self.pages.currentIndex()
        if visible and page_idx == 0:
            prog, prev = self.compositor.get_latest_frames()
            if self.project.studio_mode:
                if prev is not None:
                    self.preview_canvas.update_frame(prev)
                if prog is not None:
                    self.program_canvas.update_frame(prog)
            elif prog is not None:
                self.preview_canvas.update_frame(prog)

        if visible:
            if page_idx == 3 and self.audio_voice_page.tabs.currentIndex() == 1:
                self.audio_mixer_widget.refresh_meters()
            self.master_meter.set_reading(self.mixer.get_master_meter())

        err = self.outputs.check_errors()
        if err:
            self._update_output_buttons()
            self._set_status(err)

        tel = self.outputs.get_stream_telemetry()
        if tel["is_streaming"]:
            health = tel["health"]
            if tel["is_reconnecting"]:
                live_mode = "reconnecting"
                live_txt = f"↻ RECONNECTING ({tel['reconnect_attempt']}/{tel['max_reconnects']})"
                live_css = "color: #fbbf24; font-size: 11px; font-weight: 800; background: transparent;"
                live_tip = "Internet hiccup detected — Studio One is automatically reconnecting your stream."
            else:
                hms = _format_hms(tel["elapsed_seconds"])
                br = tel["bitrate_kbps"]
                br_str = f" • {br:.0f} kbps" if br > 0 else ""
                fps_str = f" • {tel['fps']:.0f} fps" if tel["fps"] > 0 else ""
                if health == "EXCELLENT":
                    live_mode = "excellent"
                    live_txt = f"● LIVE {hms}{br_str}{fps_str} • STABLE"
                    live_css = "color: #4ade80; font-size: 11px; font-weight: 800; background: transparent;"
                elif health == "GOOD":
                    live_mode = "good"
                    live_txt = f"● LIVE {hms}{br_str}{fps_str} • GOOD"
                    live_css = "color: #a3e635; font-size: 11px; font-weight: 800; background: transparent;"
                elif health == "CONNECTING":
                    live_mode = "connecting"
                    live_txt = f"● LIVE {hms} • CONNECTING..."
                    live_css = "color: #60a5fa; font-size: 11px; font-weight: 800; background: transparent;"
                else:
                    live_mode = "unstable"
                    live_txt = f"⚠ LIVE {hms}{br_str} • UNSTABLE"
                    live_css = "color: #f97316; font-size: 11px; font-weight: 800; background: transparent;"
                live_tip = (
                    f"Stream Health: {health}\n"
                    f"Resolution: {tel['resolution']}  •  Encoder: {tel['encoder']}\n"
                    f"Live Bitrate: {br:.0f} / {tel['target_bitrate_kbps']} kbps  •  Speed: {tel['speed']:.2f}x\n"
                    f"Dropped Frames: {tel['dropped_frames']}"
                )
        else:
            live_mode = "off"
            live_txt = "● OFFLINE"
            live_css = "color: #6b7285; font-size: 11px; font-weight: 700; background: transparent;"
            live_tip = "Click 'Go Live' to start streaming (strict CBR + Auto-Reconnect enabled)"

        if getattr(self, "_last_live_txt", None) != live_txt:
            self._last_live_txt = live_txt
            self.lbl_live.setText(live_txt)
        if getattr(self, "_last_live_mode", None) != live_mode:
            self._last_live_mode = live_mode
            self.lbl_live.setStyleSheet(live_css)
            self._update_output_buttons()
        if getattr(self, "_last_live_tip", None) != live_tip:
            self._last_live_tip = live_tip
            self.lbl_live.setToolTip(live_tip)

        if self.outputs.is_recording:
            paused = self.outputs.is_recording_paused
            rec_mode = "paused" if paused else "rec"
            tag = "PAUSED" if paused else "REC"
            col = "#fbbf24" if paused else "#f97316"
            rec_txt = f"● {tag} {_format_hms(self.outputs.recording_elapsed)}"
            rec_css = f"color: {col}; font-size: 11px; font-weight: 800; background: transparent;"
        elif self.replay_buffer.is_active:
            sec = int(self.replay_buffer.buffered_seconds)
            rec_mode = "replay"
            rec_txt = f"⏪ {sec}s"
            rec_css = "color: #a78bfa; font-size: 11px; font-weight: 800; background: transparent;"
            if self.btn_replay.isEnabled():
                replay_btn_txt = f"💾  Save Replay ({sec}s)"
                if getattr(self, "_last_replay_btn_txt", None) != replay_btn_txt:
                    self._last_replay_btn_txt = replay_btn_txt
                    self.btn_replay.setText(replay_btn_txt)
        else:
            rec_mode = "ready"
            rec_txt = "● READY"
            rec_css = "color: #8e99b3; font-size: 11px; font-weight: 800; background: transparent;"

        if getattr(self, "_last_rec_txt", None) != rec_txt:
            self._last_rec_txt = rec_txt
            self.lbl_rec.setText(rec_txt)
        if getattr(self, "_last_rec_mode", None) != rec_mode:
            self._last_rec_mode = rec_mode
            self.lbl_rec.setStyleSheet(rec_css)

        self._cpu_tick += 1
        if self._cpu_tick % 12 == 0:
            try:
                self._last_cpu_pct = self._proc_monitor.cpu_percent(interval=None) / self._cpu_cores
            except Exception:
                pass
            self.lbl_cpu.setText(f"CPU {self._last_cpu_pct:.1f}%")
            self.lbl_fps.setText(f"{self.compositor.actual_fps:.0f} FPS")
            if visible and page_idx == 7:
                self.plugins_page.refresh_chat_feed()
            if self.game_hud.isVisible():
                mic_ch = next((c for c in self.project.audio_channels if c.channel_type == "microphone"), None)
                mic_muted = bool(mic_ch.muted) if mic_ch is not None else False
                hud_color = {
                    "excellent": "#4ade80",
                    "good": "#a3e635",
                    "connecting": "#60a5fa",
                    "reconnecting": "#fbbf24",
                    "unstable": "#f97316",
                }.get(live_mode, "#94a3b8")
                self.game_hud.update_hud(
                    live_txt,
                    hud_color,
                    mic_muted,
                    self.chat_manager.get_recent_messages(6),
                )
            if visible and page_idx == 6:
                v = self.project.video
                urls = self.project.stream.active_urls()
                if tel["is_streaming"]:
                    rtmp_txt = (
                        f"LIVE ({tel['health']}) • {tel['bitrate_kbps']:.0f} kbps • "
                        f"{tel['resolution']} • {tel['encoder']}"
                    )
                else:
                    rtmp_txt = f"{len(urls)} configured RTMP target(s): {self.project.stream.service}"
                self.stats_panel.update_stats(
                    self.compositor.actual_fps,
                    self.compositor.render_ms,
                    f"{v.canvas_width}x{v.canvas_height} @ {v.fps} FPS",
                    self.outputs.dropped_frames,
                    rtmp_txt,
                )

    def closeEvent(self, event) -> None:
        self._ui_timer.stop()
        self._game_watch_timer.stop()
        self._global_hotkeys.stop()
        try:
            self._toast.close()
        except Exception:
            pass
        try:
            self.game_hud.close()
        except Exception:
            pass
        try:
            self.chat_manager.remove_listener(self._on_chat_message_received)
            self.chat_manager.disconnect()
        except Exception:
            pass
        try:
            self.vertical_output.shutdown()
        except Exception:
            pass
        try:
            save_project(self.project)
        except Exception:
            pass
        if self._tray is not None:
            self._tray.hide()
        for w in list(self._bg_workers):
            try:
                if w.isRunning():
                    w.wait(5000)
            except RuntimeError:
                pass
        self._bg_workers.clear()
        for page_name in ("clips_page", "settings_page", "screenshots_page"):
            page = getattr(self, page_name, None)
            if page is not None and hasattr(page, "shutdown"):
                try:
                    page.shutdown()
                except Exception:
                    pass
        self.remote_server.stop()
        self.replay_buffer.stop()
        self.outputs.shutdown()
        self.compositor.stop()
        try:
            from pyobs.core.dxgi_capture import get_dxgi_manager

            get_dxgi_manager().shutdown()
        except Exception:
            pass
        self.mixer.stop()
        super().closeEvent(event)
