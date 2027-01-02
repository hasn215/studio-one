"""Comprehensive tests for Studio One v3.7.0 streaming stability, strict CBR, YUV420p pipe, optimizer, and UI."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import time
from pathlib import Path

import numpy as np
import pytest

from pyobs.core.audio import AudioMixer
from pyobs.core.compositor import SceneCompositor
from pyobs.core.output import (
    FFmpegOutputPipeline,
    OutputManager,
    _build_video_encoder_args,
    _parse_ffmpeg_bitrate_kbps,
    _parse_ffmpeg_speed,
    find_ffmpeg,
)
from pyobs.core.stream_optimizer import (
    STREAM_PRESETS,
    TWITCH_INGEST_SERVERS,
    advise_bitrate,
    apply_stream_preset,
    ping_ingest_servers,
    recommend_stream_settings,
)
from pyobs.models import (
    AudioSettings,
    StreamSettings,
    StudioProject,
    VideoSettings,
    sanitize_stream_key,
)


def test_strict_cbr_encoder_flags_across_all_codecs() -> None:
    """Verify strict CBR, locked 2s keyframes, and tight VBV buffer for software & GPU encoders."""
    x264 = _build_video_encoder_args("stream", "libx264", "veryfast", 4500, None, 120, "cbr", True, 2)
    assert "-profile:v" in x264 and "high" in x264
    assert "-sc_threshold" in x264 and "0" in x264
    assert "-force_key_frames" in x264 and "expr:gte(t,n_forced*2)" in x264
    assert "-bufsize" in x264 and x264[x264.index("-bufsize") + 1] == "4500k"
    assert "-x264-params" in x264
    x264_p = x264[x264.index("-x264-params") + 1]
    assert "nal-hrd=cbr" in x264_p
    assert "force-cfr=1" in x264_p
    assert "keyint=120" in x264_p
    assert "min-keyint=120" in x264_p
    assert "scenecut=0" in x264_p
    assert "-tune" in x264 and "zerolatency" in x264

    nvenc = _build_video_encoder_args("stream", "h264_nvenc", "veryfast", 6000, None, 120, "cbr", True, 2)
    assert "-rc" in nvenc and "cbr" in nvenc
    assert "-cbr" in nvenc and "true" in nvenc
    assert "-strict_gop" in nvenc and "-forced-idr" in nvenc and "-no-scenecut" in nvenc
    assert "-zerolatency" in nvenc and nvenc[nvenc.index("-bufsize") + 1] == "6000k"

    amf = _build_video_encoder_args("stream", "h264_amf", "veryfast", 6000, None, 120, "cbr", True, 2)
    assert "-rc" in amf and "cbr" in amf
    assert "-filler_data" in amf and "-enforce_hrd" in amf

    qsv = _build_video_encoder_args("stream", "h264_qsv", "veryfast", 6000, None, 120, "cbr", True, 2)
    assert "-strict_gop" in qsv and "-look_ahead" in qsv

    vt = _build_video_encoder_args("stream", "h264_videotoolbox", "veryfast", 6000, None, 120, "cbr", True, 2)
    assert "-realtime" in vt and vt[vt.index("-bufsize") + 1] == "6000k"


def test_rtmp_ffmpeg_cmd_uses_yuv420p_tcp_nodelay_and_flvflags() -> None:
    pipe = FFmpegOutputPipeline(
        mode="stream",
        target="rtmp://fra05.contribute.live-video.net/app/live_test_key",
        width=1280,
        height=720,
        fps=60,
        sample_rate=48000,
        audio_channels=2,
        video_codec="libx264",
        preset="veryfast",
        video_bitrate_kbps=4500,
        audio_bitrate_kbps=160,
        keyframe_interval_sec=2,
        rate_control="cbr",
        low_latency=True,
    )
    cmd = pipe._build_ffmpeg_cmd("ffmpeg", ["pipe:5"])
    assert "-pixel_format" in cmd and cmd[cmd.index("-pixel_format") + 1] == "yuv420p"
    assert "-tcp_nodelay" in cmd and cmd[cmd.index("-tcp_nodelay") + 1] == "1"
    assert "-rtmp_buffer" in cmd and cmd[cmd.index("-rtmp_buffer") + 1] == "1000"
    assert "-flvflags" in cmd and cmd[cmd.index("-flvflags") + 1] == "no_duration_filesize"
    assert "-fflags" in cmd and "+nobuffer+flush_packets" in cmd
    assert "-progress" in cmd and cmd[cmd.index("-progress") + 1] == "pipe:1"


def test_stream_key_sanitization_and_bandwidth_test_url() -> None:
    assert sanitize_stream_key("  live_12345_secret \r\n ") == "live_12345_secret"
    assert sanitize_stream_key("rtmp://live.twitch.tv/app/live_999_key", "rtmp://live.twitch.tv/app") == "live_999_key"
    assert sanitize_stream_key("rtmps://a.rtmps.youtube.com/live2/abcd-efgh") == "abcd-efgh"

    st = StreamSettings(
        service="Twitch",
        server_url="rtmp://fra05.contribute.live-video.net/app/",
        stream_key=" live_123_abc \n",
        bandwidth_test_mode=True,
    )
    assert st.full_rtmp_url() == "rtmp://fra05.contribute.live-video.net/app/live_123_abc?bandwidthtest=true"

    st.bandwidth_test_mode = False
    assert st.full_rtmp_url() == "rtmp://fra05.contribute.live-video.net/app/live_123_abc"

    # Backward-compatible roundtrip serialization
    d = st.to_dict()
    st2 = StreamSettings.from_dict(d)
    assert st2.stream_profile == st.stream_profile
    assert st2.rate_control == "cbr"
    assert st2.auto_reconnect is True
    assert st2.low_latency is True


def test_stream_resolution_and_fps_auto_cap_protects_twitch() -> None:
    # 4K 144 FPS recording must NOT push 4K 144 FPS straight into Twitch RTMP!
    vid_4k144 = VideoSettings(output_width=3840, output_height=2160, fps=144)
    st_twitch = StreamSettings(service="Twitch", stream_width=0, stream_height=0, stream_fps=0)
    assert st_twitch.resolved_resolution_fps(vid_4k144) == (1920, 1080, 60)

    # YouTube allows up to 1440p60 when auto-capped
    st_yt = StreamSettings(service="YouTube - RTMPS", stream_width=0, stream_height=0, stream_fps=0)
    assert st_yt.resolved_resolution_fps(vid_4k144) == (2560, 1440, 60)

    # Explicit 720p60 stream overrides 4K recording cleanly
    st_720 = StreamSettings(service="Twitch", stream_width=1280, stream_height=720, stream_fps=60)
    assert st_720.resolved_resolution_fps(vid_4k144) == (1280, 720, 60)


def test_stream_optimizer_recommendations_advisor_and_local_ping() -> None:
    rec_low = recommend_stream_settings(2.5, "Twitch")
    assert rec_low.width == 854 and rec_low.fps == 30 and rec_low.video_bitrate_kbps <= 2200

    rec_mid = recommend_stream_settings(5.0, "Twitch")
    assert rec_mid.width == 1280 and rec_mid.fps == 30 and 2500 <= rec_mid.video_bitrate_kbps <= 3500

    rec_good = recommend_stream_settings(7.5, "Twitch")
    assert rec_good.width == 1280 and rec_good.fps == 60 and 4000 <= rec_good.video_bitrate_kbps <= 4500

    rec_pro = recommend_stream_settings(15.0, "Twitch")
    assert rec_pro.video_bitrate_kbps == 6000 and rec_pro.fps == 60

    rec_yt = recommend_stream_settings(30.0, "YouTube - RTMPS")
    assert rec_yt.width == 2560 and rec_yt.height == 1440 and rec_yt.video_bitrate_kbps == 16000

    rec_kick = recommend_stream_settings(15.0, "Kick")
    assert rec_kick.video_bitrate_kbps == 8000

    # Bitrate advisor checks
    sev, _ = advise_bitrate(7500, 1920, 1080, 60, "Twitch", 2, "cbr")
    assert sev == "danger"
    sev2, _ = advise_bitrate(4500, 1280, 720, 60, "Twitch", 4, "cbr")
    assert sev2 == "warn"
    sev3, _ = advise_bitrate(4500, 1280, 720, 60, "Twitch", 2, "vbr")
    assert sev3 == "warn"
    sev4, _ = advise_bitrate(4500, 1280, 720, 60, "Twitch", 2, "cbr")
    assert sev4 == "ok"

    # Preset application
    st = StreamSettings()
    assert apply_stream_preset(st, "twitch_936p60") is True
    assert st.stream_width == 1664 and st.stream_height == 936 and st.video_bitrate_kbps == 6000
    assert len(TWITCH_INGEST_SERVERS) >= 10
    assert len(STREAM_PRESETS) >= 7

    # Local TCP socket ping test (verifies ping_ingest_servers without needing internet)
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    port = srv.getsockname()[1]
    srv.listen(2)
    try:
        res = ping_ingest_servers(
            [
                ("Local Fast", f"rtmp://127.0.0.1:{port}/app"),
                ("Unreachable", "rtmp://127.0.0.1:1/app"),
            ],
            timeout=0.4,
        )
        assert res[0].name == "Local Fast" and res[0].reachable is True
        assert res[0].ping_ms is not None and res[0].ping_ms < 200.0
    finally:
        srv.close()


def test_ffmpeg_progress_telemetry_and_live_flv_cbr_stream(tmp_path: Path) -> None:
    if not find_ffmpeg():
        pytest.skip("FFmpeg not installed")

    assert _parse_ffmpeg_bitrate_kbps("4512.5kbits/s") == pytest.approx(4512.5)
    assert _parse_ffmpeg_bitrate_kbps("4.5Mbits/s") == pytest.approx(4500.0)
    assert _parse_ffmpeg_bitrate_kbps("N/A") is None
    assert _parse_ffmpeg_speed("1.00x") == pytest.approx(1.0)

    # Real end-to-end CBR FLV stream output to local file with seeded initial frame & audio
    out_flv = tmp_path / "live_cbr_test.flv"
    init_frame = np.full((360, 640, 3), (80, 140, 220), dtype=np.uint8)
    pipe = FFmpegOutputPipeline(
        mode="stream",
        target=str(out_flv),
        width=640,
        height=360,
        fps=30,
        sample_rate=48000,
        audio_channels=2,
        video_codec="libx264",
        preset="ultrafast",
        video_bitrate_kbps=1500,
        audio_bitrate_kbps=128,
        keyframe_interval_sec=2,
        rate_control="cbr",
        low_latency=True,
        initial_frame=init_frame,
    )
    pipe.start()
    try:
        # Push PCM audio chunks + updated frames for ~1.1s
        pcm = np.zeros(1024 * 2, dtype=np.int16).tobytes()
        for i in range(45):
            pipe.push_audio_pcm(pcm)
            if i % 10 == 0:
                frame = np.full((360, 640, 3), ((i * 7) % 255, 120, 200), dtype=np.uint8)
                pipe.push_video_frame(frame)
            time.sleep(0.022)
    finally:
        rc = pipe.stop()

    assert rc == 0, f"FFmpeg CBR FLV failed: {pipe.last_error}"
    assert pipe.frames_written >= 15
    assert out_flv.is_file() and out_flv.stat().st_size > 10_000

    # Verify with ffprobe that both H.264 yuv420p video and AAC 48kHz stereo audio exist
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(out_flv)],
        capture_output=True,
        text=True,
        check=True,
    )
    streams = json.loads(probe.stdout)["streams"]
    v_streams = [s for s in streams if s["codec_type"] == "video"]
    a_streams = [s for s in streams if s["codec_type"] == "audio"]
    assert len(v_streams) == 1 and v_streams[0]["codec_name"] == "h264"
    assert v_streams[0]["pix_fmt"] == "yuv420p"
    assert len(a_streams) == 1 and a_streams[0]["codec_name"] == "aac"

    # Verify progress health logic
    pipe._start_time = time.perf_counter() - 10.0
    pipe.frames_written = 300
    pipe.dropped_frames = 0
    pipe._consume_progress_line("bitrate=1620.0kbits/s")
    pipe._consume_progress_line("fps=30.0")
    pipe._consume_progress_line("speed=1.00x")
    pipe._consume_progress_line("progress=continue")
    assert pipe.stream_health == "EXCELLENT"

    pipe._consume_progress_line("speed=0.65x")
    pipe._consume_progress_line("progress=continue")
    assert pipe.stream_health == "UNSTABLE"


def test_output_manager_auto_reconnect_and_clean_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    proj = StudioProject.create_default()
    comp = SceneCompositor(proj)
    mixer = AudioMixer(proj.audio_channels)
    mgr = OutputManager(comp, mixer)

    launches = []

    class _FakePipeline:
        def __init__(self, target: str):
            self.target = target
            self.running = True
            self.last_error = ""
            self.dropped_frames = 0
            self.elapsed_seconds = 5.0
            self.stream_health = "EXCELLENT"
            self.live_bitrate_kbps = 4500.0
            self.video_bitrate_kbps = 4500
            self.live_fps = 60.0
            self.fps = 60
            self.live_speed = 1.0
            self.video_codec = "libx264"
            self.width = 1280
            self.height = 720

        @property
        def is_running(self) -> bool:
            return self.running

        def push_video_frame(self, *_args, **_kwargs) -> None:
            pass

        def push_audio_pcm(self, *_args, **_kwargs) -> None:
            pass

        def stop(self, timeout: float = 8.0) -> int:
            self.running = False
            return 0

    def _fake_launch(video, stream, audio):
        p = _FakePipeline("rtmp://live.twitch.tv/app/live_test")
        launches.append(p)
        mgr._streamers = [p]
        return [p.target]

    monkeypatch.setattr(mgr, "_launch_stream_pipelines", _fake_launch)

    st = StreamSettings(
        service="Twitch",
        server_url="rtmp://live.twitch.tv/app",
        stream_key="live_test",
        auto_reconnect=True,
        reconnect_delay_sec=1,
        max_reconnects=3,
    )
    mgr.start_streaming(VideoSettings(), st, AudioSettings())
    assert len(launches) == 1
    assert mgr.is_streaming is True
    assert mgr.get_stream_telemetry()["health"] == "EXCELLENT"

    # Simulate unexpected network drop
    launches[0].running = False
    launches[0].last_error = "Broken pipe"
    msg = mgr.check_errors()
    assert msg and "auto-reconnecting" in msg.lower()
    assert mgr.get_stream_telemetry()["health"] == "RECONNECTING"

    # Wait ~1.4s for auto-reconnect worker to relaunch
    deadline = time.perf_counter() + 2.5
    while len(launches) < 2 and time.perf_counter() < deadline:
        time.sleep(0.05)
    assert len(launches) == 2
    assert mgr.is_streaming is True

    # Clean stop cancels reconnect and tears down
    mgr.stop_streaming()
    assert mgr.is_streaming is False
    assert mgr.get_stream_telemetry()["health"] == "OFFLINE"


def test_stream_settings_ui_presets_advisor_and_persistence() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication
    from pyobs.ui.dialogs import SettingsDialog

    app = QApplication.instance() or QApplication(["studio-one-test"])
    proj = StudioProject.create_default()
    dlg = SettingsDialog(proj)

    # Select Twitch 936p60 preset via dropdown
    pi = dlg.stream_profile_combo.findData("twitch_936p60")
    assert pi >= 0
    dlg.stream_profile_combo.setCurrentIndex(pi)
    assert dlg.stream_vbr.value() == 6000
    assert dlg.stream_res_combo.currentData() == "1664x936"
    assert dlg.stream_fps_combo.currentData() == 60
    assert "Optimal CBR" in dlg.stream_advisor_lbl.text()

    # Over-bitrate triggers danger warning in advisor
    dlg.stream_vbr.setValue(9500)
    assert "exceeds Twitch" in dlg.stream_advisor_lbl.text()

    # Clean valid key + save
    dlg.stream_vbr.setValue(4500)
    dlg.stream_key.setText("  live_my_stream_key \n")
    dlg.stream_bw_test_cb.setChecked(True)
    dlg._apply_and_accept()

    assert proj.stream.stream_key == "live_my_stream_key"
    assert proj.stream.video_bitrate_kbps == 4500
    assert proj.stream.bandwidth_test_mode is True
    assert proj.stream.rate_control == "cbr"
    assert proj.stream.auto_reconnect is True
    assert proj.stream.low_latency is True
    dlg.deleteLater()
    app.processEvents()
