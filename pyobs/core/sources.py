"""Live video source backends for Studio One (DXGI GPU screen capture + Chromium Browser Source + overlays)."""

from __future__ import annotations

import functools
import os
import threading
import time
from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from pyobs.core.filters import parse_hex_color_bgr
from pyobs.models import SourceConfig, SourceType

try:
    import mss
except ImportError:
    mss = None


def _parse_hex_rgba(hex_color: str, alpha: int = 255) -> Tuple[int, int, int, int]:
    b, g, r = parse_hex_color_bgr(hex_color)
    return (r, g, b, max(0, min(255, alpha)))


def _sharp_resize(frame: np.ndarray, target_w: int, target_h: int) -> np.ndarray:
    """Use INTER_AREA when downscaling (prevents blurry desktop text) and INTER_CUBIC when upscaling."""
    sh, sw = frame.shape[:2]
    if sw == target_w and sh == target_h:
        return frame
    interp = cv2.INTER_AREA if (target_w < sw or target_h < sh) else cv2.INTER_CUBIC
    return cv2.resize(frame, (target_w, target_h), interpolation=interp)


def _hex_to_bgr(hex_color: str, fallback: tuple[int, int, int] = (24, 252, 83)) -> tuple[int, int, int]:
    hx = (hex_color or "").strip().lstrip("#")
    if len(hx) == 6:
        try:
            return (int(hx[4:6], 16), int(hx[2:4], 16), int(hx[0:2], 16))
        except ValueError:
            pass
    return fallback


@functools.lru_cache(maxsize=64)
def _find_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
            "C:/Windows/Fonts/segoeuib.ttf",
            "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
            "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/arial.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        ]
    )
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, max(8, int(size)))
            except Exception:
                pass
    try:
        return ImageFont.load_default(size=max(8, int(size)))
    except TypeError:
        return ImageFont.load_default()


