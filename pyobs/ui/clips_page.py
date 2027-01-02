"""Crust-inspired Clips Gallery, Inline Lossless Video Trimmer, and Screenshots Gallery."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import cv2
import numpy as np
from PyQt6.QtCore import QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QImage, QImageReader, QKeyEvent, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from pyobs.core.clips import (
    MediaItem,
    copy_file_to_clipboard,
    ensure_video_thumbnail,
    get_cached_thumbnail,
    prepare_discord_copy,
    scan_clips,
    scan_screenshots,
    trim_video_lossless,
)
from pyobs.core.compressor import probe_video_info
from pyobs.ui.widgets import DualRangeSlider


def _fmt_time(sec: float) -> str:
    sec = max(0.0, float(sec))
    m = int(sec // 60)
    r = sec - m * 60
    return f"{m}:{r:04.1f}"


def _open_folder(folder: str) -> None:
    os.makedirs(folder, exist_ok=True)
    try:
        if sys.platform.startswith("linux"):
            subprocess.Popen(["xdg-open", folder])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", folder])
        elif os.name == "nt":
            os.startfile(folder)  # type: ignore[attr-defined]
    except Exception:
        pass


def _open_file(file_path: str) -> None:
    if not file_path or not os.path.isfile(file_path):
        return
    try:
        if sys.platform.startswith("linux"):
            subprocess.Popen(["xdg-open", file_path])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", file_path])
        elif os.name == "nt":
            os.startfile(file_path)  # type: ignore[attr-defined]
    except Exception:
        pass


def _reveal_in_folder(file_path: str) -> None:
    if not file_path:
        return
    folder = os.path.dirname(os.path.abspath(file_path))
    try:
        if os.name == "nt" and os.path.isfile(file_path):
            subprocess.Popen(["explorer", "/select,", os.path.abspath(file_path)])
            return
        if sys.platform == "darwin" and os.path.isfile(file_path):
            subprocess.Popen(["open", "-R", os.path.abspath(file_path)])
            return
    except Exception:
        pass
    _open_folder(folder)


def _load_scaled_pixmap(path: str, w: int = 340, h: int = 175) -> Optional[QPixmap]:
    """Fast scaled image load using QImageReader (avoids decoding full 4K PNG into RAM)."""
    if not path or not os.path.isfile(path):
        return None
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    orig = reader.size()
    if orig.isValid() and orig.width() > 0 and orig.height() > 0:
        scaled = orig.scaled(QSize(w, h), Qt.AspectRatioMode.KeepAspectRatioByExpanding)
        reader.setScaledSize(scaled)
    img = reader.read()
    if img.isNull():
        return None
    pix = QPixmap.fromImage(img)
    if pix.isNull():
        return None
    if pix.width() > w or pix.height() > h:
        x = max(0, (pix.width() - w) // 2)
        y = max(0, (pix.height() - h) // 2)
        pix = pix.copy(x, y, min(w, pix.width()), min(h, pix.height()))
    return pix


def _clear_grid(grid: QGridLayout) -> None:
    for r in range(grid.rowCount()):
        grid.setRowStretch(r, 0)
    while grid.count() > 0:
        it = grid.takeAt(0)
        w = it.widget()
        if w is not None:
            w.deleteLater()


class _DiscordCopyWorker(QThread):
    done = pyqtSignal(str, bool)
    failed = pyqtSignal(str)

    def __init__(self, path: str, max_mb: float):
        super().__init__()
        self.path = path
        self.max_mb = max_mb
        self.cancel_event = threading.Event()

    def run(self) -> None:
        try:
            ready, compressed = prepare_discord_copy(
                self.path, max_mb=self.max_mb, cancel_event=self.cancel_event
            )
            if not self.cancel_event.is_set():
                self.done.emit(ready, compressed)
        except Exception as exc:
            if not self.cancel_event.is_set():
                self.failed.emit(str(exc))


class _TrimWorker(QThread):
    done = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, path: str, start_sec: float, end_sec: float):
        super().__init__()
        self.path = path
        self.start_sec = start_sec
        self.end_sec = end_sec

    def run(self) -> None:
        try:
            out = trim_video_lossless(self.path, self.start_sec, self.end_sec)
            self.done.emit(out)
        except Exception as exc:
            self.failed.emit(str(exc))


class _ThumbWorker(QThread):
    """Generates missing video thumbnails on a background thread so the Clips gallery opens in <5 ms."""

    thumb_ready = pyqtSignal(str, str)  # (video_path, thumb_path)

    def __init__(self, tasks: List[Tuple[str, str]]):
        super().__init__()
        self._tasks = tasks
        self.cancel_event = threading.Event()

    def run(self) -> None:
        for video_path, base_dir in self._tasks:
            if self.cancel_event.is_set():
                return
            try:
                tp = ensure_video_thumbnail(video_path, base_dir)
                if tp and not self.cancel_event.is_set():
                    self.thumb_ready.emit(video_path, tp)
            except Exception:
                pass


class ClipTrimmerWidget(QWidget):
    """Crust-style inline video player + dual-handle lossless FFmpeg trimmer."""

    back_requested = pyqtSignal()
    clip_saved = pyqtSignal(str)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._path = ""
        self._cap: Optional[cv2.VideoCapture] = None
        self._fps = 30.0
        self._duration = 10.0
        self._orig_size_mb = 1.0
        self._cur_sec = 0.0
        self._playing = False
        self._pending_seek: Optional[float] = None
        self._trim_worker: Optional[_TrimWorker] = None
        self._spike_worker = None
        self._shorts_worker = None
        self._spikes: List[float] = []
        self._spike_idx: int = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 20)
        root.setSpacing(14)

        hdr = QHBoxLayout()
        title = QLabel("Trim clip")
        title.setObjectName("pageTitle")
        self.file_lbl = QLabel("")
        self.file_lbl.setStyleSheet("color: #8e99b3;")
        hdr.addWidget(title)
        hdr.addWidget(self.file_lbl, 1)
        root.addLayout(hdr)

        # Video viewport (left-click plays/pauses, right-click opens trim actions)
        self.video_lbl = QLabel("Loading video...")
        self.video_lbl.setMinimumHeight(340)
        self.video_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.video_lbl.setStyleSheet("background-color: #080b12; border-radius: 12px; border: 1px solid #262f45;")
        self.video_lbl.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.video_lbl.customContextMenuRequested.connect(self._show_video_menu)
        self.video_lbl.mousePressEvent = self._on_video_mouse_press
        root.addWidget(self.video_lbl, 1)

        # Time & size estimation readout
        info_row = QHBoxLayout()
        self.lbl_start = QLabel("0:00.0")
        self.lbl_mid = QLabel("0:10.0 long, about 0 MB")
        self.lbl_mid.setStyleSheet("color: #8e99b3; font-weight: 600;")
        self.lbl_mid.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_end = QLabel("0:10.0")
        self.lbl_end.setAlignment(Qt.AlignmentFlag.AlignRight)
        info_row.addWidget(self.lbl_start)
        info_row.addWidget(self.lbl_mid, 1)
        info_row.addWidget(self.lbl_end)
        root.addLayout(info_row)

        self.scrubber = DualRangeSlider(duration_sec=10.0)
        self.scrubber.range_changed.connect(self._on_range_changed)
        self.scrubber.seek_requested.connect(self._schedule_seek)
        root.addWidget(self.scrubber)

        # Bottom controls
        foot = QHBoxLayout()
        self.play_btn = QPushButton("▶  Play")
        self.play_btn.clicked.connect(self.toggle_play)

        self.btn_hype = QPushButton("⚡  Jump to Hype")
        self.btn_hype.setToolTip("Jump straight to auto-detected loud clutch/laugh moments on the timeline")
        self.btn_hype.setEnabled(False)
        self.btn_hype.clicked.connect(self._jump_next_hype)

        tip = QLabel("Gold ticks = hype spikes • Drag handles to trim • Space plays/pauses")
        tip.setStyleSheet("color: #8e99b3; font-size: 12px;")

        self.btn_back = QPushButton("Back")
        self.btn_back.clicked.connect(self._go_back)

        self.btn_shorts = QPushButton("📱  9:16 Shorts")
        self.btn_shorts.setToolTip("Export trimmed clip as 1080x1920 vertical TikTok / YouTube Shorts MP4")
        self.btn_shorts.clicked.connect(self._export_shorts)

        self.btn_caption = QPushButton("💬  Caption")
        self.btn_caption.setToolTip("Burn a bold TikTok / Shorts caption banner onto this clip")
        self.btn_caption.clicked.connect(self._burn_caption)

        self.btn_thumb = QPushButton("🖼️  Thumb")
        self.btn_thumb.setToolTip("Export current frame as a crisp YouTube / Kick PNG thumbnail")
        self.btn_thumb.clicked.connect(self._export_thumb)

        self.btn_save = QPushButton("Save clip")
        self.btn_save.setObjectName("accentActionBtn")
        self.btn_save.clicked.connect(self._save_trimmed)

        foot.addWidget(self.play_btn)
        foot.addWidget(self.btn_hype)
        foot.addWidget(tip, 1)
        foot.addWidget(self.btn_back)
        foot.addWidget(self.btn_thumb)
        foot.addWidget(self.btn_caption)
        foot.addWidget(self.btn_shorts)
        foot.addWidget(self.btn_save)
        root.addLayout(foot)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._on_play_tick)

        # Debounce heavy video keyframe seeks during fast handle dragging (~28 Hz max)
        self._seek_timer = QTimer(self)
        self._seek_timer.setSingleShot(True)
        self._seek_timer.timeout.connect(self._flush_pending_seek)

        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def _on_video_mouse_press(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle_play()

    def _show_video_menu(self, pos) -> None:
        menu = QMenu(self)
        act_play = menu.addAction("⏸ Pause" if self._playing else "▶ Play")
        menu.addSeparator()
        act_set_s = menu.addAction(f"⟦ Set Trim Start Here ({_fmt_time(self._cur_sec)})")
        act_set_e = menu.addAction(f"⟧ Set Trim End Here ({_fmt_time(self._cur_sec)})")
        act_jmp_s = menu.addAction("⏮ Jump to Trim Start")
        act_jmp_e = menu.addAction("⏭ Jump to Trim End")
        act_reset = menu.addAction("↺ Reset Full Range")
        menu.addSeparator()
        act_save = menu.addAction("✂ Save Trimmed Clip")
        act_open = menu.addAction("📂 Show Original in Folder")

        chosen = menu.exec(self.video_lbl.mapToGlobal(pos))
        s, e = self.scrubber.values()
        if chosen == act_play:
            self.toggle_play()
        elif chosen == act_set_s:
            self.scrubber.set_range(self._cur_sec, max(self._cur_sec + 0.5, e))
        elif chosen == act_set_e:
            self.scrubber.set_range(min(s, max(0.0, self._cur_sec - 0.5)), self._cur_sec)
        elif chosen == act_jmp_s:
            self._seek_to(s)
        elif chosen == act_jmp_e:
            self._seek_to(e)
        elif chosen == act_reset:
            self.scrubber.set_range(0.0, self._duration)
        elif chosen == act_save:
            self._save_trimmed()
        elif chosen == act_open:
            _reveal_in_folder(self._path)

    def load_video(self, path: str) -> None:
        self._stop_playback()
        self._seek_timer.stop()
        self._pending_seek = None
        if self._cap is not None:
            self._cap.release()
            self._cap = None

        self._path = path
        self.file_lbl.setText(os.path.basename(path))
        self.btn_save.setEnabled(True)
        self.btn_save.setText("Save clip")
        info = probe_video_info(path)
        self._duration = max(0.5, info.duration_sec)
        self._orig_size_mb = max(0.1, info.size_mb)

        cap = cv2.VideoCapture(path)
        if cap.isOpened():
            fps = cap.get(cv2.CAP_PROP_FPS)
            self._fps = fps if fps and 5.0 <= fps <= 240.0 else 30.0
            self._cap = cap
        else:
            cap.release()
        self.scrubber.set_duration(self._duration)
        self._on_range_changed(0.0, self._duration)
        self._seek_to(0.0)
        self._spikes = []
        self._spike_idx = 0
        self.btn_hype.setEnabled(False)
        self.btn_hype.setText("⚡  Scanning...")
        self.btn_shorts.setEnabled(True)
        self.btn_shorts.setText("📱  9:16 Shorts")
        self._start_spike_scan(path)
        self.setFocus()

    def _start_spike_scan(self, path: str) -> None:
        from pyobs.core.clips import detect_audio_spikes

        class _SpikeWorker(QThread):
            done = pyqtSignal(str, list)

            def run(self_inner) -> None:
                self_inner.done.emit(path, detect_audio_spikes(path))

        w = _SpikeWorker(self)
        self._spike_worker = w

        def _on_done(p: str, spikes: list) -> None:
            if p != self._path:
                return
            self._spikes = list(spikes)
            self._spike_idx = 0
            self.scrubber.set_markers(self._spikes)
            if self._spikes:
                self.btn_hype.setEnabled(True)
                self.btn_hype.setText(f"⚡  Hype ({len(self._spikes)})")
            else:
                self.btn_hype.setEnabled(False)
                self.btn_hype.setText("⚡  No Spikes")

        w.done.connect(_on_done)
        w.finished.connect(w.deleteLater)
        w.start()

    def _jump_next_hype(self) -> None:
        if not self._spikes:
            return
        ts = self._spikes[self._spike_idx % len(self._spikes)]
        self._spike_idx = (self._spike_idx + 1) % len(self._spikes)
        # Auto-frame a punchy 15-second clip window around the hype spike
        s = max(0.0, ts - 8.0)
        e = min(self._duration, ts + 7.0)
        if e - s < 2.0:
            s, e = 0.0, self._duration
        self.scrubber.set_range(s, e)
        self._seek_to(ts)

    def _export_shorts(self) -> None:
        if not self._path:
            return
        from pyobs.core.clips import export_vertical_clip

        self._stop_playback()
        s, e = self.scrubber.values()
        self.btn_shorts.setEnabled(False)
        self.btn_shorts.setText("📱  Exporting...")
        path = self._path

        class _ShortsWorker(QThread):
            done = pyqtSignal(str)
            failed = pyqtSignal(str)

            def run(self_inner) -> None:
                try:
                    out = export_vertical_clip(path, s, e, style="blur_fill")
                    self_inner.done.emit(out)
                except Exception as exc:
                    self_inner.failed.emit(str(exc))

        w = _ShortsWorker(self)
        self._shorts_worker = w

        def _ok(out_path: str) -> None:
            self.btn_shorts.setEnabled(True)
            self.btn_shorts.setText("📱  9:16 Shorts")
            self.clip_saved.emit(out_path)
            QMessageBox.information(
                self,
                "9:16 Shorts Exported",
                f"Saved TikTok / YouTube Shorts vertical clip:\n{out_path}",
            )

        def _err(err: str) -> None:
            self.btn_shorts.setEnabled(True)
            self.btn_shorts.setText("📱  9:16 Shorts")
            QMessageBox.warning(self, "9:16 Export Failed", err)

        w.done.connect(_ok)
        w.failed.connect(_err)
        w.finished.connect(w.deleteLater)
        w.start()

    def _render_frame(self, bgr) -> None:
        if bgr is None or bgr.size == 0:
            return
        h, w = bgr.shape[:2]
        tw = max(320, self.video_lbl.width() - 8)
        th = max(180, self.video_lbl.height() - 8)
        scale = min(tw / w, th / h)
        if abs(scale - 1.0) > 0.01:
            bgr = cv2.resize(
                bgr,
                (max(1, int(w * scale)), max(1, int(h * scale))),
                interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR,
            )
        bgr = np.ascontiguousarray(bgr[:, :, :3])
        h, w = bgr.shape[:2]
        qimg = QImage(bgr.data, w, h, w * 3, QImage.Format.Format_BGR888)
        self.video_lbl.setPixmap(QPixmap.fromImage(qimg))

    def cleanup(self) -> None:
        self._stop_playback()
        self._seek_timer.stop()
        self._pending_seek = None
        if self._cap is not None:
            self._cap.release()
            self._cap = None
        for attr in ("_trim_worker", "_spike_worker", "_shorts_worker"):
            w = getattr(self, attr, None)
            if w is not None:
                try:
                    if w.isRunning():
                        w.wait(5000)
                except RuntimeError:
                    pass
                setattr(self, attr, None)

    def hideEvent(self, event) -> None:
        self._stop_playback()
        super().hideEvent(event)

    def closeEvent(self, event) -> None:
        self.cleanup()
        super().closeEvent(event)

    def _schedule_seek(self, sec: float) -> None:
        self._cur_sec = max(0.0, min(self._duration, sec))
        self.scrubber.set_playhead(self._cur_sec)
        self._pending_seek = self._cur_sec
        if not self._seek_timer.isActive():
            self._seek_timer.start(35)

    def _flush_pending_seek(self) -> None:
        if self._pending_seek is None:
            return
        sec = self._pending_seek
        self._pending_seek = None
        self._seek_to(sec)

    def _seek_to(self, sec: float) -> None:
        self._cur_sec = max(0.0, min(self._duration, sec))
        if self._cap is not None and self._cap.isOpened():
            self._cap.set(cv2.CAP_PROP_POS_MSEC, self._cur_sec * 1000.0)
            ok, frame = self._cap.read()
            if ok:
                self._render_frame(frame)
        self.scrubber.set_playhead(self._cur_sec)

    def _on_range_changed(self, s: float, e: float) -> None:
        self.lbl_start.setText(_fmt_time(s))
        self.lbl_end.setText(_fmt_time(e))
        span = max(0.1, e - s)
        est_mb = self._orig_size_mb * (span / max(0.1, self._duration))
        self.lbl_mid.setText(f"{_fmt_time(span)} long, about {est_mb:.1f} MB")

    def toggle_play(self) -> None:
        if self._playing:
            self._stop_playback()
        else:
            s, e = self.scrubber.values()
            if self._cur_sec < s or self._cur_sec >= e - 0.08:
                self._seek_to(s)
            self._playing = True
            self.play_btn.setText("⏸  Pause")
            self._timer.start(max(16, int(1000.0 / min(60.0, self._fps))))

    def _stop_playback(self) -> None:
        self._playing = False
        self._timer.stop()
        self.play_btn.setText("▶  Play")

    def _on_play_tick(self) -> None:
        if not self._playing or self._cap is None:
            return
        s, e = self.scrubber.values()
        ok, frame = self._cap.read()
        pos_sec = (self._cap.get(cv2.CAP_PROP_POS_MSEC) or 0.0) / 1000.0
        if not ok or pos_sec >= e:
            self._seek_to(s)
            self._stop_playback()
            return
        self._cur_sec = pos_sec
        self.scrubber.set_playhead(pos_sec)
        self._render_frame(frame)

    def _save_trimmed(self) -> None:
        if self._trim_worker is not None and self._trim_worker.isRunning():
            return
        self._stop_playback()
        s, e = self.scrubber.values()
        self.btn_save.setEnabled(False)
        self.btn_save.setText("⏳ Trimming...")
        self.btn_back.setEnabled(False)

        worker = _TrimWorker(self._path, s, e)
        self._trim_worker = worker

        def _on_ok(out: str) -> None:
            self.btn_save.setEnabled(True)
            self.btn_save.setText("Save clip")
            self.btn_back.setEnabled(True)
            self.clip_saved.emit(out)
            self._go_back()

        def _on_err(err: str) -> None:
            self.btn_save.setEnabled(True)
            self.btn_save.setText("Save clip")
            self.btn_back.setEnabled(True)
            QMessageBox.critical(self, "Trim Error", err)

        def _on_done() -> None:
            if self._trim_worker is worker:
                self._trim_worker = None
            worker.deleteLater()

        worker.done.connect(_on_ok)
        worker.failed.connect(_on_err)
        worker.finished.connect(_on_done)
        worker.start()

    def _burn_caption(self) -> None:
        if not self._path:
            return
        from PyQt6.QtWidgets import QInputDialog
        from pyobs.core.clips import burn_clip_caption

        txt, ok = QInputDialog.getText(
            self,
            "Burn TikTok / Shorts Caption",
            "Bold headline banner to burn onto this clip:",
            text="INSANE CLUTCH!",
        )
        if not ok or not txt.strip():
            return
        self.btn_caption.setEnabled(False)
        self.btn_caption.setText("⏳ Captioning...")
        src_path = self._path

        class _CapWorker(QThread):
            done = pyqtSignal(str)
            failed = pyqtSignal(str)

            def run(self_inner) -> None:
                try:
                    self_inner.done.emit(burn_clip_caption(src_path, txt.strip()))
                except Exception as exc:
                    self_inner.failed.emit(str(exc))

        w = _CapWorker(self)
        self._cap_worker = w

        def _ok(out: str) -> None:
            self.btn_caption.setEnabled(True)
            self.btn_caption.setText("💬  Caption")
            self.clip_saved.emit(out)

        def _err(e: str) -> None:
            self.btn_caption.setEnabled(True)
            self.btn_caption.setText("💬  Caption")
            QMessageBox.critical(self, "Caption Error", e)

        w.done.connect(_ok)
        w.failed.connect(_err)
        w.finished.connect(w.deleteLater)
        w.start()

    def _export_thumb(self) -> None:
        if not self._path:
            return
        from PyQt6.QtWidgets import QInputDialog
        from pyobs.core.clips import export_thumbnail_with_title

        title, ok = QInputDialog.getText(
            self,
            "Export YouTube / Kick Thumbnail",
            "Optional headline title (leave blank for clean frame):",
            text="",
        )
        if not ok:
            return
        try:
            out = export_thumbnail_with_title(self._path, timestamp_sec=self._cur_sec, title=title.strip())
            self.clip_saved.emit(out)
            QMessageBox.information(self, "Thumbnail Exported", f"Saved crisp PNG thumbnail:\n{out}")
        except Exception as exc:
            QMessageBox.critical(self, "Thumbnail Error", str(exc))

    def _go_back(self) -> None:
        self._stop_playback()
        self._seek_timer.stop()
        if self._cap is not None:
            self._cap.release()
            self._cap = None
        self.back_requested.emit()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Space:
            self.toggle_play()
            return
        if event.key() == Qt.Key.Key_Escape:
            self._go_back()
            return
        super().keyPressEvent(event)


class ClipsGalleryPage(QWidget):
    """Crust-style visual Clips gallery with inline lossless Trimmer, Auto-Montage, right-click menu & 1-click Copy for Discord."""

    status_message = pyqtSignal(str)
    compress_requested = pyqtSignal(str)

    def __init__(self, get_dir_fn, get_discord_mb_fn, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._get_dir = get_dir_fn
        self._get_discord_mb = get_discord_mb_fn
        self._select_mode = False
        self._selected_paths: Set[str] = set()
        self._workers: List[_DiscordCopyWorker] = []
        self._thumb_worker: Optional[_ThumbWorker] = None
        self._thumb_labels: Dict[str, QLabel] = {}

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack)

        # Page 0: Gallery grid
        gal = QWidget()
        g_lay = QVBoxLayout(gal)
        g_lay.setContentsMargins(24, 18, 24, 18)
        g_lay.setSpacing(14)

        top = QHBoxLayout()
        title = QLabel("Clips")
        title.setObjectName("pageTitle")
        self.cat_combo = QComboBox()
        self.cat_combo.setMinimumWidth(140)
        self.cat_combo.currentTextChanged.connect(self.refresh)

        open_btn = QPushButton("Open folder")
        open_btn.setObjectName("linkBtn")
        open_btn.clicked.connect(lambda: _open_folder(self._get_dir()))

        refresh_btn = QPushButton("↻ Refresh")
        refresh_btn.setObjectName("toolBtn")
        refresh_btn.clicked.connect(self.refresh)

        top.addWidget(title)
        top.addSpacing(12)
        top.addWidget(self.cat_combo)
        top.addStretch(1)
        top.addWidget(open_btn)
        top.addWidget(refresh_btn)
        g_lay.addLayout(top)

        sub = QHBoxLayout()
        self.count_lbl = QLabel("0 clips  •  Right-click any clip for quick actions")
        self.count_lbl.setStyleSheet("color: #8e99b3;")
        self.btn_montage = QPushButton("🎞️ Make Auto-Montage")
        self.btn_montage.setObjectName("accentActionBtn")
        self.btn_montage.setVisible(False)
        self.btn_montage.clicked.connect(self._make_montage_selected)
        self.btn_batch_del = QPushButton("🗑 Delete selected")
        self.btn_batch_del.setVisible(False)
        self.btn_batch_del.clicked.connect(self._delete_selected)
        self.btn_select = QPushButton("Select")
        self.btn_select.setObjectName("linkBtn")
        self.btn_select.clicked.connect(self._toggle_select_mode)
        sub.addWidget(self.count_lbl)
        sub.addStretch(1)
        sub.addWidget(self.btn_montage)
        sub.addWidget(self.btn_batch_del)
        sub.addWidget(self.btn_select)
        g_lay.addLayout(sub)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._grid_host = QWidget()
        self._grid = QGridLayout(self._grid_host)
        self._grid.setContentsMargins(0, 0, 4, 0)
        self._grid.setSpacing(14)
        self._scroll.setWidget(self._grid_host)
        g_lay.addWidget(self._scroll, 1)

        # Page 1: Inline Trimmer
        self.trimmer = ClipTrimmerWidget()
        self.trimmer.back_requested.connect(lambda: (self.stack.setCurrentIndex(0), self.refresh()))
        self.trimmer.clip_saved.connect(
            lambda out: self.status_message.emit(f"✂ Trimmed clip saved: {os.path.basename(out)}")
        )

        self.stack.addWidget(gal)
        self.stack.addWidget(self.trimmer)

    def _stop_thumb_worker(self) -> None:
        tw = self._thumb_worker
        if tw is not None:
            tw.cancel_event.set()
            try:
                if tw.isRunning():
                    tw.wait(1500)
            except RuntimeError:
                pass
            self._thumb_worker = None

    def refresh(self) -> None:
        self._stop_thumb_worker()
        self._thumb_labels.clear()

        base_dir = self._get_dir()
        # Single fast filesystem walk (no synchronous OpenCV video decoding!)
        all_items = scan_clips(base_dir, category_filter="All", generate_thumbs=False)
        cats = ["All"] + sorted({it.category for it in all_items})

        cur_cat = str(self.cat_combo.currentData() or "All")
        self.cat_combo.blockSignals(True)
        self.cat_combo.clear()
        for c in cats:
            self.cat_combo.addItem("All games" if c == "All" else c, c)
        idx = self.cat_combo.findData(cur_cat)
        self.cat_combo.setCurrentIndex(max(0, idx))
        self.cat_combo.blockSignals(False)

        filter_cat = str(self.cat_combo.currentData() or "All")
        items = all_items if filter_cat in ("All", "All games") else [it for it in all_items if it.category == filter_cat]
        self.count_lbl.setText(f"{len(items)} clip{'s' if len(items) != 1 else ''}  •  Right-click any clip for options")

        _clear_grid(self._grid)

        if not items:
            empty = QLabel(
                "No clips yet.\nHit Record or Save Replay (Ctrl+F10) — your clips will appear here ready to watch, trim, or paste straight into Discord!"
            )
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setWordWrap(True)
            empty.setStyleSheet("color: #7c87a3; font-size: 14px; padding: 60px 24px;")
            self._grid.addWidget(empty, 0, 0, 1, 2)
            return

        missing_thumbs: List[Tuple[str, str]] = []
        cols = 2
        for i, item in enumerate(items):
            cached = get_cached_thumbnail(item.path, base_dir)
            item.thumb_path = cached
            if not cached:
                missing_thumbs.append((item.path, base_dir))
            self._grid.addWidget(self._build_clip_card(item), i // cols, i % cols)
        self._grid.setRowStretch((len(items) + cols - 1) // cols, 1)

        if missing_thumbs:
            tw = _ThumbWorker(missing_thumbs)
            self._thumb_worker = tw
            tw.thumb_ready.connect(self._apply_thumb)
            tw.finished.connect(tw.deleteLater)
            tw.start()

    def _apply_thumb(self, video_path: str, thumb_path: str) -> None:
        lbl = self._thumb_labels.get(video_path)
        if lbl is None:
            return
        try:
            pix = _load_scaled_pixmap(thumb_path, 340, 175)
            if pix is not None:
                lbl.setText("")
                lbl.setPixmap(pix)
        except RuntimeError:
            pass

    def _build_clip_card(self, item: MediaItem) -> QFrame:
        card = QFrame()
        card.setObjectName("mediaCard")
        card.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        card.customContextMenuRequested.connect(lambda pos, c=card, it=item: self._show_clip_menu(c, pos, it))
        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        # Thumbnail (left-click opens trimmer, right-click opens clip context menu)
        thumb_lbl = QLabel()
        thumb_lbl.setFixedHeight(175)
        thumb_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        thumb_lbl.setStyleSheet("background-color: #0b0e16; border-radius: 8px;")
        pix = _load_scaled_pixmap(item.thumb_path, 340, 175) if item.thumb_path else None
        if pix is not None:
            thumb_lbl.setPixmap(pix)
        else:
            thumb_lbl.setText("🎬 Video Clip")
        self._thumb_labels[item.path] = thumb_lbl

        def _on_thumb_press(e, p=item.path):
            if e.button() == Qt.MouseButton.LeftButton:
                self._open_trimmer(p)
            else:
                e.ignore()

        thumb_lbl.mousePressEvent = _on_thumb_press
        thumb_lbl.setCursor(Qt.CursorShape.PointingHandCursor)
        lay.addWidget(thumb_lbl)

        # Bottom metadata + action icons (Trim, Copy for Discord, Compress, Delete)
        foot = QHBoxLayout()
        foot.setSpacing(6)

        if self._select_mode:
            cb = QCheckBox()
            cb.setChecked(item.path in self._selected_paths)
            cb.toggled.connect(lambda c, p=item.path: self._toggle_select_item(p, c))
            foot.addWidget(cb)

        meta = QVBoxLayout()
        meta.setSpacing(1)
        title_lbl = QLabel(f"{item.category}  •  {item.size_mb:.1f} MB")
        title_lbl.setStyleSheet("font-weight: 700; font-size: 13px; background: transparent;")
        dt_str = datetime.fromtimestamp(item.mtime).strftime("%b %d, %Y  %H:%M")
        sub_lbl = QLabel(f"{dt_str}  •  {item.name[:24]}")
        sub_lbl.setStyleSheet("color: #8490ab; font-size: 11px; background: transparent;")
        meta.addWidget(title_lbl)
        meta.addWidget(sub_lbl)
        foot.addLayout(meta, 1)

        for icon, tip, cb in (
            ("✂", "Play & Trim clip losslessly", lambda _c=False, p=item.path: self._open_trimmer(p)),
            ("📋", "Copy for Discord (auto-fits under Discord limit -> Ctrl+V)", lambda _c=False, p=item.path: self.copy_for_discord(p)),
            ("🗜", "Open full Video Compressor", lambda _c=False, p=item.path: self.compress_requested.emit(p)),
            ("🗑", "Delete clip permanently", lambda _c=False, p=item.path: self._delete_clip(p)),
        ):
            b = QPushButton(icon)
            b.setObjectName("toolBtn")
            b.setFixedSize(32, 30)
            b.setToolTip(tip)
            b.clicked.connect(cb)
            foot.addWidget(b)

        lay.addLayout(foot)
        return card

    def _show_clip_menu(self, widget: QWidget, pos, item: MediaItem) -> None:
        menu = QMenu(self)
        act_trim = menu.addAction("✂  Play && Trim Clip")
        act_disc = menu.addAction("📋  Copy for Discord (Ctrl+V)")
        act_comp = menu.addAction("🗜  Compress Video...")
        menu.addSeparator()
        act_play = menu.addAction("▶  Open in Media Player")
        act_ren = menu.addAction("✎  Rename Clip...")
        act_fold = menu.addAction("📂  Show in Folder")
        act_path = menu.addAction("🔗  Copy File Path")
        menu.addSeparator()
        act_del = menu.addAction("🗑  Delete Clip")

        chosen = menu.exec(widget.mapToGlobal(pos))
        if chosen == act_trim:
            self._open_trimmer(item.path)
        elif chosen == act_disc:
            self.copy_for_discord(item.path)
        elif chosen == act_comp:
            self.compress_requested.emit(item.path)
        elif chosen == act_play:
            _open_file(item.path)
        elif chosen == act_ren:
            self._rename_clip(item.path)
        elif chosen == act_fold:
            _reveal_in_folder(item.path)
        elif chosen == act_path:
            QApplication.clipboard().setText(item.path)
            self.status_message.emit("Copied clip path to clipboard")
        elif chosen == act_del:
            self._delete_clip(item.path)

    def _rename_clip(self, path: str) -> None:
        p = Path(path)
        if not p.is_file():
            return
        new_stem, ok = QInputDialog.getText(self, "Rename Clip", "New name:", text=p.stem)
        if not ok or not new_stem.strip():
            return
        clean = "".join(c for c in new_stem.strip() if c not in '<>:"/\\|?*').strip()
        if not clean:
            return
        dst = p.with_name(f"{clean}{p.suffix}")
        if dst == p:
            return
        if dst.exists():
            QMessageBox.warning(self, "Name Exists", f"A file named {dst.name} already exists.")
            return
        try:
            p.rename(dst)
            self.refresh()
            self.status_message.emit(f"Renamed to {dst.name}")
        except Exception as exc:
            QMessageBox.warning(self, "Rename Failed", str(exc))

    def _open_trimmer(self, path: str) -> None:
        self.trimmer.load_video(path)
        self.stack.setCurrentIndex(1)

    def close_trimmer_if_open(self) -> None:
        if self.stack.currentIndex() != 0:
            self.trimmer.cleanup()
            self.stack.setCurrentIndex(0)

    def copy_for_discord(self, path: str) -> None:
        max_mb = float(self._get_discord_mb())
        self.status_message.emit(f"Preparing Discord copy (< {max_mb:.0f} MB)...")
        worker = _DiscordCopyWorker(path, max_mb)

        def _ok(ready_path: str, compressed: bool):
            copy_file_to_clipboard(ready_path)
            tag = "Compressed & copied" if compressed else "Copied"
            self.status_message.emit(f"📋 {tag} for Discord! Press Ctrl+V in Discord to paste.")

        worker.done.connect(_ok)
        worker.failed.connect(lambda err: self.status_message.emit(f"Copy for Discord failed: {err}"))
        self._workers.append(worker)

        def _cleanup() -> None:
            if worker in self._workers:
                self._workers.remove(worker)
            worker.deleteLater()

        worker.finished.connect(_cleanup)
        worker.start()

    def shutdown(self) -> None:
        self._stop_thumb_worker()
        try:
            self.trimmer.cleanup()
        except Exception:
            pass
        for w in list(self._workers):
            w.cancel_event.set()
            try:
                w.wait(3000)
            except RuntimeError:
                pass
        self._workers.clear()

    def _delete_clip(self, path: str) -> None:
        try:
            if os.path.isfile(path):
                os.remove(path)
            self.refresh()
            self.status_message.emit("Clip deleted")
        except Exception as exc:
            QMessageBox.warning(self, "Delete Failed", str(exc))

    def _toggle_select_mode(self) -> None:
        self._select_mode = not self._select_mode
        self._selected_paths.clear()
        self.btn_select.setText("Cancel" if self._select_mode else "Select")
        self.btn_batch_del.setVisible(self._select_mode)
        self.btn_montage.setVisible(self._select_mode)
        self.refresh()

    def _toggle_select_item(self, path: str, checked: bool) -> None:
        if checked:
            self._selected_paths.add(path)
        else:
            self._selected_paths.discard(path)

    def _make_montage_selected(self) -> None:
        clips = sorted(self._selected_paths)
        if len(clips) < 2:
            QMessageBox.information(self, "Auto-Montage", "Select at least 2 clips to stitch into a highlight montage.")
            return
        from pyobs.core.clips import create_montage

        self.btn_montage.setEnabled(False)
        self.btn_montage.setText("⏳ Stitching Montage...")
        self.status_message.emit(f"Stitching {len(clips)} clips into highlight montage...")

        class _MontageWorker(QThread):
            done = pyqtSignal(str)
            failed = pyqtSignal(str)

            def run(self_inner) -> None:
                try:
                    self_inner.done.emit(create_montage(clips))
                except Exception as exc:
                    self_inner.failed.emit(str(exc))

        w = _MontageWorker(self)
        self._montage_worker = w

        def _ok(out: str) -> None:
            self.btn_montage.setEnabled(True)
            self.btn_montage.setText("🎞️ Make Auto-Montage")
            self.status_message.emit(f"🎞️ Montage ready: {os.path.basename(out)}")
            self._toggle_select_mode()

        def _err(e: str) -> None:
            self.btn_montage.setEnabled(True)
            self.btn_montage.setText("🎞️ Make Auto-Montage")
            QMessageBox.critical(self, "Montage Error", e)

        w.done.connect(_ok)
        w.failed.connect(_err)
        w.finished.connect(w.deleteLater)
        w.start()

    def _delete_selected(self) -> None:
        for p in list(self._selected_paths):
            try:
                if os.path.isfile(p):
                    os.remove(p)
            except Exception:
                pass
        self._selected_paths.clear()
        self._select_mode = False
        self.btn_select.setText("Select")
        self.btn_batch_del.setVisible(False)
        self.refresh()
        self.status_message.emit("Selected clips deleted")


class ScreenshotsGalleryPage(QWidget):
    """Crust-style visual Screenshots gallery with fast scaled loading, right-click menu & 1-click Copy."""

    status_message = pyqtSignal(str)

    def __init__(self, get_dir_fn, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._get_dir = get_dir_fn
        self._pix_cache: Dict[Tuple[str, float], QPixmap] = {}

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 18, 24, 18)
        lay.setSpacing(14)

        top = QHBoxLayout()
        title = QLabel("Screenshots")
        title.setObjectName("pageTitle")
        open_btn = QPushButton("Open folder")
        open_btn.setObjectName("linkBtn")
        open_btn.clicked.connect(lambda: _open_folder(self._get_dir()))
        refresh_btn = QPushButton("↻ Refresh")
        refresh_btn.setObjectName("toolBtn")
        refresh_btn.clicked.connect(self.refresh)
        top.addWidget(title)
        top.addStretch(1)
        top.addWidget(open_btn)
        top.addWidget(refresh_btn)
        lay.addLayout(top)

        self.count_lbl = QLabel("0 screenshots  •  Right-click any screenshot for options")
        self.count_lbl.setStyleSheet("color: #8e99b3;")
        lay.addWidget(self.count_lbl)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._grid_host = QWidget()
        self._grid = QGridLayout(self._grid_host)
        self._grid.setContentsMargins(0, 0, 4, 0)
        self._grid.setSpacing(14)
        self._scroll.setWidget(self._grid_host)
        lay.addWidget(self._scroll, 1)

    def refresh(self) -> None:
        items = scan_screenshots(self._get_dir())
        self.count_lbl.setText(
            f"{len(items)} screenshot{'s' if len(items) != 1 else ''}  •  Right-click any screenshot for options"
        )

        _clear_grid(self._grid)

        if not items:
            empty = QLabel(
                "No screenshots yet.\nPress Ctrl+F11 or click Snap to capture a crisp PNG screenshot—it'll show up here with 1-click Copy for Discord!"
            )
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setWordWrap(True)
            empty.setStyleSheet("color: #7c87a3; font-size: 14px; padding: 60px 24px;")
            self._grid.addWidget(empty, 0, 0, 1, 2)
            return

        # Keep pixmap cache bounded
        if len(self._pix_cache) > 96:
            self._pix_cache.clear()

        cols = 2
        for i, item in enumerate(items):
            card = QFrame()
            card.setObjectName("mediaCard")
            card.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            card.customContextMenuRequested.connect(
                lambda pos, c=card, it=item: self._show_screenshot_menu(c, pos, it)
            )
            c_lay = QVBoxLayout(card)
            c_lay.setContentsMargins(10, 10, 10, 10)
            c_lay.setSpacing(8)

            img_lbl = QLabel()
            img_lbl.setFixedHeight(175)
            img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            img_lbl.setStyleSheet("background-color: #0b0e16; border-radius: 8px;")
            cache_key = (item.path, item.mtime)
            pix = self._pix_cache.get(cache_key)
            if pix is None:
                pix = _load_scaled_pixmap(item.path, 340, 175)
                if pix is not None:
                    self._pix_cache[cache_key] = pix
            if pix is not None:
                img_lbl.setPixmap(pix)
            else:
                img_lbl.setText("🖼 Screenshot")
            img_lbl.setCursor(Qt.CursorShape.PointingHandCursor)

            def _on_img_press(e, p=item.path):
                if e.button() == Qt.MouseButton.LeftButton:
                    self._copy_img(p)
                else:
                    e.ignore()

            img_lbl.mousePressEvent = _on_img_press
            c_lay.addWidget(img_lbl)

            foot = QHBoxLayout()
            meta = QVBoxLayout()
            meta.setSpacing(1)
            t_lbl = QLabel(f"{item.category}  •  {item.size_mb:.1f} MB")
            t_lbl.setStyleSheet("font-weight: 700; font-size: 13px; background: transparent;")
            dt_str = datetime.fromtimestamp(item.mtime).strftime("%b %d, %Y  %H:%M")
            s_lbl = QLabel(dt_str)
            s_lbl.setStyleSheet("color: #8490ab; font-size: 11px; background: transparent;")
            meta.addWidget(t_lbl)
            meta.addWidget(s_lbl)
            foot.addLayout(meta, 1)

            copy_b = QPushButton("📋")
            copy_b.setObjectName("toolBtn")
            copy_b.setFixedSize(32, 30)
            copy_b.setToolTip("Copy screenshot to clipboard (Ctrl+V into Discord)")
            copy_b.clicked.connect(lambda _c=False, p=item.path: self._copy_img(p))

            del_b = QPushButton("🗑")
            del_b.setObjectName("toolBtn")
            del_b.setFixedSize(32, 30)
            del_b.setToolTip("Delete screenshot")
            del_b.clicked.connect(lambda _c=False, p=item.path: self._delete_img(p))

            foot.addWidget(copy_b)
            foot.addWidget(del_b)
            c_lay.addLayout(foot)
            self._grid.addWidget(card, i // cols, i % cols)
        self._grid.setRowStretch((len(items) + cols - 1) // cols, 1)

    def _show_screenshot_menu(self, widget: QWidget, pos, item: MediaItem) -> None:
        menu = QMenu(self)
        act_copy = menu.addAction("📋  Copy Image to Clipboard")
        act_open = menu.addAction("🔍  Open Image")
        menu.addSeparator()
        act_ren = menu.addAction("✎  Rename Screenshot...")
        act_fold = menu.addAction("📂  Show in Folder")
        act_path = menu.addAction("🔗  Copy File Path")
        menu.addSeparator()
        act_del = menu.addAction("🗑  Delete Screenshot")

        chosen = menu.exec(widget.mapToGlobal(pos))
        if chosen == act_copy:
            self._copy_img(item.path)
        elif chosen == act_open:
            _open_file(item.path)
        elif chosen == act_ren:
            self._rename_img(item.path)
        elif chosen == act_fold:
            _reveal_in_folder(item.path)
        elif chosen == act_path:
            QApplication.clipboard().setText(item.path)
            self.status_message.emit("Copied screenshot path to clipboard")
        elif chosen == act_del:
            self._delete_img(item.path)

    def _rename_img(self, path: str) -> None:
        p = Path(path)
        if not p.is_file():
            return
        new_stem, ok = QInputDialog.getText(self, "Rename Screenshot", "New name:", text=p.stem)
        if not ok or not new_stem.strip():
            return
        clean = "".join(c for c in new_stem.strip() if c not in '<>:"/\\|?*').strip()
        if not clean:
            return
        dst = p.with_name(f"{clean}{p.suffix}")
        if dst == p:
            return
        if dst.exists():
            QMessageBox.warning(self, "Name Exists", f"A file named {dst.name} already exists.")
            return
        try:
            p.rename(dst)
            self.refresh()
            self.status_message.emit(f"Renamed to {dst.name}")
        except Exception as exc:
            QMessageBox.warning(self, "Rename Failed", str(exc))

    def _copy_img(self, path: str) -> None:
        if copy_file_to_clipboard(path):
            self.status_message.emit("📋 Screenshot copied! Press Ctrl+V in Discord to paste.")

    def _delete_img(self, path: str) -> None:
        try:
            if os.path.isfile(path):
                os.remove(path)
            self.refresh()
            self.status_message.emit("Screenshot deleted")
        except Exception as exc:
            QMessageBox.warning(self, "Delete Failed", str(exc))

    def shutdown(self) -> None:
        self._pix_cache.clear()
