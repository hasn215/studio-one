"""Studio dialogs: Add Source, Source Properties, Effect Filters, and Settings (Multi-RTMP, Quality Modes, Hotkeys)."""

from __future__ import annotations

import copy
from typing import Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np
from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QKeySequence, QPixmap
from PyQt6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from pyobs.core.filters import apply_filters
from pyobs.core.sources import ScreenCaptureSource, create_source_backend
from pyobs.core.stream_optimizer import (
    STREAM_PRESETS,
    TWITCH_INGEST_SERVERS,
    advise_bitrate,
    run_stream_optimizer,
)
from pyobs.models import (
    QUALITY_MODE_PRESETS,
    FilterConfig,
    FilterType,
    SourceConfig,
    SourceType,
    StreamDestination,
    StudioProject,
    normalize_server_url,
    sanitize_stream_key,
)

SOURCE_CATALOG: List[Tuple[SourceType, str, str]] = [
    (SourceType.SCREEN, "Display Capture (DXGI GPU / 240Hz)", "Ultra-fast Windows DXGI GPU Desktop Duplication & sharp scaling"),
    (SourceType.WEBCAM, "Video Capture Device (Webcam)", "Capture from a connected camera"),
    (SourceType.BROWSER, "Browser Source (Alerts, Chat & Widgets)", "Live Chromium overlay for StreamElements, Streamlabs, chat & custom HTML"),
    (SourceType.CHAT, "Live Chat Box (Kick & Twitch)", "Built-in transparent on-screen Kick/Twitch live chat with badges & custom colors"),
    (SourceType.INPUT_OVERLAY, "Keyboard & Mouse Input HUD", "Live WASD + Space + Shift + Ctrl + Mouse click overlay for gamers"),
    (SourceType.IMAGE, "Image", "PNG, JPG, WEBP overlay or background with alpha"),
    (SourceType.TEXT, "Text Overlay", "Styled lower-thirds, titles, and banners"),
    (SourceType.TIMER, "Countdown Timer / Clock / Stopwatch", "Live stream countdown, wall clock, or speedrun timer"),
    (SourceType.TICKER, "Animated Scrolling Ticker", "Smooth broadcast news & social banner with LIVE badge"),
    (SourceType.SLIDESHOW, "Image Slideshow", "Auto-cycling folder of sponsor or BRB slides"),
    (SourceType.COLOR, "Color / Gradient Backdrop", "Solid color or vertical gradient backdrop"),
    (SourceType.MEDIA, "Media Source (Video)", "Play local MP4 / MOV / MKV / WEBM video files"),
    (SourceType.TEST_PATTERN, "Broadcast Test Feed", "SMPTE bars, Studio Cam, or Green Screen test"),
]

STREAM_SERVICES: Dict[str, str] = {
    "Kick": "rtmps://fa723fc1b171.global-contribute.live-video.net:443/app",
    "Twitch": "rtmp://live.twitch.tv/app",
    "YouTube - RTMPS": "rtmps://a.rtmps.youtube.com/live2",
    "YouTube - RTMP": "rtmp://a.rtmp.youtube.com/live2",
    "Custom RTMP": "rtmp://localhost/live",
}


