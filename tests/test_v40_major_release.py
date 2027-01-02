"""Comprehensive automated tests for Studio One v4.0.0 Major Release features."""

from __future__ import annotations

import json
import os
import subprocess
import time
import zipfile
from pathlib import Path
from typing import Dict, List

import cv2
import numpy as np
import pytest

from pyobs.core.audio import AudioMixer
from pyobs.core.audio_dsp import AudioDSPProcessor, SpectralNoiseSuppressor
from pyobs.core.clips import burn_clip_caption, create_montage, export_thumbnail_with_title, probe_video_duration
from pyobs.core.compositor import SceneCompositor
from pyobs.core.i18n import is_rtl, tr
from pyobs.core.live_chat import (
    ChatMessage,
    get_live_chat_bus,
    parse_kick_pusher_event,
    parse_twitch_irc_line,
)
from pyobs.core.macros import MacroEngine, export_studio_pack, import_studio_pack
from pyobs.core.output import find_ffmpeg
from pyobs.core.plugin_system import PluginManager
from pyobs.core.sources import ChatOverlaySource, InputOverlaySource, create_source_backend
from pyobs.core.stream_packs import STREAM_PACK_CATALOG, apply_stream_pack
from pyobs.core.transitions import blend_transition
from pyobs.core.vertical_engine import DualVerticalOutput, compose_vertical_frame
from pyobs.models import (
    AudioChannelConfig,
    AudioDSPConfig,
    AudioSettings,
    MacroConfig,
    MacroStep,
    RecordingSettings,
    SourceConfig,
    SourceType,
    StudioProject,
    TransitionType,
    VerticalDualSettings,
)


# ---------------------------------------------------------------------------
# 1. Full Plugin & Extension System (Built-ins, Template, .py, .s1plugin, Zip-Slip)
# ---------------------------------------------------------------------------
def test_plugin_system_builtins_and_hooks(tmp_path: Path):
    triggered_sounds: List[str] = []
    switched_scenes: List[str] = []
    notices: List[str] = []

    pm = PluginManager(plugins_dir=str(tmp_path / "plugins"), enabled_map={})
    pm.set_host_callback("play_sound", lambda k: triggered_sounds.append(k) or True)
    pm.set_host_callback("switch_scene", lambda n: switched_scenes.append(n) or True)
    pm.add_notify_callback(lambda m: notices.append(m))

    ids = {r.manifest.id for r in pm.list_plugins()}
    assert {"builtin_watermark_clock", "builtin_chat_bot", "builtin_goal_bar"}.issubset(ids)

    # 1) Stream Watermark & Live Clock modifies program frame when enabled
    pm.set_enabled("builtin_watermark_clock", True)
    frame = np.zeros((360, 640, 3), dtype=np.uint8)
    out = pm.apply_video_hooks(frame)
    assert out.shape == frame.shape
    assert int(out.sum()) > 0

    # 2) Chat Command Bot triggers soundboard on "!horn" and respects cooldown
    pm.set_enabled("builtin_chat_bot", True)
    pm.emit_chat_message({"user": "KickViewer", "text": "INSANE CLUTCH !horn", "platform": "kick"})
    assert triggered_sounds == ["airhorn"]
    # Immediate duplicate within cooldown should not fire again
    pm.emit_chat_message({"user": "KickViewer", "text": "!horn", "platform": "kick"})
    assert triggered_sounds == ["airhorn"]

    # 3) Stream Goal Bar custom actions (+1 Progress / Reset) + visual bar rendering
    pm.set_enabled("builtin_goal_bar", True)
    rec_goal = pm.get_plugin("builtin_goal_bar")
    assert rec_goal is not None and rec_goal.ctx is not None
    assert len(rec_goal.ctx.actions) >= 2
    for lbl, fn in rec_goal.ctx.actions.items():
        if "+1" in lbl:
            fn()
    frame2 = np.zeros((360, 640, 3), dtype=np.uint8)
    out2 = pm.apply_video_hooks(frame2)
    assert int(out2.sum()) > 0
    for lbl, fn in rec_goal.ctx.actions.items():
        if "reset" in lbl.lower():
            fn()


