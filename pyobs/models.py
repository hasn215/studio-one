"""Core configuration and scene data models for Studio One."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, Dict, List, Optional


class SourceType(str, Enum):
    SCREEN = "screen"
    WEBCAM = "webcam"
    IMAGE = "image"
    TEXT = "text"
    COLOR = "color"
    MEDIA = "media"
    TEST_PATTERN = "test_pattern"
    TIMER = "timer"
    TICKER = "ticker"
    SLIDESHOW = "slideshow"
    BROWSER = "browser"
    CHAT = "chat"
    INPUT_OVERLAY = "input_overlay"


class FilterType(str, Enum):
    CHROMA_KEY = "chroma_key"
    COLOR_CORRECTION = "color_correction"
    BLUR = "blur"
    SHARPEN = "sharpen"
    CROP = "crop"
    FLIP = "flip"
    VIGNETTE = "vignette"
    SHAPE_MASK = "shape_mask"
    BG_BLUR = "bg_blur"
    FACE_TRACK = "face_track"


class TransitionType(str, Enum):
    CUT = "cut"
    FADE = "fade"
    SLIDE_LEFT = "slide_left"
    SLIDE_RIGHT = "slide_right"
    SLIDE_UP = "slide_up"
    SLIDE_DOWN = "slide_down"
    WIPE_LEFT = "wipe_left"
    WIPE_RIGHT = "wipe_right"
    DIP_TO_BLACK = "dip_to_black"
    ZOOM = "zoom"
    STINGER_KICK = "stinger_kick"
    STINGER_CYBER = "stinger_cyber"
    STINGER_GOLD = "stinger_gold"


class QualityMode(str, Enum):
    LOSSLESS = "lossless"
    ULTRA_1080P60 = "ultra_1080p60"
    STUDIO_1080P30 = "studio_1080p30"
    BALANCED_720P60 = "balanced_720p60"
    PERFORMANCE_720P30 = "performance_720p30"


QUALITY_MODE_PRESETS: Dict[str, Dict[str, Any]] = {
    QualityMode.LOSSLESS.value: {
        "label": "Lossless Master (1080p60)",
        "canvas_width": 1920,
        "canvas_height": 1080,
        "output_width": 1920,
        "output_height": 1080,
        "fps": 60,
        "rec_bitrate_kbps": 28000,
        "stream_bitrate_kbps": 6000,
        "preset": "fast",
        "crf": 14,
        "sharp_scale": True,
    },
    QualityMode.ULTRA_1080P60.value: {
        "label": "Ultra Crisp (1080p60)",
        "canvas_width": 1920,
        "canvas_height": 1080,
        "output_width": 1920,
        "output_height": 1080,
        "fps": 60,
        "rec_bitrate_kbps": 16000,
        "stream_bitrate_kbps": 6000,
        "preset": "veryfast",
        "crf": 17,
        "sharp_scale": True,
    },
    QualityMode.STUDIO_1080P30.value: {
        "label": "Studio Sharp (1080p30)",
        "canvas_width": 1920,
        "canvas_height": 1080,
        "output_width": 1920,
        "output_height": 1080,
        "fps": 30,
        "rec_bitrate_kbps": 12000,
        "stream_bitrate_kbps": 5000,
        "preset": "veryfast",
        "crf": 18,
        "sharp_scale": True,
    },
    QualityMode.BALANCED_720P60.value: {
        "label": "Balanced (720p60)",
        "canvas_width": 1280,
        "canvas_height": 720,
        "output_width": 1280,
        "output_height": 720,
        "fps": 60,
        "rec_bitrate_kbps": 7500,
        "stream_bitrate_kbps": 4500,
        "preset": "veryfast",
        "crf": 20,
        "sharp_scale": True,
    },
    QualityMode.PERFORMANCE_720P30.value: {
        "label": "Low CPU (720p30)",
        "canvas_width": 1280,
        "canvas_height": 720,
        "output_width": 1280,
        "output_height": 720,
        "fps": 30,
        "rec_bitrate_kbps": 4500,
        "stream_bitrate_kbps": 3000,
        "preset": "ultrafast",
        "crf": 23,
        "sharp_scale": False,
    },
}


def _new_id() -> str:
    return uuid.uuid4().hex[:10]


@dataclass
class FilterConfig:
    id: str = field(default_factory=_new_id)
    name: str = "Filter"
    filter_type: str = FilterType.COLOR_CORRECTION.value
    enabled: bool = True
    params: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def create_default(cls, filter_type: FilterType, name: Optional[str] = None) -> "FilterConfig":
        defaults: Dict[FilterType, Dict[str, Any]] = {
            FilterType.CHROMA_KEY: {
                "key_color": "#00ff00",
                "similarity": 40,
                "smoothness": 12,
                "spill_reduction": 35,
            },
            FilterType.COLOR_CORRECTION: {
                "brightness": 0.0,
                "contrast": 1.0,
                "saturation": 1.0,
                "gamma": 1.0,
                "hue_shift": 0,
                "opacity": 1.0,
            },
            FilterType.BLUR: {"strength": 9},
            FilterType.SHARPEN: {"amount": 0.8},
            FilterType.CROP: {"left": 0, "right": 0, "top": 0, "bottom": 0},
            FilterType.FLIP: {"horizontal": True, "vertical": False},
            FilterType.VIGNETTE: {"strength": 0.45},
            FilterType.SHAPE_MASK: {
                "shape": "rounded",     # circle | rounded | hexagon | diamond
                "corner_radius": 36,
                "border_width": 5,
                "border_color": "#5b8cff",
            },
            FilterType.BG_BLUR: {
                "blur_strength": 25,    # odd 5..55
                "focus_radius": 0.62,   # 0.3..0.95
            },
            FilterType.FACE_TRACK: {
                "zoom": 1.35,           # 1.1..2.0
                "smoothing": 0.14,      # 0.05..0.5
            },
        }
        labels = {
            FilterType.CHROMA_KEY: "Chroma Key",
            FilterType.COLOR_CORRECTION: "Color Correction",
            FilterType.BLUR: "Gaussian Blur",
            FilterType.SHARPEN: "Sharpen",
            FilterType.CROP: "Crop / Pad",
            FilterType.FLIP: "Flip / Mirror",
            FilterType.VIGNETTE: "Vignette",
            FilterType.SHAPE_MASK: "Shape Mask & Border",
            FilterType.BG_BLUR: "Background Blur (No Green Screen)",
            FilterType.FACE_TRACK: "Auto-Frame Face Tracking",
        }
        return cls(
            name=name or labels.get(filter_type, filter_type.value),
            filter_type=filter_type.value,
            enabled=True,
            params=dict(defaults.get(filter_type, {})),
        )

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "FilterConfig":
        return cls(
            id=data.get("id", _new_id()),
            name=data.get("name", "Filter"),
            filter_type=data.get("filter_type", FilterType.COLOR_CORRECTION.value),
            enabled=bool(data.get("enabled", True)),
            params=dict(data.get("params", {})),
        )


@dataclass
class SourceConfig:
    id: str = field(default_factory=_new_id)
    name: str = "Source"
    source_type: str = SourceType.COLOR.value
    visible: bool = True
    locked: bool = False
    x: float = 0.0
    y: float = 0.0
    width: float = 1920.0
    height: float = 1080.0
    rotation: float = 0.0
    opacity: float = 1.0
    settings: Dict[str, Any] = field(default_factory=dict)
    filters: List[FilterConfig] = field(default_factory=list)

    @classmethod
    def default_settings(cls, source_type: SourceType) -> Dict[str, Any]:
        if source_type == SourceType.SCREEN:
            return {
                "monitor_index": 1,
                "capture_cursor": True,
                "sharpen_text": True,
                "capture_backend": "auto",  # auto (DXGI GPU -> MSS) | dxgi | mss
                "target_fps": 60,
            }
        if source_type == SourceType.WEBCAM:
            return {"device_index": 0, "width": 1920, "height": 1080, "fps": 30}
        if source_type == SourceType.IMAGE:
            return {"path": "", "keep_aspect": True}
        if source_type == SourceType.TEXT:
            return {
                "text": "LIVE BROADCAST",
                "font_size": 58,
                "color": "#ffffff",
                "bg_color": "#000000",
                "bg_opacity": 0.45,
                "outline_color": "#000000",
                "outline_width": 2,
                "align": "center",
                "bold": True,
                "padding": 22,
            }
        if source_type == SourceType.COLOR:
            return {"color": "#111626", "gradient": True, "color2": "#1d2a45"}
        if source_type == SourceType.MEDIA:
            return {"path": "", "loop": True, "speed": 1.0, "paused": False}
        if source_type == SourceType.TEST_PATTERN:
            return {"mode": "smpte", "show_clock": True, "label": "STUDIO FEED"}
        if source_type == SourceType.TIMER:
            return {
                "mode": "countdown",    # countdown | clock | stopwatch
                "duration_sec": 300,
                "running": True,
                "prefix": "STARTING IN ",
                "done_text": "WE ARE LIVE!",
                "font_size": 68,
                "color": "#ffffff",
                "bg_color": "#162038",
                "bg_opacity": 0.78,
                "accent_color": "#5b8cff",
            }
        if source_type == SourceType.TICKER:
            return {
                "text": "WELCOME TO THE STREAM   •   FOLLOW & SUBSCRIBE   •   POWERED BY CUSTOM STUDIO",
                "speed": 110.0,
                "font_size": 30,
                "color": "#ffffff",
                "bg_color": "#1b2848",
                "bg_opacity": 0.90,
                "accent_color": "#00d4ff",
                "badge_text": "LIVE",
            }
        if source_type == SourceType.SLIDESHOW:
            return {
                "folder": "",
                "interval_sec": 5.0,
                "keep_aspect": True,
            }
        if source_type == SourceType.BROWSER:
            return {
                "url": "",
                "html": "",
                "preset": "alert_demo",
                "width": 800,
                "height": 450,
                "fps": 30,
                "custom_css": "body { background-color: rgba(0, 0, 0, 0) !important; margin: 0 auto; overflow: hidden; }",
                "transparent": True,
                "mute_audio": False,
                "reload_nonce": 0,
            }
        if source_type == SourceType.CHAT:
            return {
                "max_messages": 7,
                "font_size": 22,
                "bg_color": "#0b0f1a",
                "bg_opacity": 0.72,
                "accent_color": "#53fc18",  # Kick Acid Green
                "show_badges": True,
                "title": "LIVE CHAT",
            }
        if source_type == SourceType.INPUT_OVERLAY:
            return {
                "style": "wasd_mouse",  # wasd_mouse | compact
                "accent_color": "#53fc18",
                "bg_opacity": 0.76,
            }
        return {}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "source_type": self.source_type,
            "visible": self.visible,
            "locked": self.locked,
            "x": self.x,
            "y": self.y,
            "width": self.width,
            "height": self.height,
            "rotation": self.rotation,
            "opacity": self.opacity,
            "settings": dict(self.settings),
            "filters": [f.to_dict() for f in self.filters],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SourceConfig":
        return cls(
            id=data.get("id", _new_id()),
            name=data.get("name", "Source"),
            source_type=data.get("source_type", SourceType.COLOR.value),
            visible=bool(data.get("visible", True)),
            locked=bool(data.get("locked", False)),
            x=float(data.get("x", 0.0)),
            y=float(data.get("y", 0.0)),
            width=float(data.get("width", 1920.0)),
            height=float(data.get("height", 1080.0)),
            rotation=float(data.get("rotation", 0.0)),
            opacity=float(data.get("opacity", 1.0)),
            settings=dict(data.get("settings", {})),
            filters=[FilterConfig.from_dict(f) for f in data.get("filters", [])],
        )


@dataclass
class SceneConfig:
    id: str = field(default_factory=_new_id)
    name: str = "Scene"
    sources: List[SourceConfig] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "sources": [s.to_dict() for s in self.sources],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SceneConfig":
        return cls(
            id=data.get("id", _new_id()),
            name=data.get("name", "Scene"),
            sources=[SourceConfig.from_dict(s) for s in data.get("sources", [])],
        )


@dataclass
class AudioDSPConfig:
    """Per-channel pro audio DSP settings (including real-time spectral AI noise removal)."""

    noise_gate_enabled: bool = False
    noise_gate_db: float = -42.0        # -60..-10 dB
    ai_noise_suppression: bool = False  # real-time spectral Wiener noise removal
    ai_noise_strength: float = 0.78     # 0.2..1.0
    compressor_enabled: bool = False
    compressor_threshold_db: float = -18.0
    compressor_ratio: float = 4.0       # 1.5..12.0
    high_pass_enabled: bool = False
    high_pass_hz: float = 85.0
    eq_low_db: float = 0.0              # -12..+12 dB
    eq_mid_db: float = 0.0              # -12..+12 dB
    eq_high_db: float = 0.0             # -12..+12 dB
    sync_offset_ms: int = 0             # 0..1000 ms

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AudioDSPConfig":
        return cls(
            noise_gate_enabled=bool(data.get("noise_gate_enabled", False)),
            noise_gate_db=float(data.get("noise_gate_db", -42.0)),
            ai_noise_suppression=bool(data.get("ai_noise_suppression", False)),
            ai_noise_strength=float(data.get("ai_noise_strength", 0.78)),
            compressor_enabled=bool(data.get("compressor_enabled", False)),
            compressor_threshold_db=float(data.get("compressor_threshold_db", -18.0)),
            compressor_ratio=float(data.get("compressor_ratio", 4.0)),
            high_pass_enabled=bool(data.get("high_pass_enabled", False)),
            high_pass_hz=float(data.get("high_pass_hz", 85.0)),
            eq_low_db=float(data.get("eq_low_db", 0.0)),
            eq_mid_db=float(data.get("eq_mid_db", 0.0)),
            eq_high_db=float(data.get("eq_high_db", 0.0)),
            sync_offset_ms=int(data.get("sync_offset_ms", 0)),
        )


@dataclass
class VoiceChangerConfig:
    """Real-time voice changer settings with ready-to-use voice presets."""

    enabled: bool = False
    preset: str = "normal"
    pitch_semitones: float = 0.0        # -12..+12 manual trim
    mix: float = 1.0                    # 0.0..1.0 dry/wet
    hear_myself: bool = False           # live audio monitor playback
    push_to_talk: bool = False          # only apply FX while PTT/toggle active

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "VoiceChangerConfig":
        return cls(
            enabled=bool(data.get("enabled", False)),
            preset=str(data.get("preset", "normal")),
            pitch_semitones=float(data.get("pitch_semitones", 0.0)),
            mix=float(data.get("mix", 1.0)),
            hear_myself=bool(data.get("hear_myself", False)),
            push_to_talk=bool(data.get("push_to_talk", False)),
        )


@dataclass
class AudioChannelConfig:
    id: str = field(default_factory=_new_id)
    name: str = "Mic / Aux"
    channel_type: str = "microphone"    # microphone | desktop | app_audio | test_tone
    device_index: Optional[int] = None
    volume: float = 0.85
    muted: bool = False
    monitoring: bool = False
    frequency: float = 440.0
    voice_fx_enabled: bool = True       # applies global Voice Changer when True (typically Mic)
    app_process_name: str = ""          # target process exe name for per-app audio (e.g. VALORANT.exe)
    app_pid: Optional[int] = None
    dsp: AudioDSPConfig = field(default_factory=AudioDSPConfig)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["dsp"] = self.dsp.to_dict()
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AudioChannelConfig":
        ch_type = data.get("channel_type", "microphone")
        return cls(
            id=data.get("id", _new_id()),
            name=data.get("name", "Audio"),
            channel_type=ch_type,
            device_index=data.get("device_index"),
            volume=float(data.get("volume", 0.85)),
            muted=bool(data.get("muted", False)),
            monitoring=bool(data.get("monitoring", False)),
            frequency=float(data.get("frequency", 440.0)),
            voice_fx_enabled=bool(data.get("voice_fx_enabled", ch_type == "microphone")),
            app_process_name=str(data.get("app_process_name", "")),
            app_pid=data.get("app_pid"),
            dsp=AudioDSPConfig.from_dict(data.get("dsp", {})),
        )


@dataclass
class SoundPadConfig:
    id: str = field(default_factory=_new_id)
    name: str = "Air Horn"
    builtin_sfx: str = "airhorn"        # built-in sound asset key or "" for custom file
    file_path: str = ""
    color: str = "#f97316"
    volume: float = 0.85
    category: str = "Hype"
    emoji: str = "🔊"
    hotkey: str = ""                    # optional global hotkey (e.g. "Ctrl+Alt+1")

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SoundPadConfig":
        return cls(
            id=data.get("id", _new_id()),
            name=data.get("name", "SFX"),
            builtin_sfx=data.get("builtin_sfx", ""),
            file_path=data.get("file_path", ""),
            color=data.get("color", "#4c7ef3"),
            volume=float(data.get("volume", 0.85)),
            category=str(data.get("category", "Custom" if data.get("file_path") else "Hype")),
            emoji=str(data.get("emoji", "🔊")),
            hotkey=str(data.get("hotkey", "")),
        )


def normalize_server_url(url: str, service: str = "") -> str:
    """Clean server URLs (strip spaces/trailing slash, auto-add rtmps:// for bare Kick IVS hostnames)."""
    cleaned = "".join((url or "").split()).rstrip("/")
    if not cleaned:
        return ""
    low = cleaned.lower()
    if not low.startswith(("rtmp://", "rtmps://", "srt://", "udp://")):
        if "live-video.net" in low or "kick" in (service or "").lower() or ":443" in low:
            cleaned = f"rtmps://{cleaned}"
        elif "." in cleaned:
            cleaned = f"rtmp://{cleaned}"
    return cleaned


def sanitize_stream_key(key: str, server_url: str = "") -> str:
    """Clean pasted stream keys (strip spaces/newlines/accidental server URL prefix)."""
    cleaned = "".join((key or "").split()).strip("/")
    if not cleaned:
        return ""
    base = normalize_server_url(server_url)
    if base and cleaned.lower().startswith(base.lower() + "/"):
        cleaned = cleaned[len(base) + 1 :].lstrip("/")
    elif cleaned.lower().startswith(("rtmp://", "rtmps://")):
        # User accidentally pasted full RTMP URL into the stream key field
        parts = cleaned.rsplit("/", 1)
        if len(parts) == 2 and parts[1]:
            cleaned = parts[1]
    return cleaned


@dataclass
class StreamDestination:
    id: str = field(default_factory=_new_id)
    name: str = "Primary Stream"
    service: str = "Twitch"
    server_url: str = "rtmp://live.twitch.tv/app"
    stream_key: str = ""
    enabled: bool = True

    def full_rtmp_url(self) -> str:
        base = normalize_server_url(self.server_url, self.service)
        key = sanitize_stream_key(self.stream_key, base)
        if key:
            return f"{base}/{key}"
        return base

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "StreamDestination":
        return cls(
            id=data.get("id", _new_id()),
            name=data.get("name", "Stream Target"),
            service=data.get("service", "Custom RTMP"),
            server_url=data.get("server_url", "rtmp://live.twitch.tv/app"),
            stream_key=data.get("stream_key", ""),
            enabled=bool(data.get("enabled", True)),
        )


@dataclass
class TransitionConfig:
    transition_type: str = TransitionType.FADE.value
    duration_ms: int = 400

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TransitionConfig":
        return cls(
            transition_type=data.get("transition_type", TransitionType.FADE.value),
            duration_ms=int(data.get("duration_ms", 400)),
        )


@dataclass
class VideoSettings:
    canvas_width: int = 1920
    canvas_height: int = 1080
    output_width: int = 1920
    output_height: int = 1080
    fps: int = 30
    quality_mode: str = QualityMode.STUDIO_1080P30.value
    vertical_mode: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "VideoSettings":
        return cls(
            canvas_width=int(data.get("canvas_width", 1920)),
            canvas_height=int(data.get("canvas_height", 1080)),
            output_width=int(data.get("output_width", 1920)),
            output_height=int(data.get("output_height", 1080)),
            fps=int(data.get("fps", 30)),
            quality_mode=str(data.get("quality_mode", QualityMode.STUDIO_1080P30.value)),
            vertical_mode=bool(data.get("vertical_mode", False)),
        )


@dataclass
class RecordingSettings:
    output_dir: str = ""
    container: str = "mp4"
    video_codec: str = "libx264"
    preset: str = "veryfast"
    video_bitrate_kbps: int = 12000
    crf: int = 18
    audio_bitrate_kbps: int = 192
    filename_pattern: str = "recording_%Y-%m-%d_%H-%M-%S"
    prompt_compress_on_finish: bool = True
    replay_buffer_seconds: int = 60
    replay_storage: str = "ram"             # ram | disk
    discord_copy_max_mb: float = 9.5        # 9.5 (Free) | 19.5 | 24.0 | 48.0
    sort_by_game: bool = True
    separate_audio_tracks: bool = False
    use_hevc: bool = False
    stretch_to_fill: bool = True
    show_mouse: bool = True
    notification_sounds: bool = True
    start_with_windows: bool = False
    high_priority: bool = True
    auto_replay_on_game: bool = False
    show_floating_toast: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "RecordingSettings":
        return cls(
            output_dir=data.get("output_dir", ""),
            container=data.get("container", "mp4"),
            video_codec=data.get("video_codec", "libx264"),
            preset=data.get("preset", "veryfast"),
            video_bitrate_kbps=int(data.get("video_bitrate_kbps", 12000)),
            crf=int(data.get("crf", 18)),
            audio_bitrate_kbps=int(data.get("audio_bitrate_kbps", 192)),
            filename_pattern=data.get("filename_pattern", "recording_%Y-%m-%d_%H-%M-%S"),
            prompt_compress_on_finish=bool(data.get("prompt_compress_on_finish", True)),
            replay_buffer_seconds=int(data.get("replay_buffer_seconds", 60)),
            replay_storage=str(data.get("replay_storage", "ram")),
            discord_copy_max_mb=float(data.get("discord_copy_max_mb", 9.5)),
            sort_by_game=bool(data.get("sort_by_game", True)),
            separate_audio_tracks=bool(data.get("separate_audio_tracks", False)),
            use_hevc=bool(data.get("use_hevc", False)),
            stretch_to_fill=bool(data.get("stretch_to_fill", True)),
            show_mouse=bool(data.get("show_mouse", True)),
            notification_sounds=bool(data.get("notification_sounds", True)),
            start_with_windows=bool(data.get("start_with_windows", False)),
            high_priority=bool(data.get("high_priority", True)),
            auto_replay_on_game=bool(data.get("auto_replay_on_game", False)),
            show_floating_toast=bool(data.get("show_floating_toast", True)),
        )


@dataclass
class StreamSettings:
    service: str = "Twitch"
    server_url: str = "rtmp://live.twitch.tv/app"
    stream_key: str = ""
    video_bitrate_kbps: int = 4500
    audio_bitrate_kbps: int = 160
    preset: str = "veryfast"
    keyframe_interval_sec: int = 2
    auto_archive_stream: bool = False
    extra_destinations: List[StreamDestination] = field(default_factory=list)
    # v3.7.0 Stream Stability & Performance settings
    stream_profile: str = "twitch_720p60"   # preset key from STREAM_PRESETS or "custom"
    stream_width: int = 0                   # 0 = Auto (capped <= 1920x1080 for RTMP stability)
    stream_height: int = 0                  # 0 = Auto
    stream_fps: int = 0                     # 0 = Auto (capped <= 60 FPS for RTMP stability)
    encoder: str = "auto"                   # auto | h264_nvenc | h264_amf | h264_qsv | h264_videotoolbox | libx264
    rate_control: str = "cbr"               # cbr (recommended for Twitch/YouTube/Kick) | vbr
    low_latency: bool = True                # zero-latency tune + immediate FLV packet flush
    auto_reconnect: bool = True             # auto-reconnect on network hiccups
    reconnect_delay_sec: int = 3            # base delay before reconnecting
    max_reconnects: int = 10                # max automatic reconnect attempts
    bandwidth_test_mode: bool = False       # Twitch ?bandwidthtest=true dry run

    def resolved_resolution_fps(self, video: VideoSettings) -> tuple[int, int, int]:
        """Resolve safe streaming (width, height, fps), capping 1440p/4K/144FPS recording down for RTMP."""
        if self.stream_width >= 320 and self.stream_height >= 180:
            w, h = int(self.stream_width), int(self.stream_height)
        else:
            w, h = int(video.output_width), int(video.output_height)
            # Standard RTMP platforms (Twitch/Kick) reject or destabilize above 1080p
            is_youtube = "youtube" in (self.service or "").lower()
            max_w, max_h = (2560, 1440) if is_youtube else (1920, 1080)
            if w > max_w or h > max_h:
                scale = min(max_w / float(w), max_h / float(h))
                w = max(320, int(round(w * scale)))
                h = max(180, int(round(h * scale)))
        # Ensure even dimensions for YUV420p H.264
        w = max(16, w - (w % 2))
        h = max(16, h - (h % 2))

        if self.stream_fps >= 15:
            fps = min(60, int(self.stream_fps))
        else:
            fps = min(60, max(15, int(video.fps)))
        return w, h, fps

    def full_rtmp_url(self) -> str:
        base = normalize_server_url(self.server_url, self.service)
        key = sanitize_stream_key(self.stream_key, base)
        if key:
            url = f"{base}/{key}"
            if (
                self.bandwidth_test_mode
                and "twitch" in (self.service or "").lower()
                and "bandwidthtest=" not in url.lower()
            ):
                sep = "&" if "?" in url else "?"
                url = f"{url}{sep}bandwidthtest=true"
            return url
        return base

    def active_urls(self) -> List[str]:
        urls: List[str] = []
        primary = self.full_rtmp_url()
        is_custom = (self.service or "").lower().startswith("custom")
        has_valid_primary = (
            bool(primary)
            and primary.startswith(("rtmp://", "rtmps://", "srt://", "udp://"))
            and (bool(sanitize_stream_key(self.stream_key, self.server_url)) or is_custom)
        )
        if has_valid_primary:
            urls.append(primary)
        for dest in self.extra_destinations:
            if dest.enabled:
                u = dest.full_rtmp_url()
                if u and u.startswith(("rtmp://", "rtmps://", "srt://", "udp://")):
                    urls.append(u)
        return urls

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["extra_destinations"] = [x.to_dict() for x in self.extra_destinations]
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "StreamSettings":
        return cls(
            service=data.get("service", "Twitch"),
            server_url=data.get("server_url", "rtmp://live.twitch.tv/app"),
            stream_key=data.get("stream_key", ""),
            video_bitrate_kbps=int(data.get("video_bitrate_kbps", 4500)),
            audio_bitrate_kbps=int(data.get("audio_bitrate_kbps", 160)),
            preset=data.get("preset", "veryfast"),
            keyframe_interval_sec=int(data.get("keyframe_interval_sec", 2)),
            auto_archive_stream=bool(data.get("auto_archive_stream", False)),
            extra_destinations=[
                StreamDestination.from_dict(x) for x in data.get("extra_destinations", [])
            ],
            stream_profile=str(data.get("stream_profile", "twitch_720p60")),
            stream_width=int(data.get("stream_width", 0)),
            stream_height=int(data.get("stream_height", 0)),
            stream_fps=int(data.get("stream_fps", 0)),
            encoder=str(data.get("encoder", "auto")),
            rate_control=str(data.get("rate_control", "cbr")),
            low_latency=bool(data.get("low_latency", True)),
            auto_reconnect=bool(data.get("auto_reconnect", True)),
            reconnect_delay_sec=max(1, int(data.get("reconnect_delay_sec", 3))),
            max_reconnects=max(0, int(data.get("max_reconnects", 10))),
            bandwidth_test_mode=bool(data.get("bandwidth_test_mode", False)),
        )


@dataclass
class AudioSettings:
    sample_rate: int = 48000
    channels: int = 2
    auto_ducking_enabled: bool = False
    auto_ducking_db: float = -9.0       # -18..-3 dB ducking on game/desktop when talking

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AudioSettings":
        return cls(
            sample_rate=int(data.get("sample_rate", 48000)),
            channels=int(data.get("channels", 2)),
            auto_ducking_enabled=bool(data.get("auto_ducking_enabled", False)),
            auto_ducking_db=float(data.get("auto_ducking_db", -9.0)),
        )


@dataclass
class ChatSettings:
    platform: str = "kick"              # kick | twitch
    channel: str = ""
    show_game_hud: bool = False
    chat_sound_triggers: bool = True
    trigger_cooldown_sec: int = 12
    hud_opacity: float = 0.82

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ChatSettings":
        return cls(
            platform=str(data.get("platform", "kick")),
            channel=str(data.get("channel", "")),
            show_game_hud=bool(data.get("show_game_hud", False)),
            chat_sound_triggers=bool(data.get("chat_sound_triggers", True)),
            trigger_cooldown_sec=max(1, int(data.get("trigger_cooldown_sec", 12))),
            hud_opacity=float(data.get("hud_opacity", 0.82)),
        )


@dataclass
class VerticalDualSettings:
    enabled: bool = False
    layout: str = "split_cam"           # split_cam | blur_fill
    dual_record: bool = True
    dual_stream_url: str = ""
    dual_stream_key: str = ""
    auto_vertical_replay: bool = False
    bitrate_kbps: int = 4500

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "VerticalDualSettings":
        return cls(
            enabled=bool(data.get("enabled", False)),
            layout=str(data.get("layout", "split_cam")),
            dual_record=bool(data.get("dual_record", True)),
            dual_stream_url=str(data.get("dual_stream_url", "")),
            dual_stream_key=str(data.get("dual_stream_key", "")),
            auto_vertical_replay=bool(data.get("auto_vertical_replay", False)),
            bitrate_kbps=int(data.get("bitrate_kbps", 4500)),
        )


@dataclass
class MacroStep:
    action: str = "play_sound"  # switch_scene | play_sound | toggle_voice | set_voice_preset | toggle_mute | save_replay | take_snapshot | wait_ms
    param: str = ""
    delay_ms: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "MacroStep":
        return cls(
            action=str(data.get("action", "play_sound")),
            param=str(data.get("param", "")),
            delay_ms=max(0, int(data.get("delay_ms", 0))),
        )


@dataclass
class MacroConfig:
    id: str = field(default_factory=_new_id)
    name: str = "Macro"
    emoji: str = "⚡"
    color: str = "#53fc18"
    hotkey: str = ""
    steps: List[MacroStep] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "emoji": self.emoji,
            "color": self.color,
            "hotkey": self.hotkey,
            "steps": [s.to_dict() for s in self.steps],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "MacroConfig":
        return cls(
            id=data.get("id", _new_id()),
            name=str(data.get("name", "Macro")),
            emoji=str(data.get("emoji", "⚡")),
            color=str(data.get("color", "#53fc18")),
            hotkey=str(data.get("hotkey", "")),
            steps=[MacroStep.from_dict(s) for s in data.get("steps", [])],
        )


def default_macros() -> List[MacroConfig]:
    return [
        MacroConfig(
            id="macro_hype",
            name="Hype Clutch",
            emoji="🔥",
            color="#f97316",
            steps=[
                MacroStep(action="play_sound", param="airhorn"),
                MacroStep(action="save_replay", param="", delay_ms=250),
                MacroStep(action="take_snapshot", param="", delay_ms=250),
            ],
        ),
        MacroConfig(
            id="macro_brb",
            name="Quick BRB",
            emoji="☕",
            color="#38bdf8",
            steps=[
                MacroStep(action="switch_scene", param="BRB / Ending"),
                MacroStep(action="toggle_mute", param="on", delay_ms=150),
            ],
        ),
        MacroConfig(
            id="macro_gg",
            name="Victory GG",
            emoji="🏆",
            color="#53fc18",
            steps=[
                MacroStep(action="play_sound", param="victory"),
                MacroStep(action="play_sound", param="applause", delay_ms=600),
            ],
        ),
    ]


@dataclass
class AutoSceneSwitcherConfig:
    enabled: bool = False
    game_scene_name: str = "In-Game"
    idle_scene_name: str = "Just Chatting"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AutoSceneSwitcherConfig":
        return cls(
            enabled=bool(data.get("enabled", False)),
            game_scene_name=str(data.get("game_scene_name", "In-Game")),
            idle_scene_name=str(data.get("idle_scene_name", "Just Chatting")),
        )


@dataclass
class HotkeySettings:
    toggle_recording: str = "Ctrl+F9"
    toggle_streaming: str = "Ctrl+Shift+S"
    toggle_studio_mode: str = "Ctrl+Shift+M"
    trigger_transition: str = "Ctrl+Space"
    mute_all: str = "Ctrl+F6"
    save_replay: str = "Ctrl+F10"
    take_snapshot: str = "Ctrl+F11"
    copy_for_discord: str = "Ctrl+F7"
    toggle_voice_changer: str = "Ctrl+Shift+V"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "HotkeySettings":
        return cls(
            toggle_recording=data.get("toggle_recording", "Ctrl+F9"),
            toggle_streaming=data.get("toggle_streaming", "Ctrl+Shift+S"),
            toggle_studio_mode=data.get("toggle_studio_mode", "Ctrl+Shift+M"),
            trigger_transition=data.get("trigger_transition", "Ctrl+Space"),
            mute_all=data.get("mute_all", "Ctrl+F6"),
            save_replay=data.get("save_replay", "Ctrl+F10"),
            take_snapshot=data.get("take_snapshot", "Ctrl+F11"),
            copy_for_discord=data.get("copy_for_discord", "Ctrl+F7"),
            toggle_voice_changer=data.get("toggle_voice_changer", "Ctrl+Shift+V"),
        )


_LEGACY_DEFAULT_SFX = {"airhorn", "applause", "ding", "whoosh", "rimshot", "bass_drop", "chime", "victory"}


def default_soundboard_pads() -> List[SoundPadConfig]:
    from pyobs.core.soundboard import BUILTIN_SOUND_CATALOG

    return [
        SoundPadConfig(
            name=label,
            builtin_sfx=sid,
            color=color,
            category=cat,
            emoji=emoji,
        )
        for sid, label, emoji, cat, color in BUILTIN_SOUND_CATALOG
    ]


@dataclass
class StudioProject:
    collection_name: str = "Studio One"
    theme: str = "ember"                # ember | midnight | neon | slate
    language: str = "en"                # en | ar
    scenes: List[SceneConfig] = field(default_factory=list)
    active_program_scene_id: str = ""
    active_preview_scene_id: str = ""
    studio_mode: bool = False
    transition: TransitionConfig = field(default_factory=TransitionConfig)
    audio_channels: List[AudioChannelConfig] = field(default_factory=list)
    voice_changer: VoiceChangerConfig = field(default_factory=VoiceChangerConfig)
    soundboard: List[SoundPadConfig] = field(default_factory=default_soundboard_pads)
    video: VideoSettings = field(default_factory=VideoSettings)
    recording: RecordingSettings = field(default_factory=RecordingSettings)
    stream: StreamSettings = field(default_factory=StreamSettings)
    audio: AudioSettings = field(default_factory=AudioSettings)
    hotkeys: HotkeySettings = field(default_factory=HotkeySettings)
    chat: ChatSettings = field(default_factory=ChatSettings)
    vertical_dual: VerticalDualSettings = field(default_factory=VerticalDualSettings)
    macros: List[MacroConfig] = field(default_factory=default_macros)
    auto_switcher: AutoSceneSwitcherConfig = field(default_factory=AutoSceneSwitcherConfig)
    enabled_plugins: Dict[str, bool] = field(default_factory=dict)
    remote_port: int = 8765

    def get_scene(self, scene_id: str) -> Optional[SceneConfig]:
        for s in self.scenes:
            if s.id == scene_id:
                return s
        return None

    def apply_quality_mode(self, mode: str) -> None:
        preset = QUALITY_MODE_PRESETS.get(mode)
        if not preset:
            return
        old_w = max(1, self.video.canvas_width)
        old_h = max(1, self.video.canvas_height)
        new_w = int(preset["canvas_width"])
        new_h = int(preset["canvas_height"])
        if self.video.vertical_mode:
            new_w, new_h = new_h, new_w

        sx = new_w / float(old_w)
        sy = new_h / float(old_h)
        if abs(sx - 1.0) > 1e-3 or abs(sy - 1.0) > 1e-3:
            for sc in self.scenes:
                for src in sc.sources:
                    src.x = round(src.x * sx, 1)
                    src.y = round(src.y * sy, 1)
                    src.width = max(16.0, round(src.width * sx, 1))
                    src.height = max(16.0, round(src.height * sy, 1))

        self.video.quality_mode = mode
        self.video.canvas_width = new_w
        self.video.canvas_height = new_h
        self.video.output_width = new_w
        self.video.output_height = new_h
        self.video.fps = int(preset["fps"])
        self.recording.video_bitrate_kbps = int(preset["rec_bitrate_kbps"])
        self.recording.preset = str(preset["preset"])
        self.recording.crf = int(preset["crf"])
        self.stream.video_bitrate_kbps = int(preset["stream_bitrate_kbps"])
        self.stream.preset = str(preset["preset"])

    def to_dict(self) -> Dict[str, Any]:
        return {
            "collection_name": self.collection_name,
            "theme": self.theme,
            "language": self.language,
            "scenes": [s.to_dict() for s in self.scenes],
            "active_program_scene_id": self.active_program_scene_id,
            "active_preview_scene_id": self.active_preview_scene_id,
            "studio_mode": self.studio_mode,
            "transition": self.transition.to_dict(),
            "audio_channels": [a.to_dict() for a in self.audio_channels],
            "voice_changer": self.voice_changer.to_dict(),
            "soundboard": [p.to_dict() for p in self.soundboard],
            "video": self.video.to_dict(),
            "recording": self.recording.to_dict(),
            "stream": self.stream.to_dict(),
            "audio": self.audio.to_dict(),
            "hotkeys": self.hotkeys.to_dict(),
            "chat": self.chat.to_dict(),
            "vertical_dual": self.vertical_dual.to_dict(),
            "macros": [m.to_dict() for m in self.macros],
            "auto_switcher": self.auto_switcher.to_dict(),
            "enabled_plugins": dict(self.enabled_plugins),
            "remote_port": self.remote_port,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "StudioProject":
        scenes = [SceneConfig.from_dict(s) for s in data.get("scenes", [])]
        prog_id = data.get("active_program_scene_id", "")
        prev_id = data.get("active_preview_scene_id", "")
        if scenes:
            ids = {s.id for s in scenes}
            if prog_id not in ids:
                prog_id = scenes[0].id
            if prev_id not in ids:
                prev_id = scenes[0].id
        pads_raw = data.get("soundboard")
        pads = [SoundPadConfig.from_dict(p) for p in pads_raw] if pads_raw else default_soundboard_pads()
        # Seamlessly upgrade untouched legacy 8-pad synthetic soundboards to the 30 real sounds
        if (
            pads
            and len(pads) <= 8
            and all((not p.file_path) and (p.builtin_sfx in _LEGACY_DEFAULT_SFX) for p in pads)
        ):
            pads = default_soundboard_pads()
        macros_raw = data.get("macros")
        macros = [MacroConfig.from_dict(m) for m in macros_raw] if macros_raw else default_macros()
        return cls(
            collection_name=data.get("collection_name", "Studio One"),
            theme=str(data.get("theme", "ember")),
            language=str(data.get("language", "en")),
            scenes=scenes,
            active_program_scene_id=prog_id,
            active_preview_scene_id=prev_id,
            studio_mode=bool(data.get("studio_mode", False)),
            transition=TransitionConfig.from_dict(data.get("transition", {})),
            audio_channels=[AudioChannelConfig.from_dict(a) for a in data.get("audio_channels", [])],
            voice_changer=VoiceChangerConfig.from_dict(data.get("voice_changer", {})),
            soundboard=pads,
            video=VideoSettings.from_dict(data.get("video", {})),
            recording=RecordingSettings.from_dict(data.get("recording", {})),
            stream=StreamSettings.from_dict(data.get("stream", {})),
            audio=AudioSettings.from_dict(data.get("audio", {})),
            hotkeys=HotkeySettings.from_dict(data.get("hotkeys", {})),
            chat=ChatSettings.from_dict(data.get("chat", {})),
            vertical_dual=VerticalDualSettings.from_dict(data.get("vertical_dual", {})),
            macros=macros,
            auto_switcher=AutoSceneSwitcherConfig.from_dict(data.get("auto_switcher", {})),
            enabled_plugins=dict(data.get("enabled_plugins", {})),
            remote_port=int(data.get("remote_port", 8765)),
        )

    @classmethod
    def create_default(cls, recordings_dir: str = "") -> "StudioProject":
        """Create a crisp 1080p multi-scene studio preset."""
        # Scene 1: Main Broadcast (1920x1080 native sharp canvas)
        bg_color = SourceConfig(
            name="Studio Backdrop",
            source_type=SourceType.COLOR.value,
            x=0, y=0, width=1920, height=1080,
            settings={"color": "#0e1220", "gradient": True, "color2": "#18243e"},
        )
        main_feed = SourceConfig(
            name="Main Display Feed",
            source_type=SourceType.TEST_PATTERN.value,
            x=72, y=64, width=1360, height=765,
            settings={"mode": "smpte", "show_clock": True, "label": "DISPLAY FEED 1080P"},
        )
        cam_pip = SourceConfig(
            name="Camera PiP",
            source_type=SourceType.TEST_PATTERN.value,
            x=1470, y=64, width=380, height=280,
            settings={"mode": "studio_cam", "show_clock": False, "label": "CAM 1"},
            filters=[FilterConfig.create_default(FilterType.SHAPE_MASK, name="Rounded Cam Frame")],
        )
        ticker = SourceConfig(
            name="Live News Ticker",
            source_type=SourceType.TICKER.value,
            x=72, y=940, width=1778, height=76,
            settings={
                "text": "CUSTOM STUDIO LIVE   •   1080P SHARP QUALITY MODE   •   BUILT-IN VOICE CHANGER & DISCORD COMPRESSOR",
                "speed": 115.0,
                "font_size": 30,
                "color": "#f4f7ff",
                "bg_color": "#1a2542",
                "bg_opacity": 0.92,
                "accent_color": "#38bdf8",
                "badge_text": "LIVE",
            },
        )
        scene_main = SceneConfig(
            name="Main Stage",
            sources=[bg_color, main_feed, cam_pip, ticker],
        )

        # Scene 2: Starting Soon with live countdown timer
        starting_bg = SourceConfig(
            name="Gradient Backdrop",
            source_type=SourceType.COLOR.value,
            x=0, y=0, width=1920, height=1080,
            settings={"color": "#150e2b", "gradient": True, "color2": "#0c2038"},
        )
        starting_title = SourceConfig(
            name="Starting Soon Title",
            source_type=SourceType.TEXT.value,
            x=260, y=280, width=1400, height=160,
            settings={
                "text": "STREAM STARTING SOON",
                "font_size": 84,
                "color": "#ffffff",
                "bg_color": "#000000",
                "bg_opacity": 0.0,
                "outline_color": "#5b8cff",
                "outline_width": 4,
                "align": "center",
                "bold": True,
                "padding": 16,
            },
        )
        countdown = SourceConfig(
            name="Countdown Timer",
            source_type=SourceType.TIMER.value,
            x=560, y=490, width=800, height=170,
            settings=SourceConfig.default_settings(SourceType.TIMER),
        )
        scene_starting = SceneConfig(
            name="Starting Soon",
            sources=[starting_bg, starting_title, countdown],
        )

        # Scene 3: Be Right Back
        brb_bg = SourceConfig(
            name="BRB Backdrop",
            source_type=SourceType.COLOR.value,
            x=0, y=0, width=1920, height=1080,
            settings={"color": "#19111c", "gradient": True, "color2": "#2a1630"},
        )
        brb_title = SourceConfig(
            name="BRB Message",
            source_type=SourceType.TEXT.value,
            x=360, y=420, width=1200, height=180,
            settings={
                "text": "BE RIGHT BACK",
                "font_size": 90,
                "color": "#fde047",
                "bg_color": "#000000",
                "bg_opacity": 0.35,
                "outline_color": "#000000",
                "outline_width": 4,
                "align": "center",
                "bold": True,
                "padding": 22,
            },
        )
        scene_brb = SceneConfig(
            name="Be Right Back",
            sources=[brb_bg, brb_title],
        )

        audio_channels = [
            AudioChannelConfig(
                name="Mic / Voice FX",
                channel_type="microphone",
                volume=0.95,
                muted=False,
                voice_fx_enabled=True,
            ),
            AudioChannelConfig(
                name="Desktop Audio",
                channel_type="desktop",
                volume=0.80,
                muted=False,
                voice_fx_enabled=False,
            ),
        ]

        return cls(
            collection_name="Studio One",
            theme="ember",
            scenes=[scene_main, scene_starting, scene_brb],
            active_program_scene_id=scene_main.id,
            active_preview_scene_id=scene_starting.id,
            studio_mode=False,
            transition=TransitionConfig(transition_type=TransitionType.FADE.value, duration_ms=420),
            audio_channels=audio_channels,
            voice_changer=VoiceChangerConfig(),
            soundboard=default_soundboard_pads(),
            video=VideoSettings(),
            recording=RecordingSettings(output_dir=recordings_dir),
        )