class ColorPickerButton(QPushButton):
    def __init__(self, initial_hex: str, on_change: Callable[[str], None], parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._hex = initial_hex or "#ffffff"
        self._on_change = on_change
        self.setFixedHeight(26)
        self.clicked.connect(self._pick)
        self._refresh()

    def _refresh(self) -> None:
        self.setText(self._hex.upper())
        c = QColor(self._hex)
        lum = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
        fg = "#111111" if lum > 150 else "#ffffff"
        self.setStyleSheet(
            f"QPushButton {{ background-color: {self._hex}; color: {fg}; "
            f"border: 1px solid #555c70; font-weight: 700; padding: 3px 10px; border-radius: 6px; }}"
        )

    def _pick(self) -> None:
        chosen = QColorDialog.getColor(QColor(self._hex), self, "Select Color")
        if chosen.isValid():
            self.set_hex(chosen.name())
            self._on_change(self._hex)

    def set_hex(self, hex_str: str) -> None:
        self._hex = hex_str
        self._refresh()


class AddSourceDialog(QDialog):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Add Layer / Source")
        self.setMinimumWidth(480)
        self.resize(500, 420)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Choose a layer to add to the active scene:"))

        self.list_widget = QListWidget()
        for stype, title, desc in SOURCE_CATALOG:
            item = QListWidgetItem(f"{title}  —  {desc}")
            item.setData(Qt.ItemDataRole.UserRole, stype)
            self.list_widget.addItem(item)
        self.list_widget.setCurrentRow(0)
        self.list_widget.currentRowChanged.connect(self._sync_default_name)
        self.list_widget.itemDoubleClicked.connect(lambda _: self.accept())
        layout.addWidget(self.list_widget, 1)

        form = QFormLayout()
        self.name_edit = QLineEdit("Display Capture")
        form.addRow("Layer Name:", self.name_edit)
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._user_edited_name = False
        self.name_edit.textEdited.connect(lambda _: setattr(self, "_user_edited_name", True))
        self._sync_default_name(0)

    def _sync_default_name(self, row: int) -> None:
        if self._user_edited_name or row < 0 or row >= len(SOURCE_CATALOG):
            return
        self.name_edit.setText(SOURCE_CATALOG[row][1].split(" (")[0])

    def selected_source(self) -> Tuple[SourceType, str]:
        item = self.list_widget.currentItem()
        stype = item.data(Qt.ItemDataRole.UserRole) if item else SourceType.COLOR
        name = self.name_edit.text().strip() or stype.value.title()
        return stype, name


class SourcePropertiesDialog(QDialog):
    def __init__(self, source: SourceConfig, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.source = source
        self._snapshot = copy.deepcopy(source.to_dict())
        self.setWindowTitle(f"Layer Properties — {source.name}")
        self.setMinimumWidth(500)

        root = QVBoxLayout(self)
        top_form = QFormLayout()
        self.name_edit = QLineEdit(source.name)
        self.name_edit.textChanged.connect(lambda t: setattr(self.source, "name", t.strip() or self.source.name))
        top_form.addRow("Layer Name:", self.name_edit)
        root.addLayout(top_form)

        spec_box = QGroupBox("Layer Settings")
        spec_form = QFormLayout(spec_box)
        self._build_type_fields(spec_form)
        root.addWidget(spec_box)

        tf_box = QGroupBox("Transform & Blending")
        tf_form = QFormLayout(tf_box)

        pos_row = QHBoxLayout()
        self.x_spin = self._dbl(-4000, 4000, source.x, lambda v: setattr(self.source, "x", v))
        self.y_spin = self._dbl(-4000, 4000, source.y, lambda v: setattr(self.source, "y", v))
        pos_row.addWidget(QLabel("X:"))
        pos_row.addWidget(self.x_spin)
        pos_row.addWidget(QLabel("Y:"))
        pos_row.addWidget(self.y_spin)
        tf_form.addRow("Position:", pos_row)

        sz_row = QHBoxLayout()
        self.w_spin = self._dbl(16, 7680, source.width, lambda v: setattr(self.source, "width", v))
        self.h_spin = self._dbl(16, 4320, source.height, lambda v: setattr(self.source, "height", v))
        sz_row.addWidget(QLabel("W:"))
        sz_row.addWidget(self.w_spin)
        sz_row.addWidget(QLabel("H:"))
        sz_row.addWidget(self.h_spin)
        tf_form.addRow("Size:", sz_row)

        self.rot_spin = self._dbl(-360, 360, source.rotation, lambda v: setattr(self.source, "rotation", v))
        self.rot_spin.setSuffix(" °")
        tf_form.addRow("Rotation:", self.rot_spin)

        op_row = QHBoxLayout()
        self.op_slider = QSlider(Qt.Orientation.Horizontal)
        self.op_slider.setRange(0, 100)
        self.op_slider.setValue(int(round(source.opacity * 100)))
        op_lbl = QLabel(f"{self.op_slider.value()}%")

        def _on_op(val: int):
            self.source.opacity = val / 100.0
            op_lbl.setText(f"{val}%")

        self.op_slider.valueChanged.connect(_on_op)
        op_row.addWidget(self.op_slider, 1)
        op_row.addWidget(op_lbl)
        tf_form.addRow("Opacity:", op_row)
        root.addWidget(tf_box)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self._cancel_and_revert)
        root.addWidget(buttons)

    @staticmethod
    def _dbl(lo: float, hi: float, val: float, cb: Callable[[float], None]) -> QDoubleSpinBox:
        sp = QDoubleSpinBox()
        sp.setRange(lo, hi)
        sp.setDecimals(1)
        sp.setValue(float(val))
        sp.valueChanged.connect(cb)
        return sp

    def _set_setting(self, key: str, value) -> None:
        self.source.settings[key] = value

    def _build_type_fields(self, form: QFormLayout) -> None:
        st = self.source.source_type
        s = self.source.settings

        if st == SourceType.SCREEN.value:
            combo = QComboBox()
            monitors = ScreenCaptureSource.list_monitors()
            if monitors:
                for m in monitors:
                    label = "All Monitors (Combined)" if m["index"] == 0 else f"Monitor {m['index']} ({m['width']}x{m['height']})"
                    combo.addItem(label, m["index"])
            else:
                for idx in (1, 0, 2):
                    combo.addItem(f"Monitor {idx}", idx)
            i = combo.findData(int(s.get("monitor_index", 1)))
            if i >= 0:
                combo.setCurrentIndex(i)
            combo.currentIndexChanged.connect(lambda _: self._set_setting("monitor_index", int(combo.currentData())))
            form.addRow("Display:", combo)

            sharp_cb = QCheckBox("Enhance desktop text sharpness when scaling")
            sharp_cb.setChecked(bool(s.get("sharpen_text", True)))
            sharp_cb.toggled.connect(lambda v: self._set_setting("sharpen_text", v))
            form.addRow("", sharp_cb)

            eng_combo = QComboBox()
            dxgi_ok = ScreenCaptureSource.is_dxgi_available()
            eng_combo.addItem("⚡ Auto (DXGI GPU → MSS)" if dxgi_ok else "Auto (DXGI GPU on Windows / MSS)", "auto")
            eng_combo.addItem("⚡ DXGI GPU (Desktop Duplication)", "dxgi")
            eng_combo.addItem("MSS Compatibility Mode", "mss")
            ei = eng_combo.findData(str(s.get("capture_backend", "auto")).lower())
            if ei >= 0:
                eng_combo.setCurrentIndex(ei)
            eng_combo.currentIndexChanged.connect(lambda _: self._set_setting("capture_backend", str(eng_combo.currentData())))
            form.addRow("Capture Engine:", eng_combo)

            fps_combo = QComboBox()
            for fps in (30, 60, 120, 144, 240):
                fps_combo.addItem(f"{fps} FPS", fps)
            fi = fps_combo.findData(int(s.get("target_fps", 60)))
            if fi >= 0:
                fps_combo.setCurrentIndex(fi)
            fps_combo.currentIndexChanged.connect(lambda _: self._set_setting("target_fps", int(fps_combo.currentData())))
            form.addRow("Max Capture FPS:", fps_combo)

        elif st == SourceType.WEBCAM.value:
            dev_spin = QSpinBox()
            dev_spin.setRange(0, 10)
            dev_spin.setValue(int(s.get("device_index", 0)))
            dev_spin.valueChanged.connect(lambda v: self._set_setting("device_index", v))

            res_combo = QComboBox()
            for w, h in ((1920, 1080), (1280, 720), (854, 480), (640, 480)):
                res_combo.addItem(f"{w}x{h}", (w, h))
            idx = res_combo.findData((int(s.get("width", 1920)), int(s.get("height", 1080))))
            if idx >= 0:
                res_combo.setCurrentIndex(idx)
            res_combo.currentIndexChanged.connect(
                lambda _: (
                    self._set_setting("width", res_combo.currentData()[0]),
                    self._set_setting("height", res_combo.currentData()[1]),
                )
            )
            form.addRow("Camera Index:", dev_spin)
            form.addRow("Resolution:", res_combo)

        elif st == SourceType.IMAGE.value:
            path_row = QHBoxLayout()
            path_edit = QLineEdit(str(s.get("path", "")))
            path_edit.textChanged.connect(lambda t: self._set_setting("path", t))
            browse = QPushButton("Browse...")

            def _browse():
                fn, _ = QFileDialog.getOpenFileName(self, "Select Image", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif)")
                if fn:
                    path_edit.setText(fn)

            browse.clicked.connect(_browse)
            path_row.addWidget(path_edit, 1)
            path_row.addWidget(browse)
            form.addRow("Image File:", path_row)

            aspect_cb = QCheckBox("Maintain original aspect ratio")
            aspect_cb.setChecked(bool(s.get("keep_aspect", True)))
            aspect_cb.toggled.connect(lambda v: self._set_setting("keep_aspect", v))
            form.addRow("", aspect_cb)

        elif st == SourceType.TEXT.value:
            txt = QPlainTextEdit(str(s.get("text", "LIVE")))
            txt.setFixedHeight(74)
            txt.textChanged.connect(lambda: self._set_setting("text", txt.toPlainText()))
            form.addRow("Text:", txt)

            fsize = QSpinBox()
            fsize.setRange(10, 220)
            fsize.setValue(int(s.get("font_size", 52)))
            fsize.valueChanged.connect(lambda v: self._set_setting("font_size", v))
            form.addRow("Font Size:", fsize)

            align = QComboBox()
            for a in ("left", "center", "right"):
                align.addItem(a.title(), a)
            idx = align.findData(str(s.get("align", "center")))
            if idx >= 0:
                align.setCurrentIndex(idx)
            align.currentIndexChanged.connect(lambda _: self._set_setting("align", align.currentData()))
            form.addRow("Alignment:", align)

            fg_btn = ColorPickerButton(str(s.get("color", "#ffffff")), lambda c: self._set_setting("color", c))
            bg_btn = ColorPickerButton(str(s.get("bg_color", "#000000")), lambda c: self._set_setting("bg_color", c))
            form.addRow("Text Color:", fg_btn)
            form.addRow("Background:", bg_btn)

            bg_op = QSlider(Qt.Orientation.Horizontal)
            bg_op.setRange(0, 100)
            bg_op.setValue(int(round(float(s.get("bg_opacity", 0.45)) * 100)))
            bg_op.valueChanged.connect(lambda v: self._set_setting("bg_opacity", v / 100.0))
            form.addRow("BG Opacity:", bg_op)

        elif st == SourceType.TIMER.value:
            mode_c = QComboBox()
            mode_c.addItem("Countdown Timer", "countdown")
            mode_c.addItem("Live Clock (HH:MM:SS)", "clock")
            mode_c.addItem("Stopwatch", "stopwatch")
            idx = mode_c.findData(str(s.get("mode", "countdown")))
            if idx >= 0:
                mode_c.setCurrentIndex(idx)
            mode_c.currentIndexChanged.connect(lambda _: self._set_setting("mode", mode_c.currentData()))
            form.addRow("Timer Mode:", mode_c)

            dur = QSpinBox()
            dur.setRange(5, 7200)
            dur.setSuffix(" sec")
            dur.setValue(int(s.get("duration_sec", 300)))
            dur.valueChanged.connect(lambda v: self._set_setting("duration_sec", v))
            form.addRow("Countdown Duration:", dur)

            pre = QLineEdit(str(s.get("prefix", "STARTING IN ")))
            pre.textChanged.connect(lambda t: self._set_setting("prefix", t))
            form.addRow("Prefix Label:", pre)

            done_e = QLineEdit(str(s.get("done_text", "WE ARE LIVE!")))
            done_e.textChanged.connect(lambda t: self._set_setting("done_text", t))
            form.addRow("Finished Text:", done_e)

            acc_btn = ColorPickerButton(str(s.get("accent_color", "#5b8cff")), lambda c: self._set_setting("accent_color", c))
            form.addRow("Accent Border:", acc_btn)

            ctrl_row = QHBoxLayout()
            run_cb = QCheckBox("Timer Running")
            run_cb.setChecked(bool(s.get("running", True)))
            run_cb.toggled.connect(lambda v: self._set_setting("running", v))
            rst_btn = QPushButton("↺ Reset Timer")
            rst_btn.clicked.connect(lambda: self._set_setting("reset_token", int(s.get("reset_token", 0)) + 1))
            ctrl_row.addWidget(run_cb)
            ctrl_row.addWidget(rst_btn)
            form.addRow("Controls:", ctrl_row)

        elif st == SourceType.TICKER.value:
            txt = QLineEdit(str(s.get("text", "WELCOME TO THE STREAM")))
            txt.textChanged.connect(lambda t: self._set_setting("text", t))
            form.addRow("Ticker Text:", txt)

            badge = QLineEdit(str(s.get("badge_text", "LIVE")))
            badge.textChanged.connect(lambda t: self._set_setting("badge_text", t))
            form.addRow("Left Badge:", badge)

            spd = QSpinBox()
            spd.setRange(20, 400)
            spd.setSuffix(" px/s")
            spd.setValue(int(s.get("speed", 110)))
            spd.valueChanged.connect(lambda v: self._set_setting("speed", float(v)))
            form.addRow("Scroll Speed:", spd)

            acc = ColorPickerButton(str(s.get("accent_color", "#38bdf8")), lambda c: self._set_setting("accent_color", c))
            bg = ColorPickerButton(str(s.get("bg_color", "#1a2542")), lambda c: self._set_setting("bg_color", c))
            form.addRow("Accent Color:", acc)
            form.addRow("Bar Background:", bg)

        elif st == SourceType.SLIDESHOW.value:
            dir_row = QHBoxLayout()
            dir_edit = QLineEdit(str(s.get("folder", "")))
            dir_edit.textChanged.connect(lambda t: self._set_setting("folder", t))
            browse = QPushButton("Browse...")

            def _pick():
                d = QFileDialog.getExistingDirectory(self, "Select Slideshow Folder", dir_edit.text())
                if d:
                    dir_edit.setText(d)

            browse.clicked.connect(_pick)
            dir_row.addWidget(dir_edit, 1)
            dir_row.addWidget(browse)
            form.addRow("Images Folder:", dir_row)

            iv = self._dbl(1.0, 120.0, float(s.get("interval_sec", 5.0)), lambda v: self._set_setting("interval_sec", v))
            iv.setSuffix(" sec")
            form.addRow("Slide Interval:", iv)

        elif st == SourceType.COLOR.value:
            c1 = ColorPickerButton(str(s.get("color", "#111626")), lambda c: self._set_setting("color", c))
            grad_cb = QCheckBox("Enable vertical gradient")
            grad_cb.setChecked(bool(s.get("gradient", True)))
            c2 = ColorPickerButton(str(s.get("color2", "#1d2a45")), lambda c: self._set_setting("color2", c))
            c2.setEnabled(grad_cb.isChecked())
            grad_cb.toggled.connect(lambda v: (self._set_setting("gradient", v), c2.setEnabled(v)))
            form.addRow("Primary Color:", c1)
            form.addRow("", grad_cb)
            form.addRow("Secondary Color:", c2)

        elif st == SourceType.MEDIA.value:
            path_row = QHBoxLayout()
            path_edit = QLineEdit(str(s.get("path", "")))
            path_edit.textChanged.connect(lambda t: self._set_setting("path", t))
            browse = QPushButton("Browse...")

            def _browse():
                fn, _ = QFileDialog.getOpenFileName(self, "Select Video File", "", "Videos (*.mp4 *.mkv *.mov *.avi *.webm *.flv)")
                if fn:
                    path_edit.setText(fn)

            browse.clicked.connect(_browse)
            path_row.addWidget(path_edit, 1)
            path_row.addWidget(browse)
            form.addRow("Video File:", path_row)

            loop_cb = QCheckBox("Loop playback")
            loop_cb.setChecked(bool(s.get("loop", True)))
            loop_cb.toggled.connect(lambda v: self._set_setting("loop", v))
            form.addRow("", loop_cb)

            spd = self._dbl(0.25, 4.0, float(s.get("speed", 1.0)), lambda v: self._set_setting("speed", v))
            spd.setSingleStep(0.25)
            spd.setSuffix("x")
            form.addRow("Speed:", spd)

        elif st == SourceType.TEST_PATTERN.value:
            mode_combo = QComboBox()
            mode_combo.addItem("SMPTE Color Bars + Timecode", "smpte")
            mode_combo.addItem("Studio Camera Placeholder", "studio_cam")
            mode_combo.addItem("Green Screen Subject (Chroma Key Test)", "green_screen")
            idx = mode_combo.findData(str(s.get("mode", "smpte")))
            if idx >= 0:
                mode_combo.setCurrentIndex(idx)
            mode_combo.currentIndexChanged.connect(lambda _: self._set_setting("mode", mode_combo.currentData()))
            form.addRow("Pattern Mode:", mode_combo)

            lbl_edit = QLineEdit(str(s.get("label", "STUDIO FEED")))
            lbl_edit.textChanged.connect(lambda t: self._set_setting("label", t))
            form.addRow("Overlay Label:", lbl_edit)

            clk_cb = QCheckBox("Show live broadcast timecode")
            clk_cb.setChecked(bool(s.get("show_clock", True)))
            clk_cb.toggled.connect(lambda v: self._set_setting("show_clock", v))
            form.addRow("", clk_cb)

        elif st == SourceType.BROWSER.value:
            from pyobs.core.browser_source import BROWSER_WIDGET_PRESETS, DEFAULT_BROWSER_CSS, HAS_WEBENGINE

            preset_combo = QComboBox()
            self.browser_preset_combo = preset_combo
            for pid, plbl, _purl, _phtml in BROWSER_WIDGET_PRESETS:
                preset_combo.addItem(plbl, pid)
            cur_preset = str(s.get("preset", "url" if s.get("url") else "alert_demo"))
            pi = preset_combo.findData(cur_preset)
            if pi >= 0:
                preset_combo.setCurrentIndex(pi)

            url_edit = QLineEdit(str(s.get("url", "")))
            self.browser_url_edit = url_edit
            url_edit.setPlaceholderText("https://streamelements.com/overlay/...  or leave blank for preset widget")
            url_edit.textChanged.connect(lambda t: self._set_setting("url", t.strip()))

            def _apply_preset(_idx: int) -> None:
                pid = str(preset_combo.currentData() or "url")
                self._set_setting("preset", pid)
                for p_id, _plbl, p_url, p_html in BROWSER_WIDGET_PRESETS:
                    if p_id == pid:
                        if p_html:
                            self._set_setting("html", p_html)
                            self._set_setting("url", "")
                            url_edit.blockSignals(True)
                            url_edit.setText("")
                            url_edit.blockSignals(False)
                        else:
                            self._set_setting("html", "")
                        break

            preset_combo.currentIndexChanged.connect(_apply_preset)
            form.addRow("Quick Preset:", preset_combo)
            form.addRow("URL:", url_edit)

            res_row = QHBoxLayout()
            bw_spin = QSpinBox()
            bw_spin.setRange(120, 3840)
            bw_spin.setValue(int(s.get("width", 800)))
            bw_spin.setSuffix(" px")
            bw_spin.valueChanged.connect(lambda v: self._set_setting("width", int(v)))

            bh_spin = QSpinBox()
            bh_spin.setRange(80, 2160)
            bh_spin.setValue(int(s.get("height", 450)))
            bh_spin.setSuffix(" px")
            bh_spin.valueChanged.connect(lambda v: self._set_setting("height", int(v)))

            fps_spin = QSpinBox()
            fps_spin.setRange(5, 60)
            fps_spin.setValue(int(s.get("fps", 30)))
            fps_spin.setSuffix(" FPS")
            fps_spin.valueChanged.connect(lambda v: self._set_setting("fps", int(v)))

            res_row.addWidget(QLabel("W:"))
            res_row.addWidget(bw_spin)
            res_row.addWidget(QLabel("H:"))
            res_row.addWidget(bh_spin)
            res_row.addWidget(fps_spin)
            form.addRow("Browser Viewport:", res_row)

            trans_cb = QCheckBox("Transparent background (recommended for stream alerts & chat)")
            trans_cb.setChecked(bool(s.get("transparent", True)))
            trans_cb.toggled.connect(lambda v: self._set_setting("transparent", v))
            form.addRow("", trans_cb)

            mute_cb = QCheckBox("Mute browser audio")
            mute_cb.setChecked(bool(s.get("mute_audio", False)))
            mute_cb.toggled.connect(lambda v: self._set_setting("mute_audio", v))
            form.addRow("", mute_cb)

            css_edit = QPlainTextEdit(str(s.get("custom_css", DEFAULT_BROWSER_CSS)))
            self.browser_css_edit = css_edit
            css_edit.setMaximumHeight(68)
            css_edit.textChanged.connect(lambda: self._set_setting("custom_css", css_edit.toPlainText()))
            form.addRow("Custom CSS:", css_edit)

            act_row = QHBoxLayout()
            reload_btn = QPushButton("🔄 Reload Page")
            reload_btn.clicked.connect(
                lambda: self._set_setting("reload_nonce", int(self.source.settings.get("reload_nonce", 0)) + 1)
            )
            eng_lbl = QLabel("Engine: Chromium (WebEngine Ready)" if HAS_WEBENGINE else "Engine: Fallback (PyQt6-WebEngine missing)")
            eng_lbl.setStyleSheet("color: #6ee7b7; font-size: 11px;" if HAS_WEBENGINE else "color: #fbbf24; font-size: 11px;")
            act_row.addWidget(reload_btn)
            act_row.addWidget(eng_lbl, 1)
            form.addRow("", act_row)

    def _restore_snapshot(self) -> None:
        restored = SourceConfig.from_dict(self._snapshot)
        self.source.name = restored.name
        self.source.x = restored.x
        self.source.y = restored.y
        self.source.width = restored.width
        self.source.height = restored.height
        self.source.rotation = restored.rotation
        self.source.opacity = restored.opacity
        self.source.settings = restored.settings

    def _cancel_and_revert(self) -> None:
        self.reject()

    def reject(self) -> None:
        self._restore_snapshot()
        super().reject()


class FiltersDialog(QDialog):
    """Effect Filters manager with live checkerboard preview (Chroma Key, Shape Mask, BG Blur, Face Track, etc.)."""

    def __init__(self, source: SourceConfig, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.source = source
        self.setWindowTitle(f"Effect Filters — {source.name}")
        self.resize(800, 540)

        self._preview_backend = create_source_backend(source)
        self._checker = self._make_checkerboard(420, 236)

        root = QVBoxLayout(self)
        splitter = QSplitter(Qt.Orientation.Horizontal)

        left = QWidget()
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(0, 0, 4, 0)
        left_lay.addWidget(QLabel("Active Effects (applied top to bottom):"))

        self.filter_list = QListWidget()
        self.filter_list.currentRowChanged.connect(self._on_select_filter)
        self.filter_list.itemChanged.connect(self._on_item_checked)
        left_lay.addWidget(self.filter_list, 1)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(4)
        add_btn = QPushButton("+ Add Effect")
        add_btn.setObjectName("toolBtn")
        add_btn.clicked.connect(self._show_add_menu)
        rem_btn = QPushButton("−")
        rem_btn.setObjectName("toolBtn")
        rem_btn.clicked.connect(self._remove_filter)
        up_btn = QPushButton("▲")
        up_btn.setObjectName("toolBtn")
        up_btn.clicked.connect(lambda: self._move_filter(-1))
        dn_btn = QPushButton("▼")
        dn_btn.setObjectName("toolBtn")
        dn_btn.clicked.connect(lambda: self._move_filter(1))
        for b in (add_btn, rem_btn, up_btn, dn_btn):
            btn_row.addWidget(b)
        btn_row.addStretch(1)
        left_lay.addLayout(btn_row)
        splitter.addWidget(left)

        right = QWidget()
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(6, 0, 0, 0)

        self.preview_lbl = QLabel()
        self.preview_lbl.setFixedSize(420, 236)
        self.preview_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_lbl.setStyleSheet("background-color: #0d1017; border: 1px solid #2b354f; border-radius: 8px;")
        right_lay.addWidget(self.preview_lbl, alignment=Qt.AlignmentFlag.AlignHCenter)

        self.params_box = QGroupBox("Effect Parameters")
        self.params_layout = QFormLayout(self.params_box)
        right_lay.addWidget(self.params_box, 1)
        splitter.addWidget(right)
        splitter.setSizes([270, 510])
        root.addWidget(splitter, 1)

        close_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close_box.rejected.connect(self.accept)
        root.addWidget(close_box)

        self._rebuild_list()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh_preview)
        self._timer.start(66)

    @staticmethod
    def _make_checkerboard(w: int, h: int, cell: int = 12) -> np.ndarray:
        yy, xx = np.indices((h, w))
        board = ((xx // cell) + (yy // cell)) % 2
        img = np.empty((h, w, 3), dtype=np.uint8)
        img[board == 0] = (50, 56, 70)
        img[board == 1] = (30, 34, 44)
        return img

    def _refresh_preview(self) -> None:
        w, h = 420, 236
        frame = self._preview_backend.get_frame(w, h)
        if frame is None:
            return
        filtered = apply_filters(frame, self.source.filters)
        if filtered.shape[1] != w or filtered.shape[0] != h:
            filtered = cv2.resize(filtered, (w, h), interpolation=cv2.INTER_AREA)

        if filtered.ndim == 3 and filtered.shape[2] == 4:
            a = filtered[:, :, 3:4].astype(np.uint16)
            comp = ((filtered[:, :, :3].astype(np.uint16) * a
                     + self._checker.astype(np.uint16) * (255 - a)) // 255).astype(np.uint8)
        elif filtered.ndim == 2:
            comp = cv2.cvtColor(filtered, cv2.COLOR_GRAY2BGR)
        else:
            comp = filtered[:, :, :3]
        comp = np.ascontiguousarray(comp)
        qimg = QImage(comp.data, w, h, w * 3, QImage.Format.Format_BGR888)
        self.preview_lbl.setPixmap(QPixmap.fromImage(qimg.copy()))

    def done(self, r: int) -> None:  # noqa: D401 - stop preview on any close path (Esc, X, OK)
        try:
            self._timer.stop()
            backend = getattr(self, "_preview_backend", None)
            if backend is not None and hasattr(backend, "close"):
                backend.close()
        except Exception:
            pass
        super().done(r)

    def _rebuild_list(self, select_row: int = 0) -> None:
        self.filter_list.blockSignals(True)
        self.filter_list.clear()
        for flt in self.source.filters:
            item = QListWidgetItem(flt.name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if flt.enabled else Qt.CheckState.Unchecked)
            self.filter_list.addItem(item)
        self.filter_list.blockSignals(False)
        if self.source.filters:
            row = max(0, min(select_row, len(self.source.filters) - 1))
            self.filter_list.setCurrentRow(row)
            self._build_params_ui(self.source.filters[row])
        else:
            self._clear_params_ui("Click '+ Add Effect' for Chroma Key, Shape Mask, BG Blur, Face Track, Color...")

    def _on_item_checked(self, item: QListWidgetItem) -> None:
        row = self.filter_list.row(item)
        if 0 <= row < len(self.source.filters):
            self.source.filters[row].enabled = item.checkState() == Qt.CheckState.Checked

    def _on_select_filter(self, row: int) -> None:
        if 0 <= row < len(self.source.filters):
            self._build_params_ui(self.source.filters[row])
        else:
            self._clear_params_ui("Select an effect to tune parameters.")

    def _show_add_menu(self) -> None:
        menu = QMenu(self)
        choices = [
            (FilterType.CHROMA_KEY, "Chroma Key (Green / Blue Screen)"),
            (FilterType.SHAPE_MASK, "Shape Mask & Border (Circle / Rounded / Hex)"),
            (FilterType.BG_BLUR, "Background Blur (No Green Screen)"),
            (FilterType.FACE_TRACK, "Auto-Frame Face Tracking"),
            (FilterType.COLOR_CORRECTION, "Color Correction"),
            (FilterType.SHARPEN, "Sharpen (Crisp Text / Video)"),
            (FilterType.BLUR, "Gaussian Blur"),
            (FilterType.CROP, "Crop / Pad"),
            (FilterType.FLIP, "Flip / Mirror"),
            (FilterType.VIGNETTE, "Vignette"),
        ]
        actions = {menu.addAction(label): ftype for ftype, label in choices}
        chosen = menu.exec(self.cursor().pos())
        if chosen in actions:
            self.source.filters.append(FilterConfig.create_default(actions[chosen]))
            self._rebuild_list(len(self.source.filters) - 1)

    def _remove_filter(self) -> None:
        row = self.filter_list.currentRow()
        if 0 <= row < len(self.source.filters):
            self.source.filters.pop(row)
            self._rebuild_list(max(0, row - 1))

    def _move_filter(self, delta: int) -> None:
        row = self.filter_list.currentRow()
        nxt = row + delta
        if 0 <= row < len(self.source.filters) and 0 <= nxt < len(self.source.filters):
            self.source.filters[row], self.source.filters[nxt] = self.source.filters[nxt], self.source.filters[row]
            self._rebuild_list(nxt)

    def _clear_params_ui(self, placeholder: str = "") -> None:
        while self.params_layout.rowCount() > 0:
            self.params_layout.removeRow(0)
        if placeholder:
            lbl = QLabel(placeholder)
            lbl.setWordWrap(True)
            lbl.setStyleSheet("color: #8c95ad;")
            self.params_layout.addRow(lbl)

    def _add_slider(self, label: str, flt: FilterConfig, key: str, min_val: float, max_val: float, scale: float = 1.0, suffix: str = "") -> None:
        row = QHBoxLayout()
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(int(round(min_val * scale)), int(round(max_val * scale)))
        cur = float(flt.params.get(key, min_val))
        slider.setValue(int(round(cur * scale)))
        val_lbl = QLabel(f"{cur:.2f}{suffix}" if scale > 1 else f"{int(round(cur))}{suffix}")
        val_lbl.setMinimumWidth(52)

        def _on_val(iv: int):
            v = iv / scale if scale > 1 else iv
            flt.params[key] = v
            val_lbl.setText(f"{v:.2f}{suffix}" if scale > 1 else f"{int(v)}{suffix}")

        slider.valueChanged.connect(_on_val)
        row.addWidget(slider, 1)
        row.addWidget(val_lbl)
        self.params_layout.addRow(label, row)

    def _build_params_ui(self, flt: FilterConfig) -> None:
        self._clear_params_ui()
        ft = flt.filter_type
        self.params_box.setTitle(f"Parameters — {flt.name}")

        if ft == FilterType.CHROMA_KEY.value:
            color_row = QHBoxLayout()
            picker = ColorPickerButton(str(flt.params.get("key_color", "#00ff00")), lambda c: flt.params.__setitem__("key_color", c))
            color_row.addWidget(picker)
            for label, hx in (("Green", "#00ff00"), ("Blue", "#0000ff"), ("Magenta", "#ff00ff")):
                b = QPushButton(label)
                b.setObjectName("toolBtn")
                b.clicked.connect(lambda _c, hex_c=hx: (flt.params.__setitem__("key_color", hex_c), picker.set_hex(hex_c)))
                color_row.addWidget(b)
            self.params_layout.addRow("Key Color:", color_row)
            self._add_slider("Similarity:", flt, "similarity", 1, 100, 1)
            self._add_slider("Smoothness:", flt, "smoothness", 0, 100, 1)
            self._add_slider("Spill Reduction:", flt, "spill_reduction", 0, 100, 1)

        elif ft == FilterType.SHAPE_MASK.value:
            sh = QComboBox()
            for lbl, key in (("Rounded Rectangle", "rounded"), ("Circle", "circle"), ("Hexagon", "hexagon"), ("Diamond", "diamond")):
                sh.addItem(lbl, key)
            idx = sh.findData(str(flt.params.get("shape", "rounded")))
            if idx >= 0:
                sh.setCurrentIndex(idx)
            sh.currentIndexChanged.connect(lambda _: flt.params.__setitem__("shape", sh.currentData()))
            self.params_layout.addRow("Frame Shape:", sh)
            self._add_slider("Corner Radius:", flt, "corner_radius", 6, 160, 1, " px")
            self._add_slider("Border Width:", flt, "border_width", 0, 20, 1, " px")
            bcol = ColorPickerButton(str(flt.params.get("border_color", "#5b8cff")), lambda c: flt.params.__setitem__("border_color", c))
            self.params_layout.addRow("Border Color:", bcol)

        elif ft == FilterType.BG_BLUR.value:
            self._add_slider("Blur Strength:", flt, "blur_strength", 5, 55, 1, " px")
            self._add_slider("Focus Area:", flt, "focus_radius", 0.30, 0.95, 100)

        elif ft == FilterType.FACE_TRACK.value:
            self._add_slider("Auto-Zoom:", flt, "zoom", 1.10, 2.00, 100, "x")
            self._add_slider("Tracking Speed:", flt, "smoothing", 0.05, 0.50, 100)

        elif ft == FilterType.COLOR_CORRECTION.value:
            self._add_slider("Brightness:", flt, "brightness", -1.0, 1.0, 100)
            self._add_slider("Contrast:", flt, "contrast", 0.0, 3.0, 100)
            self._add_slider("Saturation:", flt, "saturation", 0.0, 3.0, 100)
            self._add_slider("Gamma:", flt, "gamma", 0.2, 3.0, 100)
            self._add_slider("Hue Shift:", flt, "hue_shift", -180, 180, 1, "°")
            self._add_slider("Opacity:", flt, "opacity", 0.0, 1.0, 100)

        elif ft == FilterType.BLUR.value:
            self._add_slider("Blur Radius:", flt, "strength", 1, 51, 1, " px")

        elif ft == FilterType.SHARPEN.value:
            self._add_slider("Sharpen Amount:", flt, "amount", 0.0, 3.0, 100)

        elif ft == FilterType.CROP.value:
            for side in ("left", "right", "top", "bottom"):
                sp = QSpinBox()
                sp.setRange(0, 2000)
                sp.setSuffix(" px")
                sp.setValue(int(flt.params.get(side, 0)))
                sp.valueChanged.connect(lambda v, k=side: flt.params.__setitem__(k, v))
                self.params_layout.addRow(f"Crop {side.title()}:", sp)

        elif ft == FilterType.FLIP.value:
            h_cb = QCheckBox("Flip Horizontal (Mirror)")
            h_cb.setChecked(bool(flt.params.get("horizontal", True)))
            h_cb.toggled.connect(lambda v: flt.params.__setitem__("horizontal", v))
            v_cb = QCheckBox("Flip Vertical")
            v_cb.setChecked(bool(flt.params.get("vertical", False)))
            v_cb.toggled.connect(lambda v: flt.params.__setitem__("vertical", v))
            self.params_layout.addRow("", h_cb)
            self.params_layout.addRow("", v_cb)

        elif ft == FilterType.VIGNETTE.value:
            self._add_slider("Vignette Strength:", flt, "strength", 0.0, 1.0, 100)

    def closeEvent(self, event) -> None:
        self._timer.stop()
        self._preview_backend.close()
        super().closeEvent(event)

    def accept(self) -> None:
        self._timer.stop()
        self._preview_backend.close()
        super().accept()


class SettingsDialog(QDialog):
    """Tabbed Settings dialog: Stream (Multi-RTMP), Output & Compressor, Video Quality, Audio, Hotkeys."""

    def __init__(self, project: StudioProject, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.project = project
        self._extra_dests = [StreamDestination.from_dict(d.to_dict()) for d in project.stream.extra_destinations]
        self.setWindowTitle("Studio Settings")
        self.resize(670, 540)

        root = QVBoxLayout(self)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        self._build_stream_tab()
        self._build_output_tab()
        self._build_video_tab()
        self._build_audio_tab()
        self._build_hotkeys_tab()

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._apply_and_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _build_stream_tab(self) -> None:
        self._stream_opt_worker: Optional[QThread] = None
        outer = QWidget()
        outer_lay = QVBoxLayout(outer)
        outer_lay.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setSpacing(10)
        st = self.project.stream

        # Top quick-optimize banner
        opt_box = QGroupBox("Recommended Stream Setup & Auto-Optimizer (Fixes Twitch UNSTABLE)")
        opt_lay = QVBoxLayout(opt_box)
        opt_row = QHBoxLayout()

        self.stream_profile_combo = QComboBox()
        for key, cfg in STREAM_PRESETS.items():
            self.stream_profile_combo.addItem(cfg["label"], key)
        self.stream_profile_combo.addItem("Custom Settings", "custom")
        pi = self.stream_profile_combo.findData(st.stream_profile)
        self.stream_profile_combo.setCurrentIndex(pi if pi >= 0 else self.stream_profile_combo.count() - 1)
        self.stream_profile_combo.currentIndexChanged.connect(self._on_stream_preset_selected)

        self.btn_auto_optimize = QPushButton("⚡ Auto-Optimize (Speed & Ping Test)")
        self.btn_auto_optimize.setToolTip(
            "Measures your real upload speed and pings Twitch regional servers to pick the safest bitrate & closest ingest"
        )
        self.btn_auto_optimize.clicked.connect(self._run_stream_auto_optimize)

        opt_row.addWidget(self.stream_profile_combo, 1)
        opt_row.addWidget(self.btn_auto_optimize)
        opt_lay.addLayout(opt_row)

        self.stream_advisor_lbl = QLabel("")
        self.stream_advisor_lbl.setWordWrap(True)
        self.stream_advisor_lbl.setStyleSheet(
            "padding: 6px 10px; border-radius: 6px; font-size: 12px; font-weight: 600;"
        )
        opt_lay.addWidget(self.stream_advisor_lbl)
        lay.addWidget(opt_box)

        form = QFormLayout()
        form.setSpacing(8)

        self.stream_service = QComboBox()
        for name in STREAM_SERVICES:
            self.stream_service.addItem(name)
        idx = self.stream_service.findText(st.service)
        if idx >= 0:
            self.stream_service.setCurrentIndex(idx)

        self.stream_ingest = QComboBox()
        for iname, iurl in TWITCH_INGEST_SERVERS:
            self.stream_ingest.addItem(iname, iurl)
        ing_idx = self.stream_ingest.findData(st.server_url)
        if ing_idx >= 0:
            self.stream_ingest.setCurrentIndex(ing_idx)
        self.stream_ingest.currentIndexChanged.connect(self._on_twitch_ingest_changed)

        self.stream_url = QLineEdit(st.server_url)
        self.stream_service.currentTextChanged.connect(self._on_stream_service_changed)

        key_row = QHBoxLayout()
        self.stream_key = QLineEdit(st.stream_key)
        self.stream_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.stream_key.setPlaceholderText("Paste your primary stream key")
        show_btn = QPushButton("Show")
        show_btn.setCheckable(True)
        show_btn.toggled.connect(
            lambda c: (
                self.stream_key.setEchoMode(QLineEdit.EchoMode.Normal if c else QLineEdit.EchoMode.Password),
                show_btn.setText("Hide" if c else "Show"),
            )
        )
        key_row.addWidget(self.stream_key, 1)
        key_row.addWidget(show_btn)

        # Independent Stream Resolution & FPS (prevents 4K/144fps recording from breaking Twitch!)
        self.stream_res_combo = QComboBox()
        res_choices = [
            ("Auto (Safe RTMP cap ≤ 1080p)", "0x0"),
            ("1920x1080 (Full HD 1080p)", "1920x1080"),
            ("1664x936 (936p Crisp Sweet-Spot)", "1664x936"),
            ("1280x720 (720p Rock-Solid)", "1280x720"),
            ("854x480 (480p Low Bandwidth)", "854x480"),
            ("2560x1440 (1440p YouTube QHD)", "2560x1440"),
        ]
        for lbl, dims in res_choices:
            self.stream_res_combo.addItem(lbl, dims)
        ri = self.stream_res_combo.findData(f"{st.stream_width}x{st.stream_height}")
        if ri >= 0:
            self.stream_res_combo.setCurrentIndex(ri)
        self.stream_res_combo.currentIndexChanged.connect(self._update_stream_advisor)

        self.stream_fps_combo = QComboBox()
        for lbl, val in [("Auto (Safe RTMP cap ≤ 60 FPS)", 0), ("60 FPS", 60), ("30 FPS", 30)]:
            self.stream_fps_combo.addItem(lbl, val)
        fi = self.stream_fps_combo.findData(st.stream_fps)
        if fi >= 0:
            self.stream_fps_combo.setCurrentIndex(fi)
        self.stream_fps_combo.currentIndexChanged.connect(self._update_stream_advisor)

        self.stream_vbr = QSpinBox()
        self.stream_vbr.setRange(800, 30000)
        self.stream_vbr.setSingleStep(250)
        self.stream_vbr.setSuffix(" kbps")
        self.stream_vbr.setValue(st.video_bitrate_kbps)
        self.stream_vbr.valueChanged.connect(self._update_stream_advisor)

        self.stream_abr = QComboBox()
        for br in (96, 128, 160, 192, 256, 320):
            self.stream_abr.addItem(f"{br} kbps", br)
        ai = self.stream_abr.findData(st.audio_bitrate_kbps)
        if ai >= 0:
            self.stream_abr.setCurrentIndex(ai)

        self.stream_encoder = QComboBox()
        for lbl, code in (
            ("Auto (Fastest GPU NVENC/AMF/QSV → x264)", "auto"),
            ("NVIDIA NVENC H.264 (GPU)", "h264_nvenc"),
            ("AMD AMF H.264 (GPU)", "h264_amf"),
            ("Intel QuickSync H.264 (GPU)", "h264_qsv"),
            ("Apple VideoToolbox H.264 (GPU)", "h264_videotoolbox"),
            ("Software x264 (CPU)", "libx264"),
        ):
            self.stream_encoder.addItem(lbl, code)
        ei = self.stream_encoder.findData(st.encoder)
        if ei >= 0:
            self.stream_encoder.setCurrentIndex(ei)

        self.stream_rate_control = QComboBox()
        self.stream_rate_control.addItem("Strict CBR (Recommended — fixes Twitch UNSTABLE)", "cbr")
        self.stream_rate_control.addItem("VBR (Variable Bitrate)", "vbr")
        rci = self.stream_rate_control.findData(st.rate_control)
        if rci >= 0:
            self.stream_rate_control.setCurrentIndex(rci)
        self.stream_rate_control.currentIndexChanged.connect(self._update_stream_advisor)

        self.stream_preset = QComboBox()
        for p in ("ultrafast", "superfast", "veryfast", "faster", "fast", "medium"):
            self.stream_preset.addItem(p)
        self.stream_preset.setCurrentText(st.preset)

        self.stream_keyint = QSpinBox()
        self.stream_keyint.setRange(1, 10)
        self.stream_keyint.setSuffix(" sec")
        self.stream_keyint.setValue(st.keyframe_interval_sec)
        self.stream_keyint.valueChanged.connect(self._update_stream_advisor)

        self.stream_low_latency_cb = QCheckBox(
            "Low-Latency Mode (TCP_NODELAY + instant FLV flush + zerolatency)"
        )
        self.stream_low_latency_cb.setChecked(st.low_latency)

        self.stream_auto_reconnect_cb = QCheckBox(
            "Auto-Reconnect automatically if internet drops (up to 10 retries)"
        )
        self.stream_auto_reconnect_cb.setChecked(st.auto_reconnect)

        self.stream_bw_test_cb = QCheckBox(
            "Twitch Bandwidth Test Mode (?bandwidthtest=true — test stability without going live!)"
        )
        self.stream_bw_test_cb.setChecked(st.bandwidth_test_mode)

        self.stream_archive_cb = QCheckBox(
            "Auto-save local recording while streaming (so you can compress for Discord after)"
        )
        self.stream_archive_cb.setChecked(st.auto_archive_stream)

        form.addRow("Primary Service:", self.stream_service)
        form.addRow("Twitch Ingest Server:", self.stream_ingest)
        form.addRow("Server URL:", self.stream_url)
        form.addRow("Stream Key:", key_row)
        form.addRow("Stream Resolution:", self.stream_res_combo)
        form.addRow("Stream FPS:", self.stream_fps_combo)
        form.addRow("Video Bitrate:", self.stream_vbr)
        form.addRow("Audio Bitrate:", self.stream_abr)
        form.addRow("Video Encoder:", self.stream_encoder)
        form.addRow("Rate Control:", self.stream_rate_control)
        form.addRow("CPU Preset:", self.stream_preset)
        form.addRow("Keyframe Interval:", self.stream_keyint)
        form.addRow("", self.stream_low_latency_cb)
        form.addRow("", self.stream_auto_reconnect_cb)
        form.addRow("", self.stream_bw_test_cb)
        form.addRow("", self.stream_archive_cb)
        lay.addLayout(form)

        # Multi-RTMP extra destinations
        multi_box = QGroupBox("Multi-RTMP Restreaming (Stream to YouTube + Twitch + Kick simultaneously)")
        m_lay = QVBoxLayout(multi_box)
        self.extra_list = QListWidget()
        self.extra_list.setMaximumHeight(96)
        m_lay.addWidget(self.extra_list)

        m_btns = QHBoxLayout()
        add_dest = QPushButton("+ Add Extra Stream Target")
        add_dest.clicked.connect(self._add_extra_dest)
        rem_dest = QPushButton("Remove Selected")
        rem_dest.clicked.connect(self._remove_extra_dest)
        m_btns.addWidget(add_dest)
        m_btns.addWidget(rem_dest)
        m_btns.addStretch(1)
        m_lay.addLayout(m_btns)
        lay.addWidget(multi_box)

        scroll.setWidget(tab)
        outer_lay.addWidget(scroll)
        self._refresh_extra_dests()
        self._sync_twitch_ingest_visibility()
        self._update_stream_advisor()
        self.tabs.addTab(outer, "Stream & Multi-RTMP")

    def _sync_twitch_ingest_visibility(self) -> None:
        is_twitch = "twitch" in self.stream_service.currentText().lower()
        self.stream_ingest.setEnabled(is_twitch)
        self.stream_bw_test_cb.setEnabled(is_twitch)

    def _on_stream_service_changed(self, svc: str) -> None:
        if svc in STREAM_SERVICES:
            self.stream_url.setText(STREAM_SERVICES[svc])
        self._sync_twitch_ingest_visibility()
        self._update_stream_advisor()

    def _on_twitch_ingest_changed(self) -> None:
        url = self.stream_ingest.currentData()
        if url and "twitch" in self.stream_service.currentText().lower():
            self.stream_url.setText(str(url))

    def _on_stream_preset_selected(self) -> None:
        key = str(self.stream_profile_combo.currentData() or "")
        cfg = STREAM_PRESETS.get(key)
        if not cfg:
            return
        ri = self.stream_res_combo.findData(f"{int(cfg['width'])}x{int(cfg['height'])}")
        if ri >= 0:
            self.stream_res_combo.setCurrentIndex(ri)
        fi = self.stream_fps_combo.findData(int(cfg["fps"]))
        if fi >= 0:
            self.stream_fps_combo.setCurrentIndex(fi)
        self.stream_vbr.setValue(int(cfg["video_bitrate_kbps"]))
        ai = self.stream_abr.findData(int(cfg["audio_bitrate_kbps"]))
        if ai >= 0:
            self.stream_abr.setCurrentIndex(ai)
        self.stream_keyint.setValue(int(cfg["keyframe_interval_sec"]))
        self.stream_preset.setCurrentText(str(cfg["preset"]))
        rci = self.stream_rate_control.findData(str(cfg["rate_control"]))
        if rci >= 0:
            self.stream_rate_control.setCurrentIndex(rci)
        self.stream_low_latency_cb.setChecked(bool(cfg["low_latency"]))
        self._update_stream_advisor()

    def _parse_stream_res_combo(self) -> Tuple[int, int]:
        raw = str(self.stream_res_combo.currentData() or "0x0")
        try:
            ws, hs = raw.split("x", 1)
            return int(ws), int(hs)
        except Exception:
            return 0, 0

    def _update_stream_advisor(self) -> None:
        w, h = self._parse_stream_res_combo()
        if w <= 0 or h <= 0:
            w, h = min(1920, self.project.video.output_width), min(1080, self.project.video.output_height)
        fps = int(self.stream_fps_combo.currentData() or 0) or min(60, self.project.video.fps)
        severity, msg = advise_bitrate(
            bitrate_kbps=self.stream_vbr.value(),
            width=w,
            height=h,
            fps=fps,
            service=self.stream_service.currentText(),
            keyframe_sec=self.stream_keyint.value(),
            rate_control=str(self.stream_rate_control.currentData() or "cbr"),
        )
        styles = {
            "ok": "background-color: #0f2a1d; color: #4ade80; border: 1px solid #1f5c3a;",
            "warn": "background-color: #2f230e; color: #fbbf24; border: 1px solid #6b4e16;",
            "danger": "background-color: #361318; color: #f87171; border: 1px solid #7f1d1d;",
        }
        prefix = {"ok": "✓ ", "warn": "⚠ ", "danger": "⛔ "}.get(severity, "")
        self.stream_advisor_lbl.setText(f"{prefix}{msg}")
        self.stream_advisor_lbl.setStyleSheet(
            f"{styles.get(severity, styles['ok'])} padding: 6px 10px; border-radius: 6px; font-size: 12px; font-weight: 600;"
        )

    def _run_stream_auto_optimize(self) -> None:
        if self._stream_opt_worker is not None and self._stream_opt_worker.isRunning():
            return
        svc = self.stream_service.currentText()
        cur_url = self.stream_url.text().strip()
        self.btn_auto_optimize.setEnabled(False)
        self.btn_auto_optimize.setText("⏳ Testing upload & ingest ping...")
        self.stream_advisor_lbl.setText(f"Running upload speed test & pinging {svc} ingest server (~3–5 sec)...")

        class _OptThread(QThread):
            finished_report = pyqtSignal(object)

            def run(self_inner) -> None:
                self_inner.finished_report.emit(
                    run_stream_optimizer(service=svc, timeout=5.0, current_server_url=cur_url)
                )

        worker = _OptThread(self)
        self._stream_opt_worker = worker

        def _on_done(report) -> None:
            self.btn_auto_optimize.setEnabled(True)
            self.btn_auto_optimize.setText("⚡ Auto-Optimize (Speed & Ping Test)")
            rec = report.recommendation
            pi = self.stream_profile_combo.findData(rec.preset_key)
            if pi >= 0:
                self.stream_profile_combo.setCurrentIndex(pi)
            self.stream_vbr.setValue(int(rec.video_bitrate_kbps))
            self.stream_keyint.setValue(int(rec.keyframe_interval_sec))
            rci = self.stream_rate_control.findData("cbr")
            if rci >= 0:
                self.stream_rate_control.setCurrentIndex(rci)
            self.stream_low_latency_cb.setChecked(True)
            self.stream_auto_reconnect_cb.setChecked(True)

            # Update Twitch ingest dropdown with live ping measurements and select fastest!
            if "twitch" in self.stream_service.currentText().lower() and report.all_ingests:
                self.stream_ingest.blockSignals(True)
                self.stream_ingest.clear()
                for res in report.all_ingests:
                    ping_lbl = f"{res.ping_ms:.0f} ms" if res.reachable and res.ping_ms is not None else "unreachable"
                    self.stream_ingest.addItem(f"{res.name}  [{ping_lbl}]", res.url)
                if report.best_ingest is not None:
                    bi = self.stream_ingest.findData(report.best_ingest.url)
                    if bi >= 0:
                        self.stream_ingest.setCurrentIndex(bi)
                    self.stream_url.setText(report.best_ingest.url)
                self.stream_ingest.blockSignals(False)

            self.stream_advisor_lbl.setText(f"⚡ {report.summary}")
            self.stream_advisor_lbl.setStyleSheet(
                "background-color: #0f2a1d; color: #4ade80; border: 1px solid #1f5c3a; "
                "padding: 6px 10px; border-radius: 6px; font-size: 12px; font-weight: 600;"
            )

        worker.finished_report.connect(_on_done)
        worker.start()

    def done(self, r: int) -> None:
        w = getattr(self, "_stream_opt_worker", None)
        if w is not None and w.isRunning():
            w.wait(3000)
        super().done(r)

    def _refresh_extra_dests(self) -> None:
        self.extra_list.clear()
        for d in self._extra_dests:
            item = QListWidgetItem(f"{d.service} — {d.server_url}")
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if d.enabled else Qt.CheckState.Unchecked)
            self.extra_list.addItem(item)

    def _add_extra_dest(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Add Extra RTMP Destination")
        fl = QFormLayout(dlg)
        svc = QComboBox()
        for name in STREAM_SERVICES:
            svc.addItem(name)
        url = QLineEdit(STREAM_SERVICES["YouTube - RTMPS"])
        svc.setCurrentText("YouTube - RTMPS")
        svc.currentTextChanged.connect(lambda s: url.setText(STREAM_SERVICES.get(s, url.text())))
        key = QLineEdit()
        key.setEchoMode(QLineEdit.EchoMode.Password)
        fl.addRow("Service:", svc)
        fl.addRow("Server URL:", url)
        fl.addRow("Stream Key:", key)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        fl.addRow(btns)
        if dlg.exec() == QDialog.DialogCode.Accepted and url.text().strip():
            self._extra_dests.append(
                StreamDestination(
                    name=svc.currentText(),
                    service=svc.currentText(),
                    server_url=url.text().strip(),
                    stream_key=key.text().strip(),
                    enabled=True,
                )
            )
            self._refresh_extra_dests()

    def _remove_extra_dest(self) -> None:
        row = self.extra_list.currentRow()
        if 0 <= row < len(self._extra_dests):
            self._extra_dests.pop(row)
            self._refresh_extra_dests()

    def _build_output_tab(self) -> None:
        tab = QWidget()
        form = QFormLayout(tab)
        rec = self.project.recording

        dir_row = QHBoxLayout()
        self.rec_dir = QLineEdit(rec.output_dir)
        browse = QPushButton("Browse...")

        def _pick_dir():
            d = QFileDialog.getExistingDirectory(self, "Select Recordings Folder", self.rec_dir.text())
            if d:
                self.rec_dir.setText(d)

        browse.clicked.connect(_pick_dir)
        dir_row.addWidget(self.rec_dir, 1)
        dir_row.addWidget(browse)

        self.rec_format = QComboBox()
        for fmt in ("mp4", "mkv", "mov", "flv"):
            self.rec_format.addItem(fmt.upper(), fmt)
        fi = self.rec_format.findData(rec.container)
        if fi >= 0:
            self.rec_format.setCurrentIndex(fi)

        self.rec_codec = QComboBox()
        for c in (
            "libx264",
            "libx265",
            "h264_nvenc",
            "hevc_nvenc",
            "h264_videotoolbox",
            "hevc_videotoolbox",
            "h264_qsv",
            "h264_amf",
            "h264_vaapi",
        ):
            self.rec_codec.addItem(c)
        self.rec_codec.setCurrentText(rec.video_codec)

        self.rec_preset = QComboBox()
        for p in ("ultrafast", "superfast", "veryfast", "faster", "fast", "medium"):
            self.rec_preset.addItem(p)
        self.rec_preset.setCurrentText(rec.preset)

        self.rec_crf = QSpinBox()
        self.rec_crf.setRange(12, 30)
        self.rec_crf.setValue(rec.crf)
        self.rec_crf.setToolTip("Lower = sharper quality (14-18 is razor-sharp for desktop capture)")

        self.rec_vbr = QSpinBox()
        self.rec_vbr.setRange(2000, 60000)
        self.rec_vbr.setSingleStep(1000)
        self.rec_vbr.setSuffix(" kbps")
        self.rec_vbr.setValue(rec.video_bitrate_kbps)

        self.rec_abr = QComboBox()
        for br in (128, 160, 192, 256, 320):
            self.rec_abr.addItem(f"{br} kbps", br)
        ai = self.rec_abr.findData(rec.audio_bitrate_kbps)
        if ai >= 0:
            self.rec_abr.setCurrentIndex(ai)

        self.rec_replay = QSpinBox()
        self.rec_replay.setRange(5, 300)
        self.rec_replay.setSuffix(" seconds")
        self.rec_replay.setValue(max(5, min(300, int(rec.replay_buffer_seconds))))

        self.rec_prompt_compress = QCheckBox("After recording/stream ends, ask to Compress for Discord or Keep Normal")
        self.rec_prompt_compress.setChecked(rec.prompt_compress_on_finish)

        self.rec_pattern = QLineEdit(rec.filename_pattern)

        form.addRow("Recording Path:", dir_row)
        form.addRow("Format:", self.rec_format)
        form.addRow("Video Encoder:", self.rec_codec)
        form.addRow("Encoder Preset:", self.rec_preset)
        form.addRow("Quality (CRF, lower=sharper):", self.rec_crf)
        form.addRow("Max Video Bitrate:", self.rec_vbr)
        form.addRow("Audio Bitrate:", self.rec_abr)
        form.addRow("Replay Buffer Length:", self.rec_replay)
        form.addRow("Filename Pattern:", self.rec_pattern)
        form.addRow("", self.rec_prompt_compress)
        self.tabs.addTab(tab, "Recording & Compressor")

    def _build_video_tab(self) -> None:
        tab = QWidget()
        form = QFormLayout(tab)
        v = self.project.video

        self.quality_combo = QComboBox()
        for qkey, info in QUALITY_MODE_PRESETS.items():
            self.quality_combo.addItem(info["label"], qkey)
        qi = self.quality_combo.findData(v.quality_mode)
        if qi >= 0:
            self.quality_combo.setCurrentIndex(qi)

        res_list = [
            (3840, 2160),
            (2560, 1440),
            (1920, 1080),
            (1280, 720),
            (1080, 1920),
            (720, 1280),
            (854, 480),
        ]
        self.canvas_res = QComboBox()
        self.output_res = QComboBox()
        for w, h in res_list:
            key = f"{w}x{h}"
            self.canvas_res.addItem(key, key)
            self.output_res.addItem(key, key)
        ci = self.canvas_res.findData(f"{v.canvas_width}x{v.canvas_height}")
        if ci >= 0:
            self.canvas_res.setCurrentIndex(ci)
        oi = self.output_res.findData(f"{v.output_width}x{v.output_height}")
        if oi >= 0:
            self.output_res.setCurrentIndex(oi)

        self.fps_combo = QComboBox()
        for fps in (24, 30, 48, 60, 120, 144, 240):
            self.fps_combo.addItem(f"{fps} FPS", fps)
        fi = self.fps_combo.findData(v.fps)
        if fi >= 0:
            self.fps_combo.setCurrentIndex(fi)

        def _sync_preset():
            preset = QUALITY_MODE_PRESETS.get(str(self.quality_combo.currentData()))
            if not preset:
                return
            ci2 = self.canvas_res.findData(f"{preset['canvas_width']}x{preset['canvas_height']}")
            if ci2 >= 0:
                self.canvas_res.setCurrentIndex(ci2)
                self.output_res.setCurrentIndex(ci2)
            fi2 = self.fps_combo.findData(preset["fps"])
            if fi2 >= 0:
                self.fps_combo.setCurrentIndex(fi2)
            self.rec_vbr.setValue(preset["rec_bitrate_kbps"])
            self.rec_crf.setValue(preset["crf"])
            self.rec_preset.setCurrentText(preset["preset"])

        self.quality_combo.currentIndexChanged.connect(_sync_preset)

        form.addRow("Quality Mode Preset:", self.quality_combo)
        form.addRow("Base Canvas Resolution:", self.canvas_res)
        form.addRow("Output Resolution:", self.output_res)
        form.addRow("Frame Rate (FPS):", self.fps_combo)
        self.tabs.addTab(tab, "Video & Quality")

    def _build_audio_tab(self) -> None:
        tab = QWidget()
        form = QFormLayout(tab)
        a = self.project.audio

        self.sr_combo = QComboBox()
        for sr in (44100, 48000):
            self.sr_combo.addItem(f"{sr} Hz", sr)
        si = self.sr_combo.findData(a.sample_rate)
        if si >= 0:
            self.sr_combo.setCurrentIndex(si)

        self.ch_combo = QComboBox()
        self.ch_combo.addItem("Stereo (2 ch)", 2)
        self.ch_combo.addItem("Mono (1 ch)", 1)
        ci = self.ch_combo.findData(a.channels)
        if ci >= 0:
            self.ch_combo.setCurrentIndex(ci)

        self.remote_port_spin = QSpinBox()
        self.remote_port_spin.setRange(1024, 65535)
        self.remote_port_spin.setValue(self.project.remote_port)

        form.addRow("Sample Rate:", self.sr_combo)
        form.addRow("Channels:", self.ch_combo)
        form.addRow("Phone Web Remote Port:", self.remote_port_spin)
        self.tabs.addTab(tab, "Audio & Remote")

    def _build_hotkeys_tab(self) -> None:
        tab = QWidget()
        form = QFormLayout(tab)
        hk = self.project.hotkeys

        self.hk_rec = QKeySequenceEdit(QKeySequence(hk.toggle_recording))
        self.hk_stream = QKeySequenceEdit(QKeySequence(hk.toggle_streaming))
        self.hk_studio = QKeySequenceEdit(QKeySequence(hk.toggle_studio_mode))
        self.hk_trans = QKeySequenceEdit(QKeySequence(hk.trigger_transition))
        self.hk_mute = QKeySequenceEdit(QKeySequence(hk.mute_all))
        self.hk_replay = QKeySequenceEdit(QKeySequence(hk.save_replay))
        self.hk_discord = QKeySequenceEdit(QKeySequence(hk.copy_for_discord))
        self.hk_snap = QKeySequenceEdit(QKeySequence(hk.take_snapshot))
        self.hk_voice = QKeySequenceEdit(QKeySequence(hk.toggle_voice_changer))

        form.addRow("Start / Stop Recording:", self.hk_rec)
        form.addRow("Start / Stop Streaming:", self.hk_stream)
        form.addRow("Save Instant Replay:", self.hk_replay)
        form.addRow("Copy Last Clip for Discord:", self.hk_discord)
        form.addRow("Take Snapshot (PNG):", self.hk_snap)
        form.addRow("Toggle Voice Changer:", self.hk_voice)
        form.addRow("Toggle Studio Mode:", self.hk_studio)
        form.addRow("Trigger Transition:", self.hk_trans)
        form.addRow("Mute / Unmute All Audio:", self.hk_mute)
        self.tabs.addTab(tab, "Hotkeys")

    def _apply_and_accept(self) -> None:
        st = self.project.stream
        st.service = self.stream_service.currentText()
        st.server_url = normalize_server_url(self.stream_url.text(), st.service)
        st.stream_key = sanitize_stream_key(self.stream_key.text(), st.server_url)
        st.stream_profile = str(self.stream_profile_combo.currentData() or "custom")
        st.stream_width, st.stream_height = self._parse_stream_res_combo()
        st.stream_fps = int(self.stream_fps_combo.currentData() or 0)
        st.video_bitrate_kbps = self.stream_vbr.value()
        st.audio_bitrate_kbps = int(self.stream_abr.currentData())
        st.encoder = str(self.stream_encoder.currentData() or "auto")
        st.rate_control = str(self.stream_rate_control.currentData() or "cbr")
        st.preset = self.stream_preset.currentText()
        st.keyframe_interval_sec = self.stream_keyint.value()
        st.low_latency = self.stream_low_latency_cb.isChecked()
        st.auto_reconnect = self.stream_auto_reconnect_cb.isChecked()
        st.bandwidth_test_mode = self.stream_bw_test_cb.isChecked()
        st.auto_archive_stream = self.stream_archive_cb.isChecked()
        for i, d in enumerate(self._extra_dests):
            item = self.extra_list.item(i)
            if item is not None:
                d.enabled = item.checkState() == Qt.CheckState.Checked
        st.extra_destinations = self._extra_dests

        rec = self.project.recording
        rec.output_dir = self.rec_dir.text().strip()
        rec.container = str(self.rec_format.currentData())
        rec.video_codec = self.rec_codec.currentText()
        rec.use_hevc = ("265" in rec.video_codec.lower()) or ("hevc" in rec.video_codec.lower())
        rec.preset = self.rec_preset.currentText()
        rec.crf = self.rec_crf.value()
        rec.video_bitrate_kbps = self.rec_vbr.value()
        rec.audio_bitrate_kbps = int(self.rec_abr.currentData())
        rec.replay_buffer_seconds = self.rec_replay.value()
        rec.prompt_compress_on_finish = self.rec_prompt_compress.isChecked()
        rec.filename_pattern = self.rec_pattern.text().strip() or "recording_%Y-%m-%d_%H-%M-%S"

        v = self.project.video
        v.quality_mode = str(self.quality_combo.currentData())
        cw_s, ch_s = str(self.canvas_res.currentData()).split("x", 1)
        v.canvas_width, v.canvas_height = int(cw_s), int(ch_s)
        ow_s, oh_s = str(self.output_res.currentData()).split("x", 1)
        v.output_width, v.output_height = int(ow_s), int(oh_s)
        v.fps = int(self.fps_combo.currentData())

        a = self.project.audio
        a.sample_rate = int(self.sr_combo.currentData())
        a.channels = int(self.ch_combo.currentData())
        self.project.remote_port = self.remote_port_spin.value()

        hk = self.project.hotkeys
        hk.toggle_recording = self.hk_rec.keySequence().toString()
        hk.toggle_streaming = self.hk_stream.keySequence().toString()
        hk.toggle_studio_mode = self.hk_studio.keySequence().toString()
        hk.trigger_transition = self.hk_trans.keySequence().toString()
        hk.mute_all = self.hk_mute.keySequence().toString()
        hk.save_replay = self.hk_replay.keySequence().toString()
        hk.copy_for_discord = self.hk_discord.keySequence().toString()
        hk.take_snapshot = self.hk_snap.keySequence().toString()
        hk.toggle_voice_changer = self.hk_voice.keySequence().toString()

        self.accept()


# ---------------------------------------------------------------------------
# In-App GitHub Release Auto-Updater Dialog
# ---------------------------------------------------------------------------
class UpdateDialog(QDialog):
    """Download, verify (SHA-256), and install the latest Studio One release from inside the app."""

    def __init__(self, release, current_version: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.release = release
        self.current_version = current_version
        self.should_exit_app: bool = False
        self._cancel_event = None
        self._dl_worker = None

        self.setWindowTitle(f"Update Studio One — {release.title}")
        self.setMinimumSize(500, 360)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 18, 18, 16)
        lay.setSpacing(10)

        hdr = QLabel(f"🚀  {release.title} is ready!")
        hdr.setStyleSheet("font-size: 17px; font-weight: 800; color: #f8fafc;")
        lay.addWidget(hdr)

        size_mb = (release.asset_size / (1024.0 * 1024.0)) if release.asset_size else 0.0
        size_txt = f"  •  {release.asset_name} ({size_mb:.1f} MB)" if release.asset_name else ""
        sub = QLabel(f"Installed: v{current_version}   →   Latest: v{release.version}{size_txt}")
        sub.setStyleSheet("color: #fb923c; font-weight: 600; font-size: 12px;")
        lay.addWidget(sub)

        notes = QPlainTextEdit()
        notes.setReadOnly(True)
        notes.setPlainText(release.notes or "Bug fixes, speed upgrades, and new features.")
        notes.setMinimumHeight(140)
        lay.addWidget(notes, 1)

        from PyQt6.QtWidgets import QProgressBar

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setVisible(False)
        lay.addWidget(self.progress)

        self.status_lbl = QLabel("Click 'Download & Install Update' to upgrade automatically from GitHub.")
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setStyleSheet("color: #94a3b8; font-size: 12px;")
        lay.addWidget(self.status_lbl)

        btn_row = QHBoxLayout()
        self.btn_web = QPushButton("🌐  View on GitHub")
        self.btn_web.clicked.connect(self._open_release_page)
        self.btn_later = QPushButton("Later")
        self.btn_later.clicked.connect(self._on_cancel_or_close)
        self.btn_install = QPushButton("⬇  Download & Install Update")
        self.btn_install.setObjectName("accentActionBtn")
        self.btn_install.setEnabled(bool(release.download_url))
        self.btn_install.clicked.connect(self._start_download)

        btn_row.addWidget(self.btn_web)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_later)
        btn_row.addWidget(self.btn_install)
        lay.addLayout(btn_row)

    def _open_release_page(self) -> None:
        import webbrowser

        webbrowser.open(self.release.html_url)

    def _on_cancel_or_close(self) -> None:
        if self._cancel_event is not None:
            self._cancel_event.set()
        self.reject()

    def _start_download(self) -> None:
        import threading
        from PyQt6.QtCore import QThread, pyqtSignal
        from pyobs.core.updater import download_update, launch_downloaded_update

        self._cancel_event = threading.Event()
        self.btn_install.setEnabled(False)
        self.btn_later.setText("Cancel")
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.status_lbl.setText(f"Downloading {self.release.asset_name}...")

        release = self.release
        cancel_ev = self._cancel_event

        class _DLWorker(QThread):
            prog = pyqtSignal(int, int, int)  # pct, got_bytes, total_bytes
            finished_ok = pyqtSignal(str)
            failed = pyqtSignal(str)

            def run(self_inner) -> None:
                try:
                    def _cb(got: int, total: int) -> None:
                        pct = int(round((got / float(total)) * 100.0)) if total > 0 else 0
                        self_inner.prog.emit(max(0, min(100, pct)), got, total)

                    path = download_update(release, progress_cb=_cb, cancel_event=cancel_ev)
                    self_inner.finished_ok.emit(str(path))
                except Exception as exc:
                    self_inner.failed.emit(str(exc))

        worker = _DLWorker(self)
        self._dl_worker = worker

        def _on_prog(pct: int, got: int, total: int) -> None:
            self.progress.setValue(pct)
            got_mb = got / (1024.0 * 1024.0)
            if total > 0:
                tot_mb = total / (1024.0 * 1024.0)
                self.status_lbl.setText(f"Downloading {self.release.asset_name}... {got_mb:.1f} / {tot_mb:.1f} MB ({pct}%)")
            else:
                self.status_lbl.setText(f"Downloading {self.release.asset_name}... {got_mb:.1f} MB")

        def _on_ok(path_str: str) -> None:
            from pathlib import Path

            self.progress.setValue(100)
            self.status_lbl.setText("Download verified (SHA-256). Launching installer...")
            ok, msg, should_exit = launch_downloaded_update(Path(path_str))
            self.status_lbl.setText(msg)
            self.should_exit_app = should_exit
            if ok:
                self.accept()
            else:
                self.btn_install.setEnabled(True)
                self.btn_later.setText("Close")

        def _on_fail(err: str) -> None:
            self.status_lbl.setText(f"Update failed: {err}")
            self.btn_install.setEnabled(True)
            self.btn_later.setText("Close")

        worker.prog.connect(_on_prog)
        worker.finished_ok.connect(_on_ok)
        worker.failed.connect(_on_fail)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def closeEvent(self, event) -> None:
        if self._cancel_event is not None:
            self._cancel_event.set()
        if self._dl_worker is not None:
            try:
                if self._dl_worker.isRunning():
                    self._dl_worker.wait(1500)
            except RuntimeError:
                pass
        super().closeEvent(event)

