"""Dual-Canvas Simultaneous 16:9 + Vertical 9:16 Recording & Live Streaming Engine."""

from __future__ import annotations

import os
import threading
from datetime import datetime
from typing import Optional

import cv2
import numpy as np

from pyobs.core.audio import AudioMixer
from pyobs.core.compositor import SceneCompositor
from pyobs.core.output import FFmpegOutputPipeline, detect_best_encoder
from pyobs.models import (
    AudioSettings,
    RecordingSettings,
    VerticalDualSettings,
    VideoSettings,
    normalize_server_url,
    sanitize_stream_key,
)


def compose_vertical_frame(
    frame_16x9_bgr: np.ndarray,
    layout: str = "split_cam",
    target_w: int = 1080,
    target_h: int = 1920,
) -> np.ndarray:
    """Transform a 16:9 program BGR frame into a crisp 9:16 vertical frame in < 2.5 ms."""
    tw = max(180, int(target_w) - (int(target_w) % 2))
    th = max(320, int(target_h) - (int(target_h) % 2))
    sh, sw = frame_16x9_bgr.shape[:2]

    if layout == "blur_fill":
        # Fast blurred full-bleed background (tiny downscale blur -> upscale)
        small = cv2.resize(frame_16x9_bgr, (90, 160), interpolation=cv2.INTER_AREA)
        blurred = cv2.GaussianBlur(small, (21, 21), 0)
        canvas = cv2.resize(blurred, (tw, th), interpolation=cv2.INTER_LINEAR)
        canvas = cv2.convertScaleAbs(canvas, alpha=0.52)

        fit_h = max(2, int(round(tw * (sh / float(max(1, sw))))))
        fit_h = min(th, fit_h)
        fg = cv2.resize(frame_16x9_bgr, (tw, fit_h), interpolation=cv2.INTER_LINEAR)
        y0 = (th - fit_h) // 2
        canvas[y0 : y0 + fit_h, :] = fg
        return canvas

    # Default "split_cam": Top 34% facecam/top-right PiP crop + Bottom 66% center-cropped gameplay
    top_h = int(round(th * 0.34))
    bot_h = th - top_h
    canvas = np.empty((th, tw, 3), dtype=np.uint8)

    # Top panel: crop upper-right camera region (common streamer PiP spot) cleanly scaled to fill top_h
    cam_x0 = int(sw * 0.62)
    cam_y1 = max(2, int(sh * 0.48))
    cam_crop = frame_16x9_bgr[:cam_y1, cam_x0:] if (sw - cam_x0) > 64 else frame_16x9_bgr
    canvas[:top_h, :] = cv2.resize(cam_crop, (tw, top_h), interpolation=cv2.INTER_LINEAR)

    # Bottom panel: center-crop 16:9 gameplay to match (tw / bot_h) aspect ratio without stretching
    want_ar = tw / float(max(1, bot_h))
    crop_w = min(sw, max(64, int(round(sh * want_ar))))
    cx0 = (sw - crop_w) // 2
    game_crop = frame_16x9_bgr[:, cx0 : cx0 + crop_w]
    canvas[top_h:, :] = cv2.resize(game_crop, (tw, bot_h), interpolation=cv2.INTER_LINEAR)

    # Crisp Kick-green divider accent line between cam & gameplay
    cv2.line(canvas, (0, top_h), (tw, top_h), (24, 252, 83), 4)
    return canvas