def test_plugin_install_template_s1plugin_and_zip_slip_guard(tmp_path: Path):
    plugins_dir = tmp_path / "plugins"
    events: List[str] = []
    pm = PluginManager(plugins_dir=str(plugins_dir), enabled_map={})
    pm.add_notify_callback(lambda m: events.append(m))

    # 1) Create Plugin Template and verify it auto-loads
    ok, msg = pm.create_plugin_template("My Hype Plugin", author="Hasan", category="streaming")
    assert ok, msg
    rec = pm.get_plugin("my_hype_plugin")
    assert rec is not None and rec.manifest.builtin is False
    pm.set_enabled("my_hype_plugin", True)
    pm.emit_scene_change("In-Game")
    pm.emit_stream_start({"service": "Kick"})
    pm.emit_stream_stop()
    assert rec.error == ""

    # 2) Install standalone .py plugin
    standalone_py = tmp_path / "custom_tint.py"
    standalone_py.write_text(
        "from pyobs.core.plugin_system import StudioOnePlugin\n"
        "class CustomTintPlugin(StudioOnePlugin):\n"
        "    plugin_id = 'custom_tint'\n"
        "    plugin_name = 'Custom Tint'\n"
        "    def process_video_frame(self, frame_bgr):\n"
        "        out = frame_bgr.copy()\n"
        "        out[0:10, 0:10] = (0, 255, 0)\n"
        "        return out\n",
        encoding="utf-8",
    )
    ok_py, msg_py = pm.install_plugin_from_path(str(standalone_py))
    assert ok_py, msg_py
    assert pm.get_plugin("custom_tint") is not None
    pm.set_enabled("custom_tint", True)
    res_f = pm.apply_video_hooks(np.zeros((64, 64, 3), dtype=np.uint8))
    assert tuple(res_f[2, 2]) == (0, 255, 0)

    # 3) Install packaged .s1plugin archive
    s1_zip = tmp_path / "pack_plugin.s1plugin"
    with zipfile.ZipFile(s1_zip, "w") as zf:
        zf.writestr(
            "plugin.json",
            json.dumps(
                {
                    "id": "zip_demo_plugin",
                    "name": "Zip Demo Plugin",
                    "version": "1.2.0",
                    "author": "Community",
                    "category": "audio",
                    "entry": "main.py",
                }
            ),
        )
        zf.writestr(
            "main.py",
            "from pyobs.core.plugin_system import StudioOnePlugin\n"
            "class ZipDemo(StudioOnePlugin):\n"
            "    plugin_id = 'zip_demo_plugin'\n"
            "    plugin_name = 'Zip Demo Plugin'\n"
            "    def process_audio_block(self, pcm_float32, sample_rate):\n"
            "        return pcm_float32 * 0.5\n",
        )
    ok_zip, msg_zip = pm.install_plugin_from_path(str(s1_zip))
    assert ok_zip, msg_zip
    assert pm.get_plugin("zip_demo_plugin") is not None
    pm.set_enabled("zip_demo_plugin", True)
    pcm = np.ones((256, 2), dtype=np.float32)
    out_pcm = pm.apply_audio_hooks(pcm, 48000)
    assert np.allclose(out_pcm, 0.5, atol=1e-5)

    # 4) Uninstall user plugin works cleanly, while built-in cannot be deleted
    ok_un, _ = pm.uninstall_plugin("zip_demo_plugin")
    assert ok_un
    assert pm.get_plugin("zip_demo_plugin") is None
    ok_bi, _ = pm.uninstall_plugin("builtin_watermark_clock")
    assert not ok_bi

    # 5) Zip-slip traversal path inside malicious archive must be rejected
    evil_zip = tmp_path / "evil.s1plugin"
    with zipfile.ZipFile(evil_zip, "w") as zf:
        zf.writestr("../../escaped.py", "print('bad')")
    ok_evil, msg_evil = pm.install_plugin_from_path(str(evil_zip))
    assert not ok_evil
    assert "unsafe" in msg_evil.lower() or "failed" in msg_evil.lower()


