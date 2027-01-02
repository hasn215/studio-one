"""1-Click Complete 4-Scene Animated Stream Packs (Kick Acid Green, Cyber Neon, Esports Gold, Minimal Pro, Synthwave)."""

from __future__ import annotations

from typing import Any, Dict, List

from pyobs.models import (
    FilterConfig,
    FilterType,
    SceneConfig,
    SourceConfig,
    SourceType,
    StudioProject,
    TransitionType,
)


STREAM_PACK_CATALOG: Dict[str, Dict[str, Any]] = {
    "kick_acid": {
        "name": "Kick Acid Green",
        "emoji": "🟢",
        "description": "Signature Kick neon green + obsidian dark 4-scene pro broadcast pack",
        "bg1": "#080d0a",
        "bg2": "#102418",
        "accent": "#53fc18",
        "theme": "midnight",
        "transition": TransitionType.STINGER_KICK.value,
    },
    "cyber_neon": {
        "name": "Cyber Neon",
        "emoji": "⚡",
        "description": "Electric cyan & magenta cyberpunk pack with laser stinger sweep",
        "bg1": "#0b0a1f",
        "bg2": "#1b1138",
        "accent": "#38bdf8",
        "theme": "neon",
        "transition": TransitionType.STINGER_CYBER.value,
    },
    "esports_gold": {
        "name": "Esports Gold",
        "emoji": "🏆",
        "description": "Championship obsidian & luxury gold esports arena pack",
        "bg1": "#0f0e13",
        "bg2": "#241d11",
        "accent": "#fbbf24",
        "theme": "ember",
        "transition": TransitionType.STINGER_GOLD.value,
    },
    "minimal_pro": {
        "name": "Minimal Clean Pro",
        "emoji": "✨",
        "description": "Ultra-clean slate studio layout with subtle rounded overlays",
        "bg1": "#0d1117",
        "bg2": "#161d29",
        "accent": "#60a5fa",
        "theme": "slate",
        "transition": TransitionType.FADE.value,
    },
    "synthwave": {
        "name": "Retro Synthwave",
        "emoji": "🌆",
        "description": "80s sunset violet & hot pink neon arcade stream pack",
        "bg1": "#170926",
        "bg2": "#330e3b",
        "accent": "#f472b6",
        "theme": "neon",
        "transition": TransitionType.STINGER_CYBER.value,
    },
}