class DualVerticalOutput:
    """Runs simultaneous 9:16 vertical recording and/or vertical RTMP live streaming alongside 16:9."""

    def __init__(self, compositor: SceneCompositor, mixer: AudioMixer):
        self.compositor = compositor
        self.mixer = mixer
        self._lock = threading.RLock()
        self._rec_pipe: Optional[FFmpegOutputPipeline] = None
        self._stream_pipe: Optional[FFmpegOutputPipeline] = None
        self._layout: str = "split_cam"
        self.last_vertical_path: str = ""
        self._cb_registered: bool = False

    def _on_program_frame(self, frame_bgr: np.ndarray, ts: float = 0.0) -> None:
        rec = self._rec_pipe
        st = self._stream_pipe
        if rec is None and st is None:
            return
        vert = compose_vertical_frame(frame_bgr, layout=self._layout, target_w=1080, target_h=1920)
        if rec is not None and rec.is_running:
            rec.push_video_frame(vert, ts)
        if st is not None and st.is_running:
            st.push_video_frame(vert, ts)

    def _ensure_callback(self) -> None:
        if not self._cb_registered:
            self.compositor.add_program_callback(self._on_program_frame)
            self._cb_registered = True

    def _maybe_remove_callback(self) -> None:
        if self._rec_pipe is None and self._stream_pipe is None and self._cb_registered:
            self.compositor.remove_program_callback(self._on_program_frame)
            self._cb_registered = False

    def start_vertical_recording(
        self,
        video: VideoSettings,
        rec: RecordingSettings,
        audio: AudioSettings,
        vcfg: VerticalDualSettings,
        explicit_path: Optional[str] = None,
    ) -> str:
        with self._lock:
            if self._rec_pipe is not None and self._rec_pipe.is_running:
                return self.last_vertical_path
            self._layout = vcfg.layout or "split_cam"
            if explicit_path:
                out_path = explicit_path
            else:
                out_dir = rec.output_dir or os.path.join(os.path.expanduser("~"), "Videos", "Studio One")
                os.makedirs(out_dir, exist_ok=True)
                stem = datetime.now().strftime("vertical_9x16_%Y-%m-%d_%H-%M-%S")
                out_path = os.path.join(out_dir, f"{stem}.mp4")

            codec = detect_best_encoder(prefer_hevc=False)
            fps = min(60, max(24, int(video.fps)))
            prog, _ = self.compositor.get_latest_frames()
            init_v = compose_vertical_frame(prog, layout=self._layout) if prog is not None else None
            pipe = FFmpegOutputPipeline(
                mode="record",
                target=out_path,
                width=1080,
                height=1920,
                fps=fps,
                sample_rate=audio.sample_rate,
                audio_channels=audio.channels,
                video_codec=codec,
                preset=rec.preset or "veryfast",
                video_bitrate_kbps=max(3000, int(vcfg.bitrate_kbps)),
                audio_bitrate_kbps=160,
                container="mp4",
                crf=20,
                initial_frame=init_v,
            )
            pipe.start()
            self._rec_pipe = pipe
            self.last_vertical_path = out_path
            self._ensure_callback()
            self.mixer.add_pcm_callback(pipe.push_audio_pcm)
            return out_path

    def stop_vertical_recording(self) -> str:
        with self._lock:
            pipe = self._rec_pipe
            self._rec_pipe = None
            self._maybe_remove_callback()
        if pipe is not None:
            self.mixer.remove_pcm_callback(pipe.push_audio_pcm)
            pipe.stop()
        return self.last_vertical_path

    def start_vertical_stream(
        self,
        video: VideoSettings,
        audio: AudioSettings,
        vcfg: VerticalDualSettings,
    ) -> str:
        with self._lock:
            if self._stream_pipe is not None and self._stream_pipe.is_running:
                return self._stream_pipe.target
            base = normalize_server_url(vcfg.dual_stream_url)
            key = sanitize_stream_key(vcfg.dual_stream_key, base)
            if not base or not base.startswith(("rtmp://", "rtmps://")):
                raise ValueError("Enter a valid Vertical 9:16 RTMP/RTMPS URL (TikTok / YouTube Shorts) first.")
            target = f"{base}/{key}" if key else base
            self._layout = vcfg.layout or "split_cam"
            codec = detect_best_encoder(prefer_hevc=False)
            fps = min(60, max(24, int(video.fps)))
            prog, _ = self.compositor.get_latest_frames()
            init_v = compose_vertical_frame(prog, layout=self._layout) if prog is not None else None
            pipe = FFmpegOutputPipeline(
                mode="stream",
                target=target,
                width=1080,
                height=1920,
                fps=fps,
                sample_rate=audio.sample_rate,
                audio_channels=audio.channels,
                video_codec=codec,
                preset="veryfast",
                video_bitrate_kbps=max(2500, int(vcfg.bitrate_kbps)),
                audio_bitrate_kbps=160,
                keyframe_interval_sec=2,
                rate_control="cbr",
                low_latency=True,
                initial_frame=init_v,
            )
            pipe.start()
            self._stream_pipe = pipe
            self._ensure_callback()
            self.mixer.add_pcm_callback(pipe.push_audio_pcm)
            return target

    def stop_vertical_stream(self) -> None:
        with self._lock:
            pipe = self._stream_pipe
            self._stream_pipe = None
            self._maybe_remove_callback()
        if pipe is not None:
            self.mixer.remove_pcm_callback(pipe.push_audio_pcm)
            pipe.stop()

    @property
    def is_recording(self) -> bool:
        return self._rec_pipe is not None and self._rec_pipe.is_running

    @property
    def is_streaming(self) -> bool:
        return self._stream_pipe is not None and self._stream_pipe.is_running

    def shutdown(self) -> None:
        self.stop_vertical_stream()
        self.stop_vertical_recording()