# ---------------------------------------------------------------------------
# 2. Live Kick & Twitch Chat Parsers, On-Screen Chat Source & Game HUD
# ---------------------------------------------------------------------------
def test_live_chat_parsers_and_chat_overlay_source():
    tw = parse_twitch_irc_line(":saudgamer!saudgamer@saudgamer.tmi.twitch.tv PRIVMSG #shroud :Let's gooo!")
    assert tw is not None
    assert tw.platform == "twitch"
    assert tw.user == "saudgamer"
    assert tw.text == "Let's gooo!"
    assert parse_twitch_irc_line("PING :tmi.twitch.tv") is None

    kick_payload = json.dumps(
        {
            "event": "App\\Events\\ChatMessageEvent",
            "data": json.dumps(
                {
                    "content": "W Kick stream!",
                    "sender": {
                        "username": "KickKing",
                        "identity": {"color": "#53fc18", "badges": [{"type": "subscriber"}]},
                    },
                }
            ),
        }
    )
    km = parse_kick_pusher_event(kick_payload)
    assert km is not None
    assert km.platform == "kick"
    assert km.user == "KickKing"
    assert km.text == "W Kick stream!"
    assert km.badge == "SUBS"

    bus = get_live_chat_bus()
    bus.push_message(user="Tester", text="Hello Chat Overlay!", platform="kick")
    cfg = SourceConfig(name="Live Chat", source_type=SourceType.CHAT.value, width=420, height=320)
    src = create_source_backend(cfg)
    assert isinstance(src, ChatOverlaySource)
    img1 = src.get_frame(420, 320)
    assert img1 is not None and img1.shape == (320, 420, 4)
    assert int(img1[:, :, 3].max()) > 0
    bus.push_message(user="Viewer2", text="New message renders!", platform="twitch")
    img2 = src.get_frame(420, 320)
    assert img2 is not None and not np.array_equal(img1, img2)


# ---------------------------------------------------------------------------
# 3. Dual 9:16 Vertical Engine (split_cam + blur_fill + real 1080x1920 MP4)
# ---------------------------------------------------------------------------
def test_dual_vertical_compose_and_mp4_recording(tmp_path: Path):
    src_16x9 = np.zeros((1080, 1920, 3), dtype=np.uint8)
    cv2.rectangle(src_16x9, (1200, 40), (1880, 460), (20, 180, 240), -1)  # simulated facecam PiP
    cv2.circle(src_16x9, (960, 540), 220, (24, 252, 83), -1)

    # Warm up OpenCV threadpool once before checking steady-state frame latency
    _ = compose_vertical_frame(src_16x9, layout="split_cam", target_w=1080, target_h=1920)

    t0 = time.perf_counter()
    v_split = compose_vertical_frame(src_16x9, layout="split_cam", target_w=1080, target_h=1920)
    ms_split = (time.perf_counter() - t0) * 1000.0
    assert v_split.shape == (1920, 1080, 3)
    assert ms_split < 250.0

    t1 = time.perf_counter()
    v_blur = compose_vertical_frame(src_16x9, layout="blur_fill", target_w=1080, target_h=1920)
    ms_blur = (time.perf_counter() - t1) * 1000.0
    assert v_blur.shape == (1920, 1080, 3)
    assert ms_blur < 250.0

    if not find_ffmpeg():
        pytest.skip("FFmpeg unavailable")

    proj = StudioProject.create_default(str(tmp_path))
    proj.video.canvas_width = 640
    proj.video.canvas_height = 360
    proj.video.fps = 24
    comp = SceneCompositor(proj)
    mixer = AudioMixer(proj.audio_channels)
    vert = DualVerticalOutput(comp, mixer)
    out_mp4 = str(tmp_path / "dual_vertical_test.mp4")

    comp.start()
    mixer.start()
    try:
        time.sleep(0.2)
        vert.start_vertical_recording(
            proj.video,
            RecordingSettings(output_dir=str(tmp_path), preset="ultrafast"),
            proj.audio,
            VerticalDualSettings(enabled=True, layout="split_cam", bitrate_kbps=3500),
            explicit_path=out_mp4,
        )
        assert vert.is_recording
        time.sleep(0.9)
        vert.stop_vertical_recording()
    finally:
        vert.shutdown()
        comp.stop()
        mixer.stop()

    assert os.path.isfile(out_mp4) and os.path.getsize(out_mp4) > 4000
    cap = cv2.VideoCapture(out_mp4)
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()
    assert (w, h) == (1080, 1920)