def _make_placeholder_card(
    width: int, height: int, title: str, subtitle: str, accent_bgr=(243, 140, 91)
) -> np.ndarray:
    w = max(64, int(width))
    h = max(48, int(height))
    canvas = np.zeros((h, w, 4), dtype=np.uint8)
    canvas[:, :, 0] = 32
    canvas[:, :, 1] = 24
    canvas[:, :, 2] = 20
    canvas[:, :, 3] = 255

    step = max(28, min(w, h) // 10)
    canvas[::step, :, :3] = 42
    canvas[:, ::step, :3] = 42
    cv2.rectangle(canvas, (2, 2), (w - 3, h - 3), (*accent_bgr, 255), 2)

    rgba = cv2.cvtColor(canvas, cv2.COLOR_BGRA2RGBA)
    img = Image.fromarray(rgba, mode="RGBA")
    draw = ImageDraw.Draw(img)
    f_title = _find_font(max(16, min(36, h // 10)), bold=True)
    f_sub = _find_font(max(12, min(22, h // 18)), bold=False)

    tb = draw.textbbox((0, 0), title, font=f_title)
    tw, th = tb[2] - tb[0], tb[3] - tb[1]
    draw.text(((w - tw) // 2, h // 2 - th - 6), title, font=f_title, fill=(235, 240, 250, 255))

    sb = draw.textbbox((0, 0), subtitle, font=f_sub)
    sw = sb[2] - sb[0]
    draw.text(((w - sw) // 2, h // 2 + 10), subtitle, font=f_sub, fill=(160, 172, 198, 255))

    return cv2.cvtColor(np.array(img), cv2.COLOR_RGBA2BGRA)


class BaseSource(ABC):
    def __init__(self, config: SourceConfig):
        self.config = config
        self._closed = False

    def update_config(self, config: SourceConfig) -> None:
        self.config = config

    @abstractmethod
    def get_frame(self, target_w: int, target_h: int) -> Optional[np.ndarray]:
        """Return a BGRA uint8 frame (H, W, 4), or None if not ready."""

    def close(self) -> None:
        self._closed = True


class ColorSource(BaseSource):
    def __init__(self, config: SourceConfig):
        super().__init__(config)
        self._cache_key: Optional[Tuple[Any, ...]] = None
        self._cached: Optional[np.ndarray] = None

    def get_frame(self, target_w: int, target_h: int) -> Optional[np.ndarray]:
        w = max(2, int(target_w))
        h = max(2, int(target_h))
        s = self.config.settings
        color = s.get("color", "#111626")
        gradient = bool(s.get("gradient", False))
        color2 = s.get("color2", "#1d2a45")
        key = (w, h, color, gradient, color2)
        if key == self._cache_key and self._cached is not None:
            return self._cached

        bgr1 = np.array(parse_hex_color_bgr(color), dtype=np.float32)
        frame = np.empty((h, w, 4), dtype=np.uint8)
        if gradient:
            bgr2 = np.array(parse_hex_color_bgr(color2), dtype=np.float32)
            t = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None, None]
            grad = bgr1 * (1.0 - t) + bgr2 * t
            frame[:, :, :3] = np.broadcast_to(grad.astype(np.uint8), (h, w, 3))
        else:
            frame[:, :, 0] = int(bgr1[0])
            frame[:, :, 1] = int(bgr1[1])
            frame[:, :, 2] = int(bgr1[2])
        frame[:, :, 3] = 255
        self._cache_key = key
        self._cached = frame
        return frame


class ImageSource(BaseSource):
    def __init__(self, config: SourceConfig):
        super().__init__(config)
        self._cache_key: Optional[Tuple[Any, ...]] = None
        self._cached: Optional[np.ndarray] = None

    def get_frame(self, target_w: int, target_h: int) -> Optional[np.ndarray]:
        w = max(2, int(target_w))
        h = max(2, int(target_h))
        path = (self.config.settings.get("path") or "").strip()
        keep_aspect = bool(self.config.settings.get("keep_aspect", True))

        if not path or not os.path.isfile(path):
            key = ("missing", w, h, path)
            if key != self._cache_key:
                self._cached = _make_placeholder_card(w, h, "Image Source", "Select an image file in Properties")
                self._cache_key = key
            return self._cached

        try:
            mtime = os.path.getmtime(path)
        except OSError:
            mtime = 0.0

        key = (path, mtime, w, h, keep_aspect)
        if key == self._cache_key and self._cached is not None:
            return self._cached

        try:
            with Image.open(path) as img:
                rgba = img.convert("RGBA")
                if keep_aspect:
                    rgba.thumbnail((w, h), Image.Resampling.LANCZOS)
                    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
                    ox = (w - rgba.width) // 2
                    oy = (h - rgba.height) // 2
                    canvas.paste(rgba, (ox, oy))
                    arr = np.array(canvas)
                else:
                    arr = np.array(rgba.resize((w, h), Image.Resampling.LANCZOS))
            self._cached = cv2.cvtColor(arr, cv2.COLOR_RGBA2BGRA)
            self._cache_key = key
            return self._cached
        except Exception as exc:
            self._cached = _make_placeholder_card(w, h, "Image Load Error", str(exc)[:48])
            self._cache_key = key
            return self._cached


class TextSource(BaseSource):
    def __init__(self, config: SourceConfig):
        super().__init__(config)
        self._cache_key: Optional[Tuple[Any, ...]] = None
        self._cached: Optional[np.ndarray] = None

    def get_frame(self, target_w: int, target_h: int) -> Optional[np.ndarray]:
        w = max(16, int(target_w))
        h = max(16, int(target_h))
        s = self.config.settings
        text = str(s.get("text", "Text Source"))
        font_size = int(s.get("font_size", 52))
        color = str(s.get("color", "#ffffff"))
        bg_color = str(s.get("bg_color", "#000000"))
        bg_opacity = float(s.get("bg_opacity", 0.4))
        outline_color = str(s.get("outline_color", "#000000"))
        outline_width = int(s.get("outline_width", 2))
        align = str(s.get("align", "center"))
        bold = bool(s.get("bold", True))
        padding = int(s.get("padding", 16))

        key = (w, h, text, font_size, color, bg_color, round(bg_opacity, 3), outline_color, outline_width, align, bold, padding)
        if key == self._cache_key and self._cached is not None:
            return self._cached

        bg_alpha = int(round(max(0.0, min(1.0, bg_opacity)) * 255))
        bg_rgba = _parse_hex_rgba(bg_color, bg_alpha)
        fg_rgba = _parse_hex_rgba(color, 255)
        stroke_rgba = _parse_hex_rgba(outline_color, 255)

        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        if bg_alpha > 0:
            radius = min(14, h // 4, w // 4)
            draw.rounded_rectangle([(0, 0), (w - 1, h - 1)], radius=radius, fill=bg_rgba)

        font = _find_font(font_size, bold=bold)
        bbox = draw.multiline_textbbox((0, 0), text, font=font, align=align, stroke_width=max(0, outline_width))
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]

        if align == "left":
            x = padding
        elif align == "right":
            x = max(padding, w - tw - padding)
        else:
            x = (w - tw) // 2
        y = (h - th) // 2 - bbox[1]

        draw.multiline_text(
            (x, y),
            text,
            font=font,
            fill=fg_rgba,
            align=align,
            stroke_width=max(0, outline_width),
            stroke_fill=stroke_rgba if outline_width > 0 else None,
        )

        self._cached = cv2.cvtColor(np.array(img), cv2.COLOR_RGBA2BGRA)
        self._cache_key = key
        return self._cached


class TimerSource(BaseSource):
    """Live Countdown Timer, Digital Clock, or Stopwatch overlay source with pause/reset support."""

    def __init__(self, config: SourceConfig):
        super().__init__(config)
        self._elapsed_sec: float = 0.0
        self._last_tick_ts: float = time.perf_counter()
        self._reset_token: int = int(config.settings.get("reset_token", 0))
        self._last_text = ""
        self._cached: Optional[np.ndarray] = None
        self._cache_size: Tuple[int, int] = (0, 0)

    def reset_timer(self) -> None:
        self._elapsed_sec = 0.0
        self._last_tick_ts = time.perf_counter()

    def _compute_text(self) -> str:
        s = self.config.settings
        token = int(s.get("reset_token", 0))
        if token != self._reset_token:
            self._reset_token = token
            self.reset_timer()

        now = time.perf_counter()
        dt = max(0.0, now - self._last_tick_ts)
        self._last_tick_ts = now
        if bool(s.get("running", True)):
            self._elapsed_sec += dt

        mode = str(s.get("mode", "countdown"))
        prefix = str(s.get("prefix", ""))
        if mode == "clock":
            return f"{prefix}{datetime.now().strftime('%H:%M:%S')}"
        if mode == "stopwatch":
            sec = max(0, int(self._elapsed_sec))
            m, r = divmod(sec, 60)
            h, m = divmod(m, 60)
            return f"{prefix}{h:02d}:{m:02d}:{r:02d}"
        dur = max(1, int(s.get("duration_sec", 300)))
        rem = max(0, int(round(dur - self._elapsed_sec)))
        if rem <= 0:
            return str(s.get("done_text", "WE ARE LIVE!"))
        m, r = divmod(rem, 60)
        h, m = divmod(m, 60)
        if h > 0:
            return f"{prefix}{h:02d}:{m:02d}:{r:02d}"
        return f"{prefix}{m:02d}:{r:02d}"

    def get_frame(self, target_w: int, target_h: int) -> Optional[np.ndarray]:
        w = max(64, int(target_w))
        h = max(32, int(target_h))
        text = self._compute_text()
        s = self.config.settings
        key_text = f"{text}|{s.get('font_size')}|{s.get('color')}|{s.get('bg_color')}|{s.get('accent_color')}"
        if key_text == self._last_text and self._cache_size == (w, h) and self._cached is not None:
            return self._cached

        bg_alpha = int(round(max(0.0, min(1.0, float(s.get("bg_opacity", 0.78)))) * 255))
        bg_rgba = _parse_hex_rgba(str(s.get("bg_color", "#162038")), bg_alpha)
        fg_rgba = _parse_hex_rgba(str(s.get("color", "#ffffff")), 255)
        acc_rgba = _parse_hex_rgba(str(s.get("accent_color", "#5b8cff")), 255)

        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        if bg_alpha > 0:
            rad = min(18, h // 4, w // 4)
            draw.rounded_rectangle([(2, 2), (w - 3, h - 3)], radius=rad, fill=bg_rgba, outline=acc_rgba, width=3)

        font = _find_font(int(s.get("font_size", 64)), bold=True)
        bbox = draw.textbbox((0, 0), text, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        draw.text(((w - tw) // 2, (h - th) // 2 - bbox[1]), text, font=font, fill=fg_rgba)

        self._cached = cv2.cvtColor(np.array(img), cv2.COLOR_RGBA2BGRA)
        self._last_text = key_text
        self._cache_size = (w, h)
        return self._cached


class TickerSource(BaseSource):
    """Animated broadcast scrolling news/social ticker bar with LIVE badge."""

    def __init__(self, config: SourceConfig):
        super().__init__(config)
        self._start_ts = time.perf_counter()
        self._strip_key: Optional[Tuple[Any, ...]] = None
        self._strip_img: Optional[np.ndarray] = None

    def _build_text_strip(self, h: int) -> np.ndarray:
        s = self.config.settings
        text = str(s.get("text", "LIVE BROADCAST")) + "     •     "
        fsize = int(s.get("font_size", 30))
        color = str(s.get("color", "#ffffff"))
        key = (h, text, fsize, color)
        if key == self._strip_key and self._strip_img is not None:
            return self._strip_img

        font = _find_font(fsize, bold=True)
        tmp = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
        d = ImageDraw.Draw(tmp)
        bb = d.textbbox((0, 0), text, font=font)
        tw = max(64, bb[2] - bb[0] + 24)
        th = bb[3] - bb[1]
        strip = Image.new("RGBA", (tw, h), (0, 0, 0, 0))
        sd = ImageDraw.Draw(strip)
        sd.text((0, (h - th) // 2 - bb[1]), text, font=font, fill=_parse_hex_rgba(color, 255))
        self._strip_img = cv2.cvtColor(np.array(strip), cv2.COLOR_RGBA2BGRA)
        self._strip_key = key
        return self._strip_img

    def get_frame(self, target_w: int, target_h: int) -> Optional[np.ndarray]:
        w = max(120, int(target_w))
        h = max(36, int(target_h))
        s = self.config.settings
        speed = float(s.get("speed", 110.0))
        bg_alpha = int(round(max(0.0, min(1.0, float(s.get("bg_opacity", 0.90)))) * 255))
        bg_bgr = parse_hex_color_bgr(str(s.get("bg_color", "#1a2542")))
        acc_bgr = parse_hex_color_bgr(str(s.get("accent_color", "#38bdf8")))
        badge = str(s.get("badge_text", "LIVE")).strip()

        strip = self._build_text_strip(h)
        sw = strip.shape[1]
        badge_w = min(w // 3, max(90, len(badge) * 20 + 36)) if badge else 0
        scroll_w = max(1, w - badge_w)

        tile_key = (self._strip_key, w, h, bg_bgr, acc_bgr, bg_alpha, badge_w)
        if getattr(self, "_tile_key", None) != tile_key:
            reps = max(3, (scroll_w + sw) // max(1, sw) + 2)
            tiled_txt = np.tile(strip, (1, reps, 1))
            bg_bar = np.empty((h, tiled_txt.shape[1], 4), dtype=np.uint8)
            bg_bar[:, :, :3] = bg_bgr
            bg_bar[:, :, 3] = bg_alpha
            bg_bar[:3, :, :3] = acc_bgr
            bg_bar[:3, :, 3] = 255
            ta = tiled_txt[:, :, 3:4].astype(np.uint16)
            inv_ta = 255 - ta
            bg_bar[:, :, :3] = (
                (tiled_txt[:, :, :3].astype(np.uint16) * ta + bg_bar[:, :, :3].astype(np.uint16) * inv_ta + 127) // 255
            ).astype(np.uint8)
            bg_bar[:, :, 3] = np.maximum(bg_bar[:, :, 3], tiled_txt[:, :, 3])
            self._tiled_bar = bg_bar

            if badge_w > 0:
                badge_arr = np.empty((h, badge_w, 4), dtype=np.uint8)
                badge_arr[:, :, :3] = acc_bgr
                badge_arr[:, :, 3] = 255
                rgba = cv2.cvtColor(badge_arr, cv2.COLOR_BGRA2RGBA)
                pimg = Image.fromarray(rgba, mode="RGBA")
                pdraw = ImageDraw.Draw(pimg)
                bfont = _find_font(max(14, int(h * 0.42)), bold=True)
                bb = pdraw.textbbox((0, 0), badge, font=bfont)
                bw, bh = bb[2] - bb[0], bb[3] - bb[1]
                pdraw.text(((badge_w - bw) // 2, (h - bh) // 2 - bb[1]), badge, font=bfont, fill=(10, 14, 24, 255))
                self._badge_img = cv2.cvtColor(np.array(pimg), cv2.COLOR_RGBA2BGRA)
            else:
                self._badge_img = None
            self._tile_key = tile_key

        t = time.perf_counter() - self._start_ts
        offset = int((t * speed) % sw)
        frame = np.empty((h, w, 4), dtype=np.uint8)
        if badge_w > 0 and self._badge_img is not None:
            frame[:, :badge_w] = self._badge_img
        frame[:, badge_w : badge_w + scroll_w] = self._tiled_bar[:, offset : offset + scroll_w]
        return frame


class SlideshowSource(BaseSource):
    """Automatically cycles through images in a chosen directory."""

    def __init__(self, config: SourceConfig):
        super().__init__(config)
        self._start_ts = time.perf_counter()
        self._files: List[str] = []
        self._loaded_folder: str = ""
        self._cache_key: Optional[Tuple[Any, ...]] = None
        self._cached: Optional[np.ndarray] = None

    def _scan(self, folder: str) -> None:
        if folder == self._loaded_folder:
            return
        self._loaded_folder = folder
        exts = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
        if folder and os.path.isdir(folder):
            self._files = sorted(
                os.path.join(folder, f) for f in os.listdir(folder) if f.lower().endswith(exts)
            )
        else:
            self._files = []

    def get_frame(self, target_w: int, target_h: int) -> Optional[np.ndarray]:
        w = max(32, int(target_w))
        h = max(32, int(target_h))
        folder = str(self.config.settings.get("folder", "")).strip()
        interval = max(1.0, float(self.config.settings.get("interval_sec", 5.0)))
        keep_aspect = bool(self.config.settings.get("keep_aspect", True))
        self._scan(folder)

        if not self._files:
            return _make_placeholder_card(w, h, "Image Slideshow", "Pick an image folder in Properties")

        idx = int((time.perf_counter() - self._start_ts) / interval) % len(self._files)
        path = self._files[idx]
        key = (path, w, h, keep_aspect)
        if key == self._cache_key and self._cached is not None:
            return self._cached

        try:
            with Image.open(path) as img:
                rgba = img.convert("RGBA")
                if keep_aspect:
                    rgba.thumbnail((w, h), Image.Resampling.LANCZOS)
                    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
                    canvas.paste(rgba, ((w - rgba.width) // 2, (h - rgba.height) // 2))
                    arr = np.array(canvas)
                else:
                    arr = np.array(rgba.resize((w, h), Image.Resampling.LANCZOS))
            self._cached = cv2.cvtColor(arr, cv2.COLOR_RGBA2BGRA)
            self._cache_key = key
            return self._cached
        except Exception:
            return _make_placeholder_card(w, h, "Slideshow Error", os.path.basename(path))


def _create_mss():
    """Create an MSS instance cleanly without mss 10.x deprecation warnings."""
    if mss is None:
        return None
    cls = getattr(mss, "MSS", None)
    return cls() if cls is not None else mss.mss()


class ScreenCaptureSource(BaseSource):
    """High-FPS monitor capture: Windows DXGI GPU Desktop Duplication (up to 240 FPS) + cross-platform MSS fallback."""

    def __init__(self, config: SourceConfig):
        super().__init__(config)
        self._lock = threading.Lock()
        self._latest_bgra: Optional[np.ndarray] = None
        self._frame_seq: int = 0
        self._error: Optional[str] = None
        self._last_access_time: float = time.perf_counter()
        self._scaled_cache_key: Optional[Tuple[int, int, int, bool]] = None
        self._scaled_cache: Optional[np.ndarray] = None
        self._placeholder_key: Optional[Tuple[int, int, str]] = None
        self._placeholder_frame: Optional[np.ndarray] = None
        self._stop_event = threading.Event()

        # DXGI GPU capture state (Windows)
        self._dxgi_key: Optional[Tuple[int, int]] = None
        self._dxgi_worker = None
        self._dxgi_mon_idx: int = -1
        self._dxgi_disabled: bool = False
        self._active_backend: str = "MSS"

        self._mss_thread: Optional[threading.Thread] = None
        if not self._try_attach_dxgi():
            self._start_mss_thread()

    @staticmethod
    def is_dxgi_available() -> bool:
        from pyobs.core.dxgi_capture import is_dxgi_available

        return is_dxgi_available()

    @property
    def active_backend(self) -> str:
        return self._active_backend

    @staticmethod
    def list_monitors() -> List[Dict[str, Any]]:
        if mss is None:
            return []
        try:
            with _create_mss() as sct:
                return [
                    {
                        "index": i,
                        "width": m["width"],
                        "height": m["height"],
                        "left": m["left"],
                        "top": m["top"],
                    }
                    for i, m in enumerate(sct.monitors)
                ]
        except Exception:
            return []

    def _wants_dxgi(self) -> bool:
        if self._dxgi_disabled:
            return False
        backend = str(self.config.settings.get("capture_backend", "auto")).lower()
        if backend == "mss":
            return False
        mon_idx = int(self.config.settings.get("monitor_index", 1))
        if mon_idx <= 0:
            # Monitor 0 ("All Monitors") spans virtual desktop -> handled cleanly by MSS
            return False
        return self.is_dxgi_available()

    def _try_attach_dxgi(self) -> bool:
        if not self._wants_dxgi():
            return False
        from pyobs.core.dxgi_capture import get_dxgi_manager

        mon_idx = int(self.config.settings.get("monitor_index", 1))
        target_fps = int(self.config.settings.get("target_fps", 60))
        res = get_dxgi_manager().acquire(mon_idx, target_fps=target_fps)
        if res is None:
            return False
        self._dxgi_key, self._dxgi_worker = res
        self._dxgi_mon_idx = mon_idx
        self._active_backend = "DXGI GPU"
        return True

    def _detach_dxgi(self) -> None:
        if self._dxgi_key is not None:
            from pyobs.core.dxgi_capture import get_dxgi_manager

            get_dxgi_manager().release(self._dxgi_key)
        self._dxgi_key = None
        self._dxgi_worker = None
        self._dxgi_mon_idx = -1

    def _start_mss_thread(self) -> None:
        if self._mss_thread is not None and self._mss_thread.is_alive():
            return
        self._active_backend = "MSS"
        self._mss_thread = threading.Thread(target=self._capture_loop, name="mss-screen-cap", daemon=True)
        self._mss_thread.start()

    def update_config(self, config: SourceConfig) -> None:
        super().update_config(config)
        backend = str(config.settings.get("capture_backend", "auto")).lower()
        if backend != "mss" and self._dxgi_disabled and backend == "dxgi":
            self._dxgi_disabled = False
        mon_idx = int(config.settings.get("monitor_index", 1))
        target_fps = int(config.settings.get("target_fps", 60))

        if self._wants_dxgi():
            if self._dxgi_worker is None or self._dxgi_mon_idx != mon_idx:
                self._detach_dxgi()
                if not self._try_attach_dxgi():
                    self._start_mss_thread()
            else:
                self._dxgi_worker.set_target_fps(target_fps)
        else:
            if self._dxgi_worker is not None:
                self._detach_dxgi()
            self._start_mss_thread()

    def _capture_loop(self) -> None:
        if mss is None:
            self._error = "mss library not installed"
            return

        sct = None
        try:
            sct = _create_mss()
        except Exception as exc:
            self._error = f"Display unavailable ({exc.__class__.__name__})"
            return

        cached_monitors: List[Dict[str, Any]] = []
        last_mon_refresh = 0.0

        try:
            while not self._stop_event.is_set():
                # Yield cleanly if DXGI GPU capture is actively serving frames
                if self._dxgi_worker is not None:
                    self._stop_event.wait(0.25)
                    continue

                t0 = time.perf_counter()
                if (t0 - self._last_access_time) > 0.8 and self._frame_seq > 0:
                    self._stop_event.wait(0.1)
                    continue

                if not cached_monitors or (t0 - last_mon_refresh) > 2.0:
                    cached_monitors = list(sct.monitors)
                    last_mon_refresh = t0
                if not cached_monitors:
                    self._error = "No monitors detected"
                    self._stop_event.wait(0.5)
                    continue

                mon_idx = int(self.config.settings.get("monitor_index", 1))
                idx = max(0, min(mon_idx, len(cached_monitors) - 1))
                try:
                    raw = sct.grab(cached_monitors[idx])
                    arr = np.asarray(raw, dtype=np.uint8)
                    if arr.ndim == 3 and arr.shape[2] == 4:
                        bgr = cv2.cvtColor(arr, cv2.COLOR_BGRA2BGR)
                    elif arr.ndim == 3 and arr.shape[2] == 3:
                        bgr = np.ascontiguousarray(arr)
                    else:
                        continue
                    with self._lock:
                        self._latest_bgra = bgr
                        self._frame_seq += 1
                        self._error = None
                except Exception as exc:
                    cached_monitors = []
                    with self._lock:
                        self._error = f"Capture failed: {exc}"
                    self._stop_event.wait(0.25)
                    continue

                target_fps = max(15, min(120, int(self.config.settings.get("target_fps", 60))))
                elapsed = time.perf_counter() - t0
                sleep_time = max(0.002, (1.0 / float(target_fps)) - elapsed)
                self._stop_event.wait(sleep_time)
        finally:
            try:
                sct.close()
            except Exception:
                pass

    def get_frame(self, target_w: int, target_h: int) -> Optional[np.ndarray]:
        w = max(2, int(target_w))
        h = max(2, int(target_h))
        self._last_access_time = time.perf_counter()

        frame: Optional[np.ndarray] = None
        seq = 0
        err: Optional[str] = None

        if self._dxgi_worker is not None:
            dx_frame, dx_seq, dx_err, dx_failed = self._dxgi_worker.get_latest()
            if dx_failed:
                # Automatically fall back to MSS if DXGI fails on this monitor/driver
                self._dxgi_disabled = True
                self._detach_dxgi()
                self._start_mss_thread()
            else:
                frame = dx_frame
                seq = dx_seq
                err = dx_err

        if self._dxgi_worker is None:
            with self._lock:
                frame = self._latest_bgra
                seq = self._frame_seq
                err = self._error

        if frame is None:
            msg = err or f"Initializing {self._active_backend} monitor capture..."
            pkey = (w, h, msg)
            if self._placeholder_key != pkey or self._placeholder_frame is None:
                self._placeholder_key = pkey
                self._placeholder_frame = _make_placeholder_card(w, h, "Screen Capture", msg)
            return self._placeholder_frame

        sharpen = bool(self.config.settings.get("sharpen_text", True))
        cache_key = (seq, w, h, sharpen)
        if self._scaled_cache_key == cache_key and self._scaled_cache is not None:
            return self._scaled_cache
        scaled = _sharp_resize(frame, w, h)
        if sharpen and (frame.shape[1] != w or frame.shape[0] != h):
            bgr = scaled[:, :, :3]
            blur = cv2.GaussianBlur(bgr, (0, 0), 1.0)
            if scaled.shape[2] == 3:
                scaled = cv2.addWeighted(bgr, 1.28, blur, -0.28, 0)
            else:
                out = scaled.copy()
                out[:, :, :3] = cv2.addWeighted(bgr, 1.28, blur, -0.28, 0)
                scaled = out
        self._scaled_cache_key = cache_key
        self._scaled_cache = scaled
        return scaled

    def close(self) -> None:
        super().close()
        self._stop_event.set()
        self._detach_dxgi()
        if self._mss_thread is not None and self._mss_thread.is_alive():
            self._mss_thread.join(timeout=0.8)


def _open_camera_capture(dev_idx: int) -> cv2.VideoCapture:
    """Prefer DirectShow on Windows to avoid 10-30s MSMF open/close stalls."""
    if os.name == "nt":
        cap = cv2.VideoCapture(dev_idx, cv2.CAP_DSHOW)
        if cap.isOpened():
            return cap
        cap.release()
    return cv2.VideoCapture(dev_idx)


class WebcamSource(BaseSource):
    def __init__(self, config: SourceConfig):
        super().__init__(config)
        self._lock = threading.Lock()
        self._latest_bgra: Optional[np.ndarray] = None
        self._frame_seq: int = 0
        self._error: Optional[str] = None
        self._current_device: Optional[int] = None
        self._current_props: Tuple[int, int, int] = (0, 0, 0)
        self._scaled_cache_key: Optional[Tuple[int, int, int]] = None
        self._scaled_cache: Optional[np.ndarray] = None
        self._placeholder_key: Optional[Tuple[int, int, str]] = None
        self._placeholder_frame: Optional[np.ndarray] = None
        self._stop_event = threading.Event()
        self._thread = threading.Thread(target=self._capture_loop, daemon=True)
        self._thread.start()

    @staticmethod
    def list_cameras(max_index: int = 5) -> List[int]:
        found = []
        for idx in range(max_index):
            cap = _open_camera_capture(idx)
            try:
                if cap is not None and cap.isOpened():
                    found.append(idx)
            finally:
                if cap is not None:
                    cap.release()
        return found

    def _capture_loop(self) -> None:
        cap: Optional[cv2.VideoCapture] = None
        try:
            while not self._stop_event.is_set():
                dev_idx = int(self.config.settings.get("device_index", 0))
                req_w = int(self.config.settings.get("width", 1920))
                req_h = int(self.config.settings.get("height", 1080))
                req_fps = int(self.config.settings.get("fps", 30))
                props = (req_w, req_h, req_fps)

                if cap is None or self._current_device != dev_idx:
                    if cap is not None:
                        cap.release()
                    cap = _open_camera_capture(dev_idx)
                    self._current_device = dev_idx
                    self._current_props = (0, 0, 0)
                    if not cap.isOpened():
                        with self._lock:
                            self._error = f"Camera {dev_idx} not available"
                            self._latest_bgra = None
                        cap.release()
                        cap = None
                        self._stop_event.wait(1.0)
                        continue

                if props != self._current_props:
                    cap.set(cv2.CAP_PROP_FRAME_WIDTH, req_w)
                    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, req_h)
                    cap.set(cv2.CAP_PROP_FPS, req_fps)
                    self._current_props = props

                ok, bgr = cap.read()
                if ok and bgr is not None:
                    with self._lock:
                        self._latest_bgra = bgr
                        self._frame_seq += 1
                        self._error = None
                else:
                    with self._lock:
                        self._error = f"Camera {dev_idx} signal lost"
                    self._stop_event.wait(0.2)
        finally:
            if cap is not None:
                cap.release()

    def get_frame(self, target_w: int, target_h: int) -> Optional[np.ndarray]:
        w = max(2, int(target_w))
        h = max(2, int(target_h))
        with self._lock:
            frame = self._latest_bgra
            seq = self._frame_seq
            err = self._error
        if frame is None:
            msg = err or "Opening camera device..."
            pkey = (w, h, msg)
            if self._placeholder_key != pkey or self._placeholder_frame is None:
                self._placeholder_key = pkey
                self._placeholder_frame = _make_placeholder_card(w, h, "Webcam Offline", msg, accent_bgr=(90, 90, 230))
            return self._placeholder_frame
        cache_key = (seq, w, h)
        if self._scaled_cache_key == cache_key and self._scaled_cache is not None:
            return self._scaled_cache
        if frame.shape[1] == w and frame.shape[0] == h:
            scaled = frame
        else:
            scaled = cv2.resize(frame, (w, h), interpolation=cv2.INTER_LINEAR)
        self._scaled_cache_key = cache_key
        self._scaled_cache = scaled
        return scaled

    def close(self) -> None:
        super().close()
        self._stop_event.set()
        if self._thread.is_alive():
            self._thread.join(timeout=1.2)


class MediaSource(BaseSource):
    """Hardware-friendly async video player with drift-free wallclock pacing & zero compositor blocking."""

    def __init__(self, config: SourceConfig):
        super().__init__(config)
        self._lock = threading.Lock()
        self._latest_bgr: Optional[np.ndarray] = None
        self._latest_size: Tuple[int, int] = (0, 0)
        self._target_size: Tuple[int, int] = (1280, 720)
        self._error: Optional[str] = None
        self._last_access_time: float = time.perf_counter()
        self._first_frame_event = threading.Event()
        self._wake_event = threading.Event()
        self._stop_event = threading.Event()
        self._placeholder_key: Optional[Tuple[int, int, str]] = None
        self._placeholder_frame: Optional[np.ndarray] = None
        self._thread = threading.Thread(target=self._decode_loop, daemon=True)
        self._thread.start()

    def update_config(self, config: SourceConfig) -> None:
        old_path = (self.config.settings.get("path") or "").strip()
        old_paused = bool(self.config.settings.get("paused", False))
        super().update_config(config)
        new_path = (config.settings.get("path") or "").strip()
        new_paused = bool(config.settings.get("paused", False))
        if new_path != old_path:
            self._first_frame_event.clear()
            self._wake_event.set()
        elif new_paused != old_paused:
            self._wake_event.set()

    def _decode_loop(self) -> None:
        cap: Optional[cv2.VideoCapture] = None
        loaded_path = ""
        video_fps = 30.0
        anchor_time = 0.0
        decoded_idx = 0

        try:
            while not self._stop_event.is_set():
                path = (self.config.settings.get("path") or "").strip()
                loop = bool(self.config.settings.get("loop", True))
                speed = max(0.25, min(4.0, float(self.config.settings.get("speed", 1.0))))
                paused = bool(self.config.settings.get("paused", False))

                if path != loaded_path:
                    if cap is not None:
                        cap.release()
                        cap = None
                    loaded_path = path
                    decoded_idx = 0
                    anchor_time = 0.0
                    if not path or not os.path.isfile(path):
                        with self._lock:
                            self._latest_bgr = None
                            self._error = "Select a video file in Properties"
                        self._first_frame_event.set()
                        self._wake_event.wait(0.25)
                        self._wake_event.clear()
                        continue
                    new_cap = cv2.VideoCapture(path)
                    if not new_cap.isOpened():
                        new_cap.release()
                        with self._lock:
                            self._latest_bgr = None
                            self._error = "Could not open video file"
                        self._first_frame_event.set()
                        self._wake_event.wait(0.5)
                        self._wake_event.clear()
                        continue
                    fps = new_cap.get(cv2.CAP_PROP_FPS)
                    video_fps = fps if fps and 1.0 <= fps <= 120.0 else 30.0
                    cap = new_cap
                    with self._lock:
                        self._error = None

                if cap is None:
                    self._wake_event.wait(0.25)
                    self._wake_event.clear()
                    continue

                now = time.perf_counter()
                idle_offscreen = (now - self._last_access_time) > 0.6
                if paused or (idle_offscreen and self._first_frame_event.is_set()):
                    anchor_time = 0.0
                    self._wake_event.wait(0.1)
                    self._wake_event.clear()
                    continue

                eff_fps = max(1.0, video_fps * speed)
                frame_interval = 1.0 / eff_fps

                if anchor_time <= 0.0:
                    anchor_time = now
                    decoded_idx = 0
                    frames_to_advance = 1
                else:
                    target_idx = int((now - anchor_time) * eff_fps) + 1
                    frames_to_advance = target_idx - decoded_idx
                    if frames_to_advance <= 0:
                        next_due = anchor_time + decoded_idx * frame_interval
                        wait_s = min(0.05, max(0.001, next_due - time.perf_counter()))
                        self._stop_event.wait(wait_s)
                        continue
                    if frames_to_advance > 12:
                        anchor_time = now
                        decoded_idx = 0
                        frames_to_advance = 1

                ok = True
                for _ in range(frames_to_advance - 1):
                    if not cap.grab():
                        ok = False
                        break
                    decoded_idx += 1

                if ok:
                    ok, bgr = cap.read()
                else:
                    bgr = None

                if not ok or bgr is None:
                    if loop:
                        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                        anchor_time = time.perf_counter()
                        decoded_idx = 0
                        ok, bgr = cap.read()
                        if not ok or bgr is None:
                            cap.release()
                            cap = cv2.VideoCapture(loaded_path)
                            if cap.isOpened():
                                ok, bgr = cap.read()
                            else:
                                cap.release()
                                cap = None
                        if not ok or bgr is None:
                            self._stop_event.wait(0.05)
                            continue
                    else:
                        self._stop_event.wait(0.1)
                        continue

                decoded_idx += 1
                tw, th = self._target_size
                if tw >= 2 and th >= 2 and (bgr.shape[1] != tw or bgr.shape[0] != th):
                    bgr = cv2.resize(bgr, (tw, th), interpolation=cv2.INTER_LINEAR)

                with self._lock:
                    self._latest_bgr = bgr
                    self._latest_size = (bgr.shape[1], bgr.shape[0])
                    self._error = None
                self._first_frame_event.set()
        finally:
            if cap is not None:
                cap.release()

    def get_frame(self, target_w: int, target_h: int) -> Optional[np.ndarray]:
        w = max(2, int(target_w))
        h = max(2, int(target_h))
        now = time.perf_counter()
        was_idle = (now - self._last_access_time) > 0.5
        self._last_access_time = now
        self._target_size = (w, h)
        if was_idle:
            self._wake_event.set()

        if not self._first_frame_event.is_set():
            path = (self.config.settings.get("path") or "").strip()
            if path:
                self._wake_event.set()
                self._first_frame_event.wait(timeout=0.25)

        with self._lock:
            frame = self._latest_bgr
            err = self._error

        if frame is None:
            msg = err or "Select a video file in Properties"
            key = (w, h, msg)
            if self._placeholder_key != key or self._placeholder_frame is None:
                self._placeholder_key = key
                self._placeholder_frame = _make_placeholder_card(w, h, "Media Source", msg)
            return self._placeholder_frame

        if frame.shape[1] != w or frame.shape[0] != h:
            return cv2.resize(frame, (w, h), interpolation=cv2.INTER_LINEAR)
        return frame

    def close(self) -> None:
        super().close()
        self._stop_event.set()
        self._wake_event.set()
        if self._thread.is_alive():
            self._thread.join(timeout=0.8)


class TestPatternSource(BaseSource):
    def __init__(self, config: SourceConfig):
        super().__init__(config)
        self._start_time = time.perf_counter()
        self._base_key: Optional[Tuple[Any, ...]] = None
        self._base_frame: Optional[np.ndarray] = None

    def _build_smpte_base(self, w: int, h: int) -> np.ndarray:
        frame = np.zeros((h, w, 4), dtype=np.uint8)
        frame[:, :, 3] = 255
        top_colors_bgr = [
            (192, 192, 192), (0, 192, 192), (192, 192, 0),
            (0, 192, 0), (192, 0, 192), (0, 0, 192), (192, 0, 0),
        ]
        y_mid = int(h * 0.68)
        y_low = int(h * 0.78)
        bar_w = w / 7.0
        for i, col in enumerate(top_colors_bgr):
            frame[:y_mid, int(round(i * bar_w)) : int(round((i + 1) * bar_w)), :3] = col

        mid_colors = [
            (192, 0, 0), (16, 16, 16), (192, 0, 192), (16, 16, 16),
            (192, 192, 0), (16, 16, 16), (192, 192, 192),
        ]
        for i, col in enumerate(mid_colors):
            frame[y_mid:y_low, int(round(i * bar_w)) : int(round((i + 1) * bar_w)), :3] = col

        ramp = np.linspace(16, 235, w, dtype=np.uint8)
        frame[y_low:, :, 0] = ramp
        frame[y_low:, :, 1] = ramp
        frame[y_low:, :, 2] = ramp
        cv2.rectangle(frame, (0, 0), (w - 1, h - 1), (70, 75, 92, 255), 2)
        return frame

    def get_frame(self, target_w: int, target_h: int) -> Optional[np.ndarray]:
        w = max(64, int(target_w))
        h = max(48, int(target_h))
        mode = str(self.config.settings.get("mode", "smpte"))
        show_clock = bool(self.config.settings.get("show_clock", True))
        label = str(self.config.settings.get("label", "STUDIO FEED"))
        t = time.perf_counter() - self._start_time

        if mode == "green_screen":
            frame = np.zeros((h, w, 4), dtype=np.uint8)
            frame[:, :, 1] = 255
            frame[:, :, 3] = 255
            cx = int(w * 0.5 + np.sin(t * 1.4) * (w * 0.06))
            cy = int(h * 0.52)
            r_head = max(14, min(w, h) // 7)
            cv2.ellipse(frame, (cx, cy + int(r_head * 1.85)), (int(r_head * 1.7), int(r_head * 1.25)), 0, 180, 360, (190, 95, 55, 255), -1)
            cv2.circle(frame, (cx, cy), r_head, (180, 200, 235, 255), -1)
            cv2.putText(frame, label, (18, h - 20), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255, 255), 2, cv2.LINE_AA)
            return frame

        if mode == "studio_cam":
            frame = np.zeros((h, w, 4), dtype=np.uint8)
            frame[:, :, 0] = 42
            frame[:, :, 1] = 30
            frame[:, :, 2] = 24
            frame[:, :, 3] = 255
            cx, cy = w // 2, h // 2
            for i in range(3):
                rad = int(((t * 36 + i * 35) % (min(w, h) * 0.45)) + 16)
                cv2.circle(frame, (cx, cy), rad, (125, 92, 62, 255), 1, cv2.LINE_AA)
            r_head = max(12, min(w, h) // 6)
            cv2.ellipse(frame, (cx, cy + int(r_head * 1.8)), (int(r_head * 1.7), int(r_head * 1.2)), 0, 180, 360, (165, 108, 72, 255), -1)
            cv2.circle(frame, (cx, cy - r_head // 5), r_head, (195, 168, 148, 255), -1)
            cv2.rectangle(frame, (12, 12), (min(w - 12, 118), 38), (16, 18, 26, 255), -1)
            cv2.circle(frame, (24, 25), 5, (70, 70, 240, 255), -1)
            cv2.putText(frame, label[:10], (36, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (235, 240, 250, 255), 1, cv2.LINE_AA)
            return frame

        key = ("smpte", w, h)
        if key != self._base_key or self._base_frame is None:
            self._base_frame = self._build_smpte_base(w, h)
            self._base_key = key

        frame = self._base_frame.copy()
        sweep_x = int((t * 160) % w)
        cv2.line(frame, (sweep_x, 0), (sweep_x, int(h * 0.68)), (255, 255, 255, 255), 2)

        box_w = min(w - 40, max(280, int(w * 0.44)))
        box_h = min(h - 40, max(76, int(h * 0.22)))
        bx = (w - box_w) // 2
        by = (int(h * 0.68) - box_h) // 2
        overlay = frame[by : by + box_h, bx : bx + box_w, :3].astype(np.float32) * 0.20
        frame[by : by + box_h, bx : bx + box_w, :3] = overlay.astype(np.uint8)
        cv2.rectangle(frame, (bx, by), (bx + box_w, by + box_h), (248, 189, 56, 255), 2)

        scale_main = max(0.65, min(1.25, box_w / 400.0))
        cv2.putText(frame, label, (bx + 22, by + int(box_h * 0.44)), cv2.FONT_HERSHEY_SIMPLEX, scale_main, (245, 248, 255, 255), 2, cv2.LINE_AA)
        if show_clock:
            tc = datetime.now().strftime("%H:%M:%S") + f".{int((t % 1.0) * 30):02d}"
            cv2.putText(frame, f"TC {tc}  |  {w}x{h}", (bx + 22, by + int(box_h * 0.80)), cv2.FONT_HERSHEY_SIMPLEX, scale_main * 0.7, (175, 220, 255, 255), 2, cv2.LINE_AA)
        return frame


class ChatOverlaySource(BaseSource):
    """On-screen live Kick / Twitch Chat layer rendered with alpha transparency & sequence caching."""

    def __init__(self, config: SourceConfig):
        super().__init__(config)
        self._cache_key: Optional[tuple] = None
        self._cached_bgra: Optional[np.ndarray] = None
        self._frame_seq: int = 0

    def get_frame(self, target_w: int, target_h: int) -> Optional[np.ndarray]:
        from pyobs.core.live_chat import get_live_chat_bus

        w, h = max(120, int(target_w)), max(120, int(target_h))
        bus = get_live_chat_bus()
        s = self.config.settings
        max_msgs = max(2, min(14, int(s.get("max_messages", 7))))
        bg_hex = str(s.get("bg_color", "#0b0f1a"))
        bg_op = max(0.0, min(1.0, float(s.get("bg_opacity", 0.72))))
        acc_hex = str(s.get("accent_color", "#53fc18"))
        title = str(s.get("title", "LIVE CHAT"))
        key = (w, h, bus.sequence, max_msgs, bg_hex, round(bg_op, 2), acc_hex, title)
        if key == self._cache_key and self._cached_bgra is not None:
            return self._cached_bgra

        bg_bgr = _hex_to_bgr(bg_hex)
        acc_bgr = _hex_to_bgr(acc_hex)
        canvas = np.zeros((h, w, 4), dtype=np.uint8)
        canvas[:, :, :3] = bg_bgr
        canvas[:, :, 3] = int(round(bg_op * 255))

        # Top accent header bar
        hdr_h = max(30, min(42, h // 8))
        canvas[:hdr_h, :, :3] = (min(255, bg_bgr[0] + 14), min(255, bg_bgr[1] + 14), min(255, bg_bgr[2] + 14))
        canvas[:hdr_h, :, 3] = min(255, int(round(max(bg_op, 0.85) * 255)))
        cv2.rectangle(canvas, (0, 0), (w - 1, h - 1), (*acc_bgr, 220), 2)
        cv2.circle(canvas, (18, hdr_h // 2), 6, (*acc_bgr, 255), -1, cv2.LINE_AA)
        cv2.putText(
            canvas, title[:22], (32, hdr_h - 11),
            cv2.FONT_HERSHEY_SIMPLEX, 0.56, (245, 248, 255, 255), 2, cv2.LINE_AA,
        )

        msgs = bus.get_recent_messages(max_msgs)
        y = hdr_h + 28
        row_h = max(24, (h - hdr_h - 16) // max(1, max_msgs))
        if not msgs:
            cv2.putText(
                canvas, "Connect Kick / Twitch chat...", (14, y),
                cv2.FONT_HERSHEY_SIMPLEX, 0.52, (160, 175, 200, 220), 1, cv2.LINE_AA,
            )
        else:
            max_chars = max(14, (w - 28) // 9)
            for m in msgs[-max_msgs:]:
                if y > h - 8:
                    break
                u_bgr = _hex_to_bgr(m.color)
                prefix = f"[{m.badge}] " if (m.badge and s.get("show_badges", True)) else ""
                u_txt = f"{prefix}{m.user}: "
                cv2.putText(
                    canvas, u_txt[:22], (14, y),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.52, (*u_bgr, 255), 2, cv2.LINE_AA,
                )
                u_px = min(w - 60, 14 + len(u_txt[:22]) * 9 + 4)
                body = m.text[: max(8, max_chars - len(u_txt[:22]))]
                cv2.putText(
                    canvas, body, (u_px, y),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.52, (242, 246, 255, 255), 1, cv2.LINE_AA,
                )
                y += row_h

        self._cache_key = key
        self._cached_bgra = canvas
        self._frame_seq += 1
        return canvas


class InputOverlaySource(BaseSource):
    """Live Keyboard (WASD + Space + Shift + Ctrl) & Mouse (LMB/RMB) input overlay for gamers."""

    _VK_MAP = {
        "W": 0x57, "A": 0x41, "S": 0x53, "D": 0x44,
        "SHIFT": 0x10, "CTRL": 0x11, "SPACE": 0x20,
        "LMB": 0x01, "RMB": 0x02,
    }

    def __init__(self, config: SourceConfig):
        super().__init__(config)
        self._cache_key: Optional[tuple] = None
        self._cached_bgra: Optional[np.ndarray] = None
        self._forced_keys: set[str] = set()
        self._frame_seq: int = 0

    def _poll_pressed(self) -> tuple[str, ...]:
        pressed = set(self._forced_keys)
        if os.name == "nt":
            try:
                import ctypes

                get_key = ctypes.windll.user32.GetAsyncKeyState
                for label, vk in self._VK_MAP.items():
                    if get_key(vk) & 0x8000:
                        pressed.add(label)
            except Exception:
                pass
        return tuple(sorted(pressed))

    def get_frame(self, target_w: int, target_h: int) -> Optional[np.ndarray]:
        w, h = max(180, int(target_w)), max(100, int(target_h))
        s = self.config.settings
        acc_hex = str(s.get("accent_color", "#53fc18"))
        bg_op = max(0.0, min(1.0, float(s.get("bg_opacity", 0.76))))
        pressed = self._poll_pressed()
        key = (w, h, acc_hex, round(bg_op, 2), pressed)
        if key == self._cache_key and self._cached_bgra is not None:
            return self._cached_bgra

        acc_bgr = _hex_to_bgr(acc_hex)
        canvas = np.zeros((h, w, 4), dtype=np.uint8)
        bg_a = int(round(bg_op * 255))

        def _draw_key(rx: float, ry: float, rw: float, rh: float, label: str) -> None:
            x1, y1 = int(rx * w), int(ry * h)
            x2, y2 = int((rx + rw) * w), int((ry + rh) * h)
            active = label in pressed
            fill = (*acc_bgr, 240) if active else (22, 27, 40, bg_a)
            fg = (12, 16, 22, 255) if active else (238, 242, 255, 255)
            border = (*acc_bgr, 255) if active else (75, 88, 118, 220)
            cv2.rectangle(canvas, (x1, y1), (x2, y2), fill, -1)
            cv2.rectangle(canvas, (x1, y1), (x2, y2), border, 2)
            font_sc = max(0.38, min(0.75, (y2 - y1) / 56.0))
            (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, font_sc, 2)
            tx = x1 + max(4, (x2 - x1 - tw) // 2)
            ty = y1 + (y2 - y1 + th) // 2
            cv2.putText(canvas, label, (tx, ty), cv2.FONT_HERSHEY_SIMPLEX, font_sc, fg, 2, cv2.LINE_AA)

        # Left side: WASD + Shift/Ctrl + Space
        _draw_key(0.24, 0.06, 0.16, 0.27, "W")
        _draw_key(0.06, 0.37, 0.16, 0.27, "A")
        _draw_key(0.24, 0.37, 0.16, 0.27, "S")
        _draw_key(0.42, 0.37, 0.16, 0.27, "D")
        _draw_key(0.06, 0.68, 0.18, 0.25, "SHIFT")
        _draw_key(0.26, 0.68, 0.32, 0.25, "SPACE")
        # Right side: Mouse LMB / RMB
        _draw_key(0.65, 0.10, 0.14, 0.42, "LMB")
        _draw_key(0.81, 0.10, 0.14, 0.42, "RMB")
        _draw_key(0.65, 0.56, 0.30, 0.36, "CTRL")

        self._cache_key = key
        self._cached_bgra = canvas
        self._frame_seq += 1
        return canvas


def create_source_backend(config: SourceConfig) -> BaseSource:
    st = config.source_type
    if st == SourceType.SCREEN.value:
        return ScreenCaptureSource(config)
    if st == SourceType.WEBCAM.value:
        return WebcamSource(config)
    if st == SourceType.IMAGE.value:
        return ImageSource(config)
    if st == SourceType.TEXT.value:
        return TextSource(config)
    if st == SourceType.COLOR.value:
        return ColorSource(config)
    if st == SourceType.MEDIA.value:
        return MediaSource(config)
    if st == SourceType.TEST_PATTERN.value:
        return TestPatternSource(config)
    if st == SourceType.TIMER.value:
        return TimerSource(config)
    if st == SourceType.TICKER.value:
        return TickerSource(config)
    if st == SourceType.SLIDESHOW.value:
        return SlideshowSource(config)
    if st == SourceType.BROWSER.value:
        from pyobs.core.browser_source import BrowserSource

        return BrowserSource(config)
    if st == SourceType.CHAT.value:
        return ChatOverlaySource(config)
    if st == SourceType.INPUT_OVERLAY.value:
        return InputOverlaySource(config)
    return ColorSource(config)