def build_stream_pack_scenes(pack_id: str, width: int = 1920, height: int = 1080) -> List[SceneConfig]:
    """Generate a complete 4-scene studio (Starting Soon, In-Game, Just Chatting, BRB/Ending)."""
    cfg = STREAM_PACK_CATALOG.get(pack_id) or STREAM_PACK_CATALOG["kick_acid"]
    bg1, bg2, accent = cfg["bg1"], cfg["bg2"], cfg["accent"]
    name = cfg["name"]
    sx, sy = width / 1920.0, height / 1080.0

    def _cam_filter() -> FilterConfig:
        fc = FilterConfig.create_default(FilterType.SHAPE_MASK, name="Styled Cam Frame")
        fc.params["border_color"] = accent
        fc.params["border_width"] = 6
        fc.params["corner_radius"] = 28
        return fc

    # 1. Starting Soon
    sc_start = SceneConfig(
        name="Starting Soon",
        sources=[
            SourceConfig(
                name="Pack Backdrop", source_type=SourceType.COLOR.value,
                x=0, y=0, width=width, height=height,
                settings={"color": bg1, "gradient": True, "color2": bg2},
            ),
            SourceConfig(
                name="Starting Title", source_type=SourceType.TEXT.value,
                x=160 * sx, y=220 * sy, width=1600 * sx, height=160 * sy,
                settings={
                    "text": f"STREAM STARTING SOON  •  {name.upper()}",
                    "font_size": int(60 * sy), "color": "#ffffff",
                    "bg_color": bg1, "bg_opacity": 0.4,
                    "outline_color": accent, "outline_width": 2, "align": "center", "bold": True,
                },
            ),
            SourceConfig(
                name="Countdown Timer", source_type=SourceType.TIMER.value,
                x=460 * sx, y=430 * sy, width=1000 * sx, height=200 * sy,
                settings={
                    "mode": "countdown", "duration_sec": 300, "running": True,
                    "prefix": "LIVE IN ", "done_text": "WE ARE LIVE!",
                    "font_size": int(72 * sy), "color": "#ffffff",
                    "bg_color": bg2, "bg_opacity": 0.84, "accent_color": accent,
                },
            ),
            SourceConfig(
                name="Starting Chat", source_type=SourceType.CHAT.value,
                x=1420 * sx, y=640 * sy, width=440 * sx, height=360 * sy,
                settings={"accent_color": accent, "bg_color": bg1, "bg_opacity": 0.78, "max_messages": 6, "title": "PRE-STREAM CHAT"},
            ),
        ],
    )

    # 2. In-Game
    sc_game = SceneConfig(
        name="In-Game",
        sources=[
            SourceConfig(
                name="Game Display (DXGI)", source_type=SourceType.SCREEN.value,
                x=0, y=0, width=width, height=height,
                settings=SourceConfig.default_settings(SourceType.SCREEN),
            ),
            SourceConfig(
                name="Facecam PiP", source_type=SourceType.WEBCAM.value,
                x=1490 * sx, y=40 * sy, width=390 * sx, height=270 * sy,
                settings=SourceConfig.default_settings(SourceType.WEBCAM),
                filters=[_cam_filter()],
            ),
            SourceConfig(
                name="On-Screen Chat", source_type=SourceType.CHAT.value,
                x=1490 * sx, y=340 * sy, width=390 * sx, height=380 * sy,
                settings={"accent_color": accent, "bg_color": bg1, "bg_opacity": 0.68, "max_messages": 7, "title": "LIVE CHAT"},
            ),
            SourceConfig(
                name="Keyboard & Mouse HUD", source_type=SourceType.INPUT_OVERLAY.value,
                x=36 * sx, y=870 * sy, width=360 * sx, height=170 * sy,
                settings={"accent_color": accent, "bg_opacity": 0.72, "style": "wasd_mouse"},
            ),
        ],
    )

    # 3. Just Chatting
    sc_chat = SceneConfig(
        name="Just Chatting",
        sources=[
            SourceConfig(
                name="Chat Backdrop", source_type=SourceType.COLOR.value,
                x=0, y=0, width=width, height=height,
                settings={"color": bg1, "gradient": True, "color2": bg2},
            ),
            SourceConfig(
                name="Main Camera", source_type=SourceType.WEBCAM.value,
                x=50 * sx, y=60 * sy, width=1300 * sx, height=840 * sy,
                settings=SourceConfig.default_settings(SourceType.WEBCAM),
                filters=[_cam_filter()],
            ),
            SourceConfig(
                name="Big Live Chat", source_type=SourceType.CHAT.value,
                x=1390 * sx, y=60 * sy, width=480 * sx, height=840 * sy,
                settings={"accent_color": accent, "bg_color": bg1, "bg_opacity": 0.82, "max_messages": 12, "title": "LIVE CHAT"},
            ),
            SourceConfig(
                name="Bottom Ticker", source_type=SourceType.TICKER.value,
                x=50 * sx, y=940 * sy, width=1820 * sx, height=86 * sy,
                settings={
                    "text": f"JUST CHATTING  •  FOLLOW & DROP A !horn IN CHAT  •  POWERED BY STUDIO ONE v4",
                    "speed": 110.0, "font_size": int(30 * sy), "color": "#ffffff",
                    "bg_color": bg2, "bg_opacity": 0.90, "accent_color": accent, "badge_text": "LIVE",
                },
            ),
        ],
    )

    # 4. BRB / Ending
    sc_brb = SceneConfig(
        name="BRB / Ending",
        sources=[
            SourceConfig(
                name="BRB Backdrop", source_type=SourceType.COLOR.value,
                x=0, y=0, width=width, height=height,
                settings={"color": bg2, "gradient": True, "color2": bg1},
            ),
            SourceConfig(
                name="BRB Headline", source_type=SourceType.TEXT.value,
                x=200 * sx, y=380 * sy, width=1520 * sx, height=220 * sy,
                settings={
                    "text": "BE RIGHT BACK — THANKS FOR WATCHING!",
                    "font_size": int(64 * sy), "color": "#ffffff",
                    "bg_color": bg1, "bg_opacity": 0.55,
                    "outline_color": accent, "outline_width": 2, "align": "center", "bold": True,
                },
            ),
        ],
    )
    return [sc_start, sc_game, sc_chat, sc_brb]


def apply_stream_pack(project: StudioProject, pack_id: str) -> str:
    """Install a full 4-scene stream pack into project and switch to the matching theme & stinger."""
    cfg = STREAM_PACK_CATALOG.get(pack_id)
    if not cfg:
        raise ValueError(f"Unknown stream pack: {pack_id}")
    scenes = build_stream_pack_scenes(pack_id, project.video.canvas_width, project.video.canvas_height)
    project.scenes = scenes
    project.active_program_scene_id = scenes[1].id  # Start on In-Game
    project.active_preview_scene_id = scenes[0].id  # Preview Starting Soon
    project.theme = str(cfg["theme"])
    project.transition.transition_type = str(cfg["transition"])
    project.transition.duration_ms = 550
    return str(cfg["name"])