# ---------------------------------------------------------------------------
# 4. Broadcast AI Spectral Noise Suppression & Smart Auto-Ducking
# ---------------------------------------------------------------------------
def test_ai_spectral_noise_suppression_and_auto_ducking():
    rng = np.random.default_rng(42)
    ns = SpectralNoiseSuppressor(fft_size=512)

    # Feed 24 blocks of stationary white fan noise so noise floor adapts cleanly
    in_rms_vals = []
    out_rms_vals = []
    for i in range(24):
        blk = (rng.normal(0.0, 0.04, size=(1024,))).astype(np.float32)
        t0 = time.perf_counter()
        cleaned = ns.process_mono(blk, strength=0.88)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert cleaned.shape == blk.shape
        assert elapsed_ms < 25.0
        if i >= 12:
            in_rms_vals.append(float(np.sqrt(np.mean(blk * blk))))
            out_rms_vals.append(float(np.sqrt(np.mean(cleaned * cleaned))))

    # Stationary noise energy must drop substantially (> 35% RMS reduction = > 58% noise power cut)
    assert np.mean(out_rms_vals) < np.mean(in_rms_vals) * 0.65

    # Also test stereo AudioDSPProcessor pipeline with AI noise suppression enabled
    dsp_cfg = AudioDSPConfig(
        ai_noise_suppression=True,
        ai_noise_strength=0.8,
        noise_gate_enabled=False,
        compressor_enabled=False,
    )
    dsp = AudioDSPProcessor(sample_rate=48000, channels=2)
    stereo_noise = rng.normal(0.0, 0.03, size=(1024, 2)).astype(np.float32)
    out_dsp = dsp.process(stereo_noise, dsp_cfg)
    assert out_dsp.shape == (1024, 2) and np.all(np.isfinite(out_dsp))

    # Smart Auto-Ducking: when Mic is loud, Game/Desktop audio is automatically ducked!
    channels_cfg = [
        AudioChannelConfig(id="desk", name="Desktop Audio", channel_type="desktop", volume=1.0),
        AudioChannelConfig(id="mic", name="Microphone", channel_type="microphone", volume=1.0),
    ]
    mixer = AudioMixer(channels_cfg, sample_rate=48000, num_channels=2)
    mixer.auto_ducking_enabled = True
    mixer.auto_ducking_db = -14.0
    t = np.arange(1024, dtype=np.float32) / 48000.0
    desk_sig = np.column_stack([0.4 * np.sin(2 * np.pi * 440 * t), 0.4 * np.sin(2 * np.pi * 440 * t)]).astype(np.float32)
    loud_mic = np.column_stack([0.5 * np.sin(2 * np.pi * 220 * t), 0.5 * np.sin(2 * np.pi * 220 * t)]).astype(np.float32)
    silent_mic = np.zeros_like(desk_sig)

    # Without mic speech -> duck gain stays near 1.0
    mixer._states["desk"]._chunks.append(desk_sig)
    mixer._states["mic"]._chunks.append(silent_mic)
    mixer.mix_block(1024)
    assert mixer._duck_gain > 0.90

    # With loud mic speech -> duck gain drops sharply toward -14 dB (~0.20)
    for _ in range(12):
        mixer._states["desk"]._chunks.append(desk_sig)
        mixer._states["mic"]._chunks.append(loud_mic)
        mixer.mix_block(1024)
    assert mixer._duck_gain < 0.35


# ---------------------------------------------------------------------------
# 5. Stream Packs, Stinger Transitions, Input Overlay, Macros & .s1pack
# ---------------------------------------------------------------------------
def test_stream_packs_stingers_input_overlay_macros_and_s1pack(tmp_path: Path):
    # All 5 Stream Packs build 4 scenes cleanly
    assert len(STREAM_PACK_CATALOG) == 5
    for pid in STREAM_PACK_CATALOG:
        proj = StudioProject()
        pack_name = apply_stream_pack(proj, pid)
        assert pack_name == STREAM_PACK_CATALOG[pid]["name"]
        assert len(proj.scenes) == 4
        assert proj.active_program_scene_id == proj.scenes[1].id
        assert proj.active_preview_scene_id == proj.scenes[0].id

    # Stinger Transitions blend cleanly without shape/type issues
    a = np.full((180, 320, 3), 20, dtype=np.uint8)
    b = np.full((180, 320, 3), 210, dtype=np.uint8)
    for tt in (TransitionType.STINGER_KICK.value, TransitionType.STINGER_CYBER.value, TransitionType.STINGER_GOLD.value):
        mid = blend_transition(a, b, 0.5, tt)
        assert mid.shape == a.shape and mid.dtype == np.uint8
        assert not np.array_equal(mid, a) and not np.array_equal(mid, b)

    # Live Keyboard & Mouse Input Overlay highlights forced keys
    in_cfg = SourceConfig(name="WASD", source_type=SourceType.INPUT_OVERLAY.value, width=360, height=170)
    in_src = create_source_backend(in_cfg)
    assert isinstance(in_src, InputOverlaySource)
    idle_img = in_src.get_frame(360, 170)
    in_src._forced_keys = {"W", "D", "SPACE", "LMB"}
    active_img = in_src.get_frame(360, 170)
    assert idle_img is not None and active_img is not None
    assert not np.array_equal(idle_img, active_img)

    # Multi-Action Macro Engine executes chained steps in order
    ran: List[tuple] = []
    eng = MacroEngine(lambda act, par: ran.append((act, par)))
    macro = MacroConfig(
        name="Test Hype",
        steps=[
            MacroStep(action="play_sound", param="airhorn"),
            MacroStep(action="switch_scene", param="In-Game"),
            MacroStep(action="take_snapshot", param=""),
        ],
    )
    eng.run_macro(macro, blocking=True)
    assert ran == [("play_sound", "airhorn"), ("switch_scene", "In-Game"), ("take_snapshot", "")]

    # .s1pack Export strips private stream keys & restores project + plugins safely
    p = StudioProject()
    p.collection_name = "Saudi Kick Pro"
    p.stream.stream_key = "sk_super_secret_key_12345"
    p.vertical_dual.dual_stream_key = "tiktok_secret_999"
    pdir = tmp_path / "src_plugins"
    pdir.mkdir()
    (pdir / "hello.py").write_text("# sample plugin\n", encoding="utf-8")

    pack_file = str(tmp_path / "backup.s1pack")
    ok_exp, out_pack = export_studio_pack(p, pack_file, plugins_dir=str(pdir))
    assert ok_exp and os.path.isfile(out_pack)

    restore_plugins = tmp_path / "dst_plugins"
    restored, msg_imp = import_studio_pack(out_pack, plugins_dir=str(restore_plugins))
    assert restored is not None, msg_imp
    assert restored.collection_name == "Saudi Kick Pro"
    assert restored.stream.stream_key == ""
    assert restored.vertical_dual.dual_stream_key == ""
    assert (restore_plugins / "hello.py").is_file()


# ---------------------------------------------------------------------------
# 6. Clips Studio v2: Auto-Montage, TikTok Caption Burn-In & Thumbnail Exporter
# ---------------------------------------------------------------------------
def _make_sample_mp4(path: Path, color: str = "blue", freq: int = 440) -> str:
    ffmpeg = find_ffmpeg()
    assert ffmpeg, "FFmpeg required"
    cmd = [
        ffmpeg, "-y", "-v", "error",
        "-f", "lavfi", "-i", f"color=c={color}:s=640x360:d=1.2:r=24",
        "-f", "lavfi", "-i", f"sine=frequency={freq}:duration=1.2",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-shortest", str(path),
    ]
    subprocess.run(cmd, check=True)
    return str(path)


def test_clips_v2_montage_caption_and_thumbnail(tmp_path: Path):
    if not find_ffmpeg():
        pytest.skip("FFmpeg unavailable")
    c1 = _make_sample_mp4(tmp_path / "clip1.mp4", color="navy", freq=440)
    c2 = _make_sample_mp4(tmp_path / "clip2.mp4", color="darkgreen", freq=660)

    # 1) Auto-Montage stitches 2 clips cleanly
    montage_path = create_montage([c1, c2], out_path=str(tmp_path / "montage.mp4"), width=640, height=360, fps=24)
    assert os.path.isfile(montage_path) and os.path.getsize(montage_path) > 4000
    dur = probe_video_duration(montage_path)
    assert dur >= 2.0

    # 2) Bold TikTok/Shorts Caption Burn-In
    cap_path = burn_clip_caption(c1, "INSANE 1V5 CLUTCH!", out_path=str(tmp_path / "captioned.mp4"))
    assert os.path.isfile(cap_path) and os.path.getsize(cap_path) > 2000

    # 3) Crisp PNG Thumbnail with Title
    thumb_path = export_thumbnail_with_title(c1, timestamp_sec=0.3, title="WORLD RECORD!", out_path=str(tmp_path / "thumb.png"))
    assert os.path.isfile(thumb_path)
    img = cv2.imread(thumb_path)
    assert img is not None and img.shape == (360, 640, 3)


# ---------------------------------------------------------------------------
# 7. Bilingual EN/AR RTL, Game HUD Widget, PluginsHubPage & MainWindow v4 UI
# ---------------------------------------------------------------------------
def test_i18n_game_hud_plugins_page_and_mainwindow_v4(tmp_path: Path):
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QApplication

    from pyobs.ui.game_hud import GameHUDOverlay
    from pyobs.ui.main_window import MainWindow

    assert tr("nav_plugins", "en") == "Plugins & Packs"
    assert tr("nav_plugins", "ar") == "الإضافات والحزم"
    assert is_rtl("ar") is True
    assert is_rtl("en") is False

    app = QApplication.instance() or QApplication([])
    hud = GameHUDOverlay()
    hud.update_hud(
        "● LIVE 00:05:12 • 6000 kbps • STABLE",
        "#4ade80",
        False,
        [ChatMessage(platform="kick", user="Saud", text="Clean HUD!")],
    )
    assert "Clean HUD!" in hud.lbl_chat.text()
    hud.close()

    proj = StudioProject.create_default(str(tmp_path / "out"))
    win = MainWindow(project=proj, auto_start_engines=False)
    try:
        # Page 7 is PluginsHubPage
        assert win.pages.count() == 8
        win._switch_page(7)
        assert win.pages.currentIndex() == 7

        # Language switch EN -> AR RTL -> EN LTR
        win._apply_language("ar")
        assert win.layoutDirection() == Qt.LayoutDirection.RightToLeft
        win._apply_language("en")
        assert win.layoutDirection() == Qt.LayoutDirection.LeftToRight

        # Remote Deck v2 exposes macros, stream_health, chat_messages, dual 9:16, Game HUD
        state = win._build_remote_state()
        assert "macros" in state and len(state["macros"]) >= 3
        assert "stream_health" in state
        assert "chat_messages" in state
        assert "is_vertical_active" in state
        assert "game_hud_visible" in state

        # Quick overlay add & Stream Pack install via MainWindow work cleanly
        sc = win.project.get_scene(win.project.active_program_scene_id)
        assert sc is not None
        before_cnt = len(sc.sources)
        win._add_quick_overlay("chat")
        win._add_quick_overlay("input_overlay")
        assert len(sc.sources) == before_cnt + 2

        win._install_stream_pack("kick_acid")
        assert len(win.project.scenes) == 4
        assert win.project.transition.transition_type == TransitionType.STINGER_KICK.value

        # Slow UI tick runs cleanly on page 7
        win._cpu_tick = 11
        win._on_ui_tick()
    finally:
        win.close()
        app.processEvents()
