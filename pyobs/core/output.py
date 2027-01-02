"""FFmpeg recording (CRF + sharp profile) and Multi-RTMP live streaming engine."""

from __future__ import annotations

import os
import queue
import shutil
import socket
import subprocess
import sys
import threading
import time
from collections import deque
from datetime import datetime
from typing import Deque, List, Optional

import cv2
import numpy as np

from pyobs.core.audio import AudioMixer
from pyobs.core.compositor import SceneCompositor
from pyobs.models import AudioSettings, RecordingSettings, StreamSettings, VideoSettings


def find_ffmpeg() -> Optional[str]:
    """Locate ffmpeg, preferring a bundled binary in standalone PyInstaller builds."""
    exe_name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    candidates: List[str] = []

    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(os.path.join(meipass, exe_name))
        candidates.append(os.path.join(meipass, "bin", exe_name))

    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        candidates.append(os.path.join(exe_dir, exe_name))
        candidates.append(os.path.join(exe_dir, "bin", exe_name))

    for path in candidates:
        if os.path.isfile(path):
            return path

    return shutil.which("ffmpeg")


def _no_window_kwargs() -> dict:
    """Prevent flashing black cmd.exe windows on Windows when spawning FFmpeg from a GUI app."""
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {}


_HW_ENCODER_CACHE: dict[bool, str] = {}


def detect_best_encoder(prefer_hevc: bool = False) -> str:
    """Probe FFmpeg for a working GPU encoder (NVENC/QSV/AMF/VideoToolbox), falling back to libx264/libx265."""
    cached = _HW_ENCODER_CACHE.get(prefer_hevc)
    if cached is not None:
        return cached

    fallback = "libx265" if prefer_hevc else "libx264"
    ffmpeg_bin = find_ffmpeg()
    if not ffmpeg_bin:
        _HW_ENCODER_CACHE[prefer_hevc] = fallback
        return fallback

    candidates = (
        ["hevc_nvenc", "hevc_videotoolbox", "hevc_qsv", "hevc_amf"]
        if prefer_hevc
        else ["h264_nvenc", "h264_videotoolbox", "h264_qsv", "h264_amf"]
    )
    try:
        enc_list = subprocess.run(
            [ffmpeg_bin, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            **_no_window_kwargs(),
        )
        available_txt = (enc_list.stdout or "") + (enc_list.stderr or "")
    except Exception:
        _HW_ENCODER_CACHE[prefer_hevc] = fallback
        return fallback

    for enc in candidates:
        if enc not in available_txt:
            continue
        # 1-frame smoke test ensures actual GPU hardware & driver exist (not just compiled into FFmpeg)
        try:
            probe = subprocess.run(
                [
                    ffmpeg_bin, "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.05",
                    "-frames:v", "1", "-c:v", enc, "-f", "null", "-",
                ],
                capture_output=True,
                timeout=4,
                **_no_window_kwargs(),
            )
            if probe.returncode == 0:
                _HW_ENCODER_CACHE[prefer_hevc] = enc
                return enc
        except Exception:
            continue

    _HW_ENCODER_CACHE[prefer_hevc] = fallback
    return fallback


def _sanitize_filename(name: str) -> str:
    """Strip Windows-illegal filename characters."""
    cleaned = "".join("_" if c in '<>:"/\\|?*' else c for c in name).strip().strip(".")
    return cleaned or "recording"


def _build_video_encoder_args(
    mode: str,
    codec: str,
    preset: str,
    bitrate_kbps: int,
    crf: Optional[int],
    gop: int,
    rate_control: str = "cbr",
    low_latency: bool = True,
    keyframe_interval_sec: int = 2,
) -> List[str]:
    """Return encoder-specific FFmpeg video flags for software and GPU hardware encoders.

    In ``stream`` mode, enforces strict CBR (with filler NAL units where supported),
    locked 2-second keyframe cadence (no scene-cut drift), and tight VBV bufsize so
    Twitch / YouTube / Kick ingest monitors stay rock-solid GREEN instead of UNSTABLE.
    """
    is_stream = mode == "stream"
    use_cbr = is_stream and (rate_control or "cbr").lower() == "cbr"
    buf_kbps = bitrate_kbps if use_cbr else bitrate_kbps * 2
    kf_sec = max(1, int(keyframe_interval_sec))

    args = ["-c:v", codec, "-pix_fmt", "yuv420p", "-g", str(gop)]
    if is_stream:
        args += [
            "-keyint_min", str(gop),
            "-sc_threshold", "0",
            "-force_key_frames", f"expr:gte(t,n_forced*{kf_sec})",
        ]
        if low_latency:
            # Zero B-frames keeps Kick (Amazon IVS) & Twitch low-latency players stutter-free
            args += ["-bf", "0"]

    h264_profile = "main" if is_stream else "high"

    if codec in ("h264_nvenc", "hevc_nvenc"):
        if codec == "h264_nvenc":
            args += ["-profile:v", h264_profile]
        args += ["-preset", "p4", "-tune", "ll" if (is_stream and low_latency) else "hq"]
        if mode == "record" and crf is not None:
            args += [
                "-rc", "vbr", "-cq", str(max(12, min(32, int(crf)))),
                "-b:v", "0", "-maxrate", f"{bitrate_kbps}k", "-bufsize", f"{bitrate_kbps * 2}k",
            ]
        else:
            args += [
                "-rc", "cbr" if use_cbr else "vbr",
                "-b:v", f"{bitrate_kbps}k",
                "-maxrate", f"{bitrate_kbps}k",
                "-bufsize", f"{buf_kbps}k",
            ]
            if is_stream:
                args += ["-strict_gop", "1", "-forced-idr", "1", "-no-scenecut", "1", "-rc-lookahead", "0"]
                if use_cbr:
                    args += ["-cbr", "true"]
                if low_latency:
                    args += ["-zerolatency", "1"]
        return args

    if codec in ("h264_amf", "hevc_amf"):
        if codec == "h264_amf":
            args += ["-profile:v", h264_profile]
        args += ["-quality", "speed" if is_stream else "balanced"]
        if use_cbr:
            args += ["-rc", "cbr", "-filler_data", "true", "-enforce_hrd", "true"]
        args += ["-b:v", f"{bitrate_kbps}k", "-maxrate", f"{bitrate_kbps}k", "-bufsize", f"{buf_kbps}k"]
        return args

    if codec in ("h264_qsv", "hevc_qsv"):
        if codec == "h264_qsv":
            args += ["-profile:v", h264_profile]
        args += ["-preset", "veryfast"]
        if is_stream:
            args += ["-strict_gop", "1", "-look_ahead", "0"]
        args += ["-b:v", f"{bitrate_kbps}k", "-maxrate", f"{bitrate_kbps}k", "-bufsize", f"{buf_kbps}k"]
        return args

    if codec in ("h264_videotoolbox", "hevc_videotoolbox"):
        if codec == "h264_videotoolbox":
            args += ["-profile:v", h264_profile]
        args += ["-realtime", "true", "-b:v", f"{bitrate_kbps}k", "-maxrate", f"{bitrate_kbps}k", "-bufsize", f"{buf_kbps}k"]
        return args

    # Software x264 / x265
    if codec == "libx264":
        args += ["-profile:v", h264_profile]
    args += ["-preset", preset]
    if mode == "record" and crf is not None and codec in ("libx264", "libx265"):
        args += [
            "-crf", str(max(10, min(32, int(crf)))),
            "-maxrate", f"{bitrate_kbps}k",
            "-bufsize", f"{bitrate_kbps * 2}k",
        ]
    else:
        args += [
            "-b:v", f"{bitrate_kbps}k",
            "-maxrate", f"{bitrate_kbps}k",
            "-bufsize", f"{buf_kbps}k",
        ]
    if is_stream and codec == "libx264":
        if low_latency:
            args += ["-tune", "zerolatency"]
        x264_opts = [f"keyint={gop}", f"min-keyint={gop}", "scenecut=0", "force-cfr=1"]
        if use_cbr:
            x264_opts.insert(0, "nal-hrd=cbr")
        args += ["-x264-params", ":".join(x264_opts)]
    return args


def _parse_ffmpeg_bitrate_kbps(raw: str) -> Optional[float]:
    """Parse FFmpeg progress bitrate strings like '4512.3kbits/s' or '4.5Mbits/s'."""
    txt = (raw or "").strip()
    if not txt or txt.upper() == "N/A":
        return None
    low = txt.lower()
    try:
        if low.endswith("kbits/s"):
            return max(0.0, float(low[:-7].strip()))
        if low.endswith("mbits/s"):
            return max(0.0, float(low[:-7].strip()) * 1000.0)
        if low.endswith("bits/s"):
            return max(0.0, float(low[:-6].strip()) / 1000.0)
        return max(0.0, float(low))
    except ValueError:
        return None


def _parse_ffmpeg_speed(raw: str) -> Optional[float]:
    """Parse FFmpeg progress speed strings like '1.00x'."""
    txt = (raw or "").strip().rstrip("xX").strip()
    if not txt or txt.upper() == "N/A":
        return None
    try:
        return max(0.0, float(txt))
    except ValueError:
        return None


class FFmpegOutputPipeline:
    """Feeds SIMD-converted YUV420p video (50% less pipe traffic) + s16le stereo PCM audio into FFmpeg."""

    def __init__(
        self,
        mode: str,  # "record" | "stream"
        target: str,
        width: int,
        height: int,
        fps: int,
        sample_rate: int,
        audio_channels: int,
        video_codec: str,
        preset: str,
        video_bitrate_kbps: int,
        audio_bitrate_kbps: int,
        container: str = "mp4",
        keyframe_interval_sec: int = 2,
        crf: Optional[int] = None,
        realtime_pace: bool = True,
        audio_track_titles: Optional[List[str]] = None,
        rate_control: str = "cbr",
        low_latency: bool = True,
        initial_frame: Optional[np.ndarray] = None,
    ):
        self.mode = mode
        self.target = target
        self.width = max(16, int(width) - (int(width) % 2))
        self.height = max(16, int(height) - (int(height) % 2))
        self.fps = max(5, int(fps))
        self.sample_rate = int(sample_rate)
        self.audio_channels = int(audio_channels)
        self.video_codec = video_codec
        self.preset = preset
        self.video_bitrate_kbps = int(video_bitrate_kbps)
        self.audio_bitrate_kbps = int(audio_bitrate_kbps)
        self.container = container
        self.keyframe_interval_sec = max(1, int(keyframe_interval_sec))
        self.crf = crf
        self.realtime_pace = bool(realtime_pace)
        self.audio_track_titles: List[str] = list(audio_track_titles) if audio_track_titles else ["Full Mix"]
        self.rate_control = (rate_control or "cbr").lower()
        self.low_latency = bool(low_latency)
        self._initial_frame = initial_frame

        self._proc: Optional[subprocess.Popen] = None
        self._video_queue: queue.Queue[Optional[np.ndarray]] = queue.Queue(maxsize=60)
        self._audio_queues: List[queue.Queue[Optional[bytes]]] = [
            queue.Queue(maxsize=160) for _ in self.audio_track_titles
        ]
        self._audio_queue = self._audio_queues[0]
        self._latest_frame_lock = threading.Lock()
        self._latest_frame_arr: Optional[np.ndarray] = None
        self._stop_video_event = threading.Event()
        self._video_thread: Optional[threading.Thread] = None
        self._audio_threads: List[threading.Thread] = []
        self._stderr_thread: Optional[threading.Thread] = None
        self._progress_thread: Optional[threading.Thread] = None
        self._stderr_tail: Deque[str] = deque(maxlen=25)

        self._audio_r_fds: List[Optional[int]] = [None] * len(self.audio_track_titles)
        self._audio_w_fds: List[Optional[int]] = [None] * len(self.audio_track_titles)
        self._audio_tcp_servers: List[Optional[socket.socket]] = [None] * len(self.audio_track_titles)
        self._audio_tcp_conns: List[Optional[socket.socket]] = [None] * len(self.audio_track_titles)

        self._running = False
        self._paused = False
        self._start_time: float = 0.0
        self._paused_accum: float = 0.0
        self._pause_started: float = 0.0
        self.frames_written: int = 0
        self.dropped_frames: int = 0
        self.last_error: str = ""
        self.last_cmd: List[str] = []

        # Live streaming telemetry (populated via FFmpeg -progress pipe:1)
        self.live_bitrate_kbps: float = 0.0
        self.live_fps: float = 0.0
        self.live_speed: float = 1.0
        self.stream_health: str = "CONNECTING" if mode == "stream" else "OK"
        self._last_progress_ts: float = 0.0

    def _prepare_frame(self, frame_bgr: np.ndarray) -> np.ndarray:
        if frame_bgr.shape[1] != self.width or frame_bgr.shape[0] != self.height:
            interp = cv2.INTER_AREA if (self.width < frame_bgr.shape[1]) else cv2.INTER_LINEAR
            frame_bgr = cv2.resize(frame_bgr, (self.width, self.height), interpolation=interp)
        if not frame_bgr.flags["C_CONTIGUOUS"]:
            frame_bgr = np.ascontiguousarray(frame_bgr)
        return frame_bgr

    def _build_ffmpeg_cmd(self, ffmpeg_bin: str, audio_uris: List[str]) -> List[str]:
        n_tracks = len(audio_uris)
        gop = max(self.fps, self.fps * self.keyframe_interval_sec)

        cmd: List[str] = [
            ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel", "warning",
            "-probesize", "32",
            "-analyzeduration", "0",
            "-thread_queue_size", "512",
            "-f", "rawvideo",
            "-pixel_format", "yuv420p",
            "-video_size", f"{self.width}x{self.height}",
            "-framerate", str(self.fps),
            "-i", "pipe:0",
        ]
        for uri in audio_uris:
            cmd += [
                "-probesize", "32",
                "-analyzeduration", "0",
                "-thread_queue_size", "512",
                "-f", "s16le",
                "-ar", str(self.sample_rate),
                "-ac", str(self.audio_channels),
                "-i", uri,
            ]

        cmd += ["-map", "0:v:0"]
        for idx in range(n_tracks):
            cmd += ["-map", f"{idx + 1}:a:0"]
        if n_tracks > 1:
            for idx, title in enumerate(self.audio_track_titles):
                cmd += [f"-metadata:s:a:{idx}", f"title={title}"]

        cmd += _build_video_encoder_args(
            self.mode,
            self.video_codec,
            self.preset,
            self.video_bitrate_kbps,
            self.crf,
            gop,
            rate_control=self.rate_control,
            low_latency=self.low_latency,
            keyframe_interval_sec=self.keyframe_interval_sec,
        )

        cmd += [
            "-c:a", "aac",
            "-b:a", f"{self.audio_bitrate_kbps}k",
            "-ar", str(self.sample_rate),
            "-ac", str(self.audio_channels),
        ]

        if self.mode == "stream":
            low_target = self.target.lower()
            is_ts = low_target.startswith(("srt://", "udp://"))
            fmt = "mpegts" if is_ts else "flv"
            cmd += [
                "-max_muxing_queue_size", "1024",
                "-fflags", "+nobuffer+flush_packets",
                "-progress", "pipe:1",
                "-nostats",
            ]
            if fmt == "flv":
                cmd += ["-flvflags", "no_duration_filesize"]
            if low_target.startswith(("rtmp://", "rtmps://")):
                cmd += ["-tcp_nodelay", "1"]
                if self.low_latency:
                    cmd += ["-rtmp_buffer", "1000"]
            cmd += ["-f", fmt, self.target]
        else:
            if self.container.lower() in ("mp4", "mov"):
                cmd += ["-movflags", "+faststart"]
            cmd.append(self.target)

        return cmd

    def start(self) -> None:
        ffmpeg_bin = find_ffmpeg()
        if not ffmpeg_bin:
            raise RuntimeError("FFmpeg not found on PATH. Please install FFmpeg.")

        if self.mode == "record":
            parent = os.path.dirname(os.path.abspath(self.target))
            os.makedirs(parent, exist_ok=True)

        n_tracks = len(self.audio_track_titles)
        pass_fds_list: List[int] = []
        audio_uris: List[str] = []

        for idx in range(n_tracks):
            if os.name != "nt":
                r_fd, w_fd = os.pipe()
                self._audio_r_fds[idx] = r_fd
                self._audio_w_fds[idx] = w_fd
                audio_uris.append(f"pipe:{r_fd}")
                pass_fds_list.append(r_fd)
            else:
                srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                    srv.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                srv.bind(("127.0.0.1", 0))
                port = srv.getsockname()[1]
                srv.listen(1)
                srv.settimeout(5.0)
                self._audio_tcp_servers[idx] = srv
                audio_uris.append(f"tcp://127.0.0.1:{port}")

        pass_fds = tuple(pass_fds_list)
        cmd = self._build_ffmpeg_cmd(ffmpeg_bin, audio_uris)
        self.last_cmd = list(cmd)
        use_progress = self.mode == "stream"

        try:
            self._proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE if use_progress else subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                pass_fds=pass_fds,
                bufsize=0,
                **_no_window_kwargs(),
            )
        except Exception:
            for idx in range(n_tracks):
                for fd_list in (self._audio_r_fds, self._audio_w_fds):
                    fd = fd_list[idx]
                    if fd is not None:
                        try:
                            os.close(fd)
                        except OSError:
                            pass
                        fd_list[idx] = None
                srv = self._audio_tcp_servers[idx]
                if srv is not None:
                    try:
                        srv.close()
                    except Exception:
                        pass
                    self._audio_tcp_servers[idx] = None
            raise

        for idx in range(n_tracks):
            r_fd = self._audio_r_fds[idx]
            if r_fd is not None:
                try:
                    os.close(r_fd)
                except OSError:
                    pass
                self._audio_r_fds[idx] = None

        self._running = True
        self._paused = False
        self._stop_video_event.clear()
        # Seed initial video frame before starting writer so A/V start at t=0.0s with zero RTMP skew!
        if self._initial_frame is not None:
            self._latest_frame_arr = self._prepare_frame(self._initial_frame)
        elif self.mode == "stream" and self.realtime_pace:
            self._latest_frame_arr = np.zeros((self.height, self.width, 3), dtype=np.uint8)
        else:
            self._latest_frame_arr = None

        self._start_time = time.perf_counter()
        self._paused_accum = 0.0
        self.frames_written = 0
        self.dropped_frames = 0
        self.last_error = ""
        self.live_bitrate_kbps = 0.0
        self.live_fps = 0.0
        self.live_speed = 1.0
        self.stream_health = "CONNECTING" if self.mode == "stream" else "OK"
        self._last_progress_ts = 0.0

        self._stderr_thread = threading.Thread(target=self._stderr_reader, daemon=True)
        self._stderr_thread.start()
        if use_progress:
            self._progress_thread = threading.Thread(target=self._progress_reader, daemon=True)
            self._progress_thread.start()
        self._video_thread = threading.Thread(target=self._video_writer, daemon=True)
        self._video_thread.start()
        self._audio_threads = []
        for idx in range(n_tracks):
            t = threading.Thread(target=self._audio_writer_track, args=(idx,), daemon=True)
            t.start()
            self._audio_threads.append(t)

    def push_video_frame(self, frame_bgr: np.ndarray, _ts: float = 0.0) -> None:
        if not self._running or self._paused:
            return
        if self._proc is not None and self._proc.poll() is not None:
            self._running = False
            return
        frame_bgr = self._prepare_frame(frame_bgr)

        if self.realtime_pace:
            # Zero-copy reference swap on compositor thread!
            with self._latest_frame_lock:
                self._latest_frame_arr = frame_bgr
        else:
            # Offline flush (ReplayBuffer.save_replay): block with backpressure so ZERO frames are dropped!
            while self._running and (self._proc is None or self._proc.poll() is None):
                try:
                    self._video_queue.put(frame_bgr, timeout=0.25)
                    return
                except queue.Full:
                    continue

    def _push_track_queue(self, idx: int, pcm_bytes: bytes) -> None:
        q = self._audio_queues[idx]
        if self.realtime_pace:
            try:
                q.put_nowait(pcm_bytes)
            except queue.Full:
                pass
        else:
            while self._running and (self._proc is None or self._proc.poll() is None):
                try:
                    q.put(pcm_bytes, timeout=0.25)
                    return
                except queue.Full:
                    continue

    def push_audio_pcm(self, pcm_bytes: bytes) -> None:
        if not self._running or self._paused:
            return
        if self._proc is not None and self._proc.poll() is not None:
            return
        self._push_track_queue(0, pcm_bytes)

    def push_audio_tracks(self, full_pcm: bytes, mic_pcm: bytes, game_pcm: bytes) -> None:
        if not self._running or self._paused:
            return
        if self._proc is not None and self._proc.poll() is not None:
            return
        tracks = (full_pcm, mic_pcm, game_pcm)
        for idx in range(min(len(self._audio_queues), len(tracks))):
            self._push_track_queue(idx, tracks[idx])

    def _video_writer(self) -> None:
        assert self._proc is not None and self._proc.stdin is not None
        stdin = self._proc.stdin
        winmm = None
        if os.name == "nt" and self.realtime_pace:
            try:
                import ctypes

                winmm = ctypes.windll.winmm
                winmm.timeBeginPeriod(1)
            except Exception:
                winmm = None

        # Identity cache: when realtime_pace repeats an unchanged frame (static screen or 30->60fps),
        # skip cvtColor completely and pipe the cached YUV420p (I420) buffer at half the memory bandwidth!
        cached_src_ref: Optional[np.ndarray] = None
        cached_yuv: Optional[np.ndarray] = None

        try:
            if self.realtime_pace:
                interval = 1.0 / float(self.fps)
                next_tick = time.perf_counter()
                while not self._stop_video_event.is_set():
                    if not self._paused:
                        with self._latest_frame_lock:
                            frame = self._latest_frame_arr
                        if frame is not None:
                            if frame is not cached_src_ref or cached_yuv is None:
                                cached_yuv = cv2.cvtColor(frame, cv2.COLOR_BGR2YUV_I420)
                                cached_src_ref = frame
                            stdin.write(memoryview(cached_yuv))
                            self.frames_written += 1
                    next_tick += interval
                    now = time.perf_counter()
                    if next_tick < now - interval * 3:
                        self.dropped_frames += 1
                        next_tick = now
                    delay = next_tick - now
                    if delay > 0:
                        self._stop_video_event.wait(delay)
            else:
                while True:
                    item = self._video_queue.get()
                    if item is None:
                        break
                    yuv = cv2.cvtColor(item, cv2.COLOR_BGR2YUV_I420)
                    stdin.write(memoryview(yuv))
                    self.frames_written += 1
        except (BrokenPipeError, OSError) as exc:
            if self._running:
                self.last_error = f"Video pipe closed: {exc}"
            self._running = False
        finally:
            cached_src_ref = None
            cached_yuv = None
            if winmm is not None:
                try:
                    winmm.timeEndPeriod(1)
                except Exception:
                    pass
            try:
                stdin.flush()
                stdin.close()
            except Exception:
                pass

    def _audio_writer_track(self, idx: int) -> None:
        conn: Optional[socket.socket] = None
        srv = self._audio_tcp_servers[idx]
        q = self._audio_queues[idx]
        try:
            if srv is not None:
                try:
                    conn, _ = srv.accept()
                    self._audio_tcp_conns[idx] = conn
                except Exception as exc:
                    if self._running:
                        self.last_error = f"Audio TCP handshake failed (track {idx + 1}): {exc}"
                    return

            while True:
                item = q.get()
                if item is None:
                    break
                w_fd = self._audio_w_fds[idx]
                if w_fd is not None:
                    mv = memoryview(item)
                    total = 0
                    while total < len(mv):
                        written = os.write(w_fd, mv[total:])
                        if written <= 0:
                            break
                        total += written
                elif conn is not None:
                    conn.sendall(item)
        except (BrokenPipeError, OSError) as exc:
            if self._running:
                self.last_error = f"Audio pipe closed (track {idx + 1}): {exc}"
        finally:
            w_fd = self._audio_w_fds[idx]
            if w_fd is not None:
                try:
                    os.close(w_fd)
                except OSError:
                    pass
                self._audio_w_fds[idx] = None
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
            self._audio_tcp_conns[idx] = None
            srv = self._audio_tcp_servers[idx]
            if srv is not None:
                try:
                    srv.close()
                except Exception:
                    pass
                self._audio_tcp_servers[idx] = None

    def _consume_progress_line(self, line: str) -> None:
        """Update live telemetry from a single FFmpeg `-progress pipe:1` key=value line."""
        if "=" not in line:
            return
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if key == "bitrate":
            kbps = _parse_ffmpeg_bitrate_kbps(val)
            if kbps is not None:
                self.live_bitrate_kbps = kbps
        elif key == "fps":
            try:
                self.live_fps = max(0.0, float(val))
            except ValueError:
                pass
        elif key == "speed":
            spd = _parse_ffmpeg_speed(val)
            if spd is not None:
                self.live_speed = spd
        elif key == "progress":
            self._last_progress_ts = time.perf_counter()
            self._recompute_stream_health()

    def _recompute_stream_health(self) -> None:
        if self.mode != "stream":
            self.stream_health = "OK"
            return
        elapsed = self.elapsed_seconds
        if elapsed < 2.5 and self.live_bitrate_kbps <= 0.0:
            self.stream_health = "CONNECTING"
            return
        total = max(1, self.frames_written + self.dropped_frames)
        drop_ratio = self.dropped_frames / float(total)
        target_total = float(self.video_bitrate_kbps + self.audio_bitrate_kbps)
        br_ok = True
        br_warn = False
        if self.live_bitrate_kbps > 0.0 and target_total > 0.0:
            ratio = self.live_bitrate_kbps / target_total
            if ratio < 0.50 or ratio > 1.45:
                br_ok = False
                br_warn = True
            elif ratio < 0.72 or ratio > 1.30:
                br_warn = True

        if self.live_speed >= 0.96 and drop_ratio < 0.015 and br_ok and not br_warn:
            self.stream_health = "EXCELLENT"
        elif self.live_speed >= 0.88 and drop_ratio < 0.05 and br_ok:
            self.stream_health = "GOOD"
        else:
            self.stream_health = "UNSTABLE"

    def _progress_reader(self) -> None:
        if self._proc is None or self._proc.stdout is None:
            return
        try:
            for raw_line in self._proc.stdout:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if line:
                    self._consume_progress_line(line)
        except Exception:
            pass
        finally:
            try:
                if self._proc is not None and self._proc.stdout is not None:
                    self._proc.stdout.close()
            except Exception:
                pass

    def _stderr_reader(self) -> None:
        if self._proc is None or self._proc.stderr is None:
            return
        try:
            for raw_line in self._proc.stderr:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if line:
                    self._stderr_tail.append(line)
        except Exception:
            pass
        finally:
            try:
                if self._proc is not None and self._proc.stderr is not None:
                    self._proc.stderr.close()
            except Exception:
                pass

    def set_paused(self, paused: bool) -> None:
        if not self._running or self.mode != "record":
            return
        if paused and not self._paused:
            self._paused = True
            self._pause_started = time.perf_counter()
        elif not paused and self._paused:
            self._paused_accum += time.perf_counter() - self._pause_started
            self._paused = False

    @property
    def is_running(self) -> bool:
        if not self._running:
            return False
        if self._proc is not None and self._proc.poll() is not None:
            self._running = False
            if self._proc.returncode != 0 and not self.last_error and self._stderr_tail:
                self.last_error = self._stderr_tail[-1]
            return False
        return True

    @property
    def is_paused(self) -> bool:
        return self._paused

    @property
    def elapsed_seconds(self) -> float:
        if not self._start_time:
            return 0.0
        now = self._pause_started if self._paused else time.perf_counter()
        return max(0.0, now - self._start_time - self._paused_accum)

    def stop(self, timeout: float = 8.0) -> int:
        self._running = False
        self._paused = False
        self._stop_video_event.set()
        # Unblock Windows TCP accept() immediately if FFmpeg exited before connecting
        for idx, srv in enumerate(self._audio_tcp_servers):
            if srv is not None and self._audio_tcp_conns[idx] is None:
                try:
                    srv.close()
                except Exception:
                    pass

        for q in [self._video_queue, *self._audio_queues]:
            try:
                q.put(None, timeout=1.0)
            except queue.Full:
                while not q.empty():
                    try:
                        q.get_nowait()
                    except queue.Empty:
                        break
                try:
                    q.put_nowait(None)
                except queue.Full:
                    pass

        if self._video_thread is not None and self._video_thread.is_alive():
            self._video_thread.join(timeout=4.0)
        for t in self._audio_threads:
            if t.is_alive():
                t.join(timeout=4.0)

        rc = 0
        if self._proc is not None:
            try:
                rc = self._proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                try:
                    if self._proc.stdin is not None:
                        self._proc.stdin.close()
                except Exception:
                    pass
                self._proc.terminate()
                try:
                    rc = self._proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
                    rc = -9
            if rc != 0 and not self.last_error and self._stderr_tail:
                self.last_error = self._stderr_tail[-1]
            self._proc = None

        if self._progress_thread is not None and self._progress_thread.is_alive():
            self._progress_thread.join(timeout=1.0)
        if self._stderr_thread is not None and self._stderr_thread.is_alive():
            self._stderr_thread.join(timeout=1.0)
        return rc


class OutputManager:
    """Coordinates Local Recording, Multi-RTMP Restreaming (with Auto-Reconnect & Live Health), and Virtual Camera."""

    def __init__(self, compositor: SceneCompositor, mixer: AudioMixer):
        from pyobs.core.virtual_cam import VirtualCameraOutput

        self.compositor = compositor
        self.mixer = mixer
        self._lock = threading.RLock()
        self._recorder: Optional[FFmpegOutputPipeline] = None
        self._streamers: List[FFmpegOutputPipeline] = []
        self.virtual_cam = VirtualCameraOutput()
        self._stream_archive_path: str = ""
        self.last_recording_path: str = ""
        self.last_error: str = ""

        # Auto-reconnect state for live RTMP streams
        self._stream_wanted: bool = False
        self._stream_cfg: Optional[tuple[VideoSettings, StreamSettings, AudioSettings]] = None
        self._reconnecting: bool = False
        self._reconnect_attempt: int = 0
        self._reconnect_stop_event = threading.Event()
        self._reconnect_thread: Optional[threading.Thread] = None

    def start_virtual_cam(self, video: VideoSettings) -> tuple[bool, str]:
        with self._lock:
            if self.virtual_cam.is_running:
                return True, f"Virtual Camera LIVE ({self.virtual_cam.device_name})"
            ok, msg = self.virtual_cam.start(
                width=video.output_width,
                height=video.output_height,
                fps=min(60, max(15, int(video.fps))),
            )
            if ok:
                self.compositor.add_program_callback(self.virtual_cam.push_frame)
            return ok, msg

    def stop_virtual_cam(self) -> None:
        with self._lock:
            self.compositor.remove_program_callback(self.virtual_cam.push_frame)
            self.virtual_cam.stop()

    @property
    def is_virtual_cam_active(self) -> bool:
        return self.virtual_cam.is_running

    def _cleanup_dead_recorder(self) -> None:
        if self._recorder is not None and not self._recorder.is_running:
            dead = self._recorder
            self._recorder = None
            self.compositor.remove_program_callback(dead.push_video_frame)
            self.mixer.remove_pcm_callback(dead.push_audio_pcm)
            self.mixer.remove_multitrack_callback(dead.push_audio_tracks)
            dead.stop(timeout=2.0)

    def _cleanup_dead_streamers(self) -> None:
        alive: List[FFmpegOutputPipeline] = []
        for st in self._streamers:
            if st.is_running:
                alive.append(st)
            else:
                self.compositor.remove_program_callback(st.push_video_frame)
                self.mixer.remove_pcm_callback(st.push_audio_pcm)
                st.stop(timeout=2.0)
        self._streamers = alive

    def start_recording(
        self,
        video: VideoSettings,
        rec: RecordingSettings,
        audio: AudioSettings,
        explicit_path: Optional[str] = None,
    ) -> str:
        with self._lock:
            self._cleanup_dead_recorder()
            if self._recorder is not None and self._recorder.is_running:
                return self.last_recording_path

            if explicit_path:
                out_path = explicit_path
            else:
                out_dir = rec.output_dir or os.path.join(os.path.expanduser("~"), "Videos", "Studio One")
                os.makedirs(out_dir, exist_ok=True)
                stem = _sanitize_filename(datetime.now().strftime(rec.filename_pattern or "recording_%Y-%m-%d_%H-%M-%S"))
                ext = (rec.container or "mp4").lstrip(".")
                out_path = os.path.join(out_dir, f"{stem}.{ext}")

            codec = rec.video_codec
            if codec in ("auto", ""):
                codec = detect_best_encoder(prefer_hevc=bool(rec.use_hevc))
            elif rec.use_hevc and codec == "libx264":
                codec = detect_best_encoder(prefer_hevc=True)
            elif codec == "libx264":
                # Auto-upgrade to verified GPU hardware H.264 if available (huge CPU win!)
                codec = detect_best_encoder(prefer_hevc=False)

            use_multitrack = bool(rec.separate_audio_tracks)
            track_titles = (
                ["Full Mix", "Mic & Voice FX", "Game & Desktop"]
                if use_multitrack
                else ["Full Mix"]
            )

            prog_frame = None
            try:
                prog_frame, _ = self.compositor.get_latest_frames()
            except Exception:
                prog_frame = None

            pipeline = FFmpegOutputPipeline(
                mode="record",
                target=out_path,
                width=video.output_width,
                height=video.output_height,
                fps=video.fps,
                sample_rate=audio.sample_rate,
                audio_channels=audio.channels,
                video_codec=codec,
                preset=rec.preset,
                video_bitrate_kbps=rec.video_bitrate_kbps,
                audio_bitrate_kbps=rec.audio_bitrate_kbps,
                container=rec.container,
                crf=rec.crf,
                audio_track_titles=track_titles,
                initial_frame=prog_frame,
            )
            pipeline.start()
            self._recorder = pipeline
            self.last_recording_path = out_path
            self.compositor.add_program_callback(pipeline.push_video_frame)
            if use_multitrack:
                self.mixer.add_multitrack_callback(pipeline.push_audio_tracks)
            else:
                self.mixer.add_pcm_callback(pipeline.push_audio_pcm)
            return out_path

    def stop_recording(self) -> str:
        with self._lock:
            rec = self._recorder
            self._recorder = None
        if rec is None:
            return self.last_recording_path
        self.compositor.remove_program_callback(rec.push_video_frame)
        self.mixer.remove_pcm_callback(rec.push_audio_pcm)
        self.mixer.remove_multitrack_callback(rec.push_audio_tracks)
        rec.stop()
        if rec.last_error:
            self.last_error = rec.last_error
        return self.last_recording_path

    def toggle_pause_recording(self) -> bool:
        with self._lock:
            if self._recorder is not None and self._recorder.is_running:
                self._recorder.set_paused(not self._recorder.is_paused)
                return self._recorder.is_paused
            return False

    def _resolve_stream_codec(self, stream: StreamSettings) -> str:
        chosen = (getattr(stream, "encoder", "auto") or "auto").strip()
        if chosen in ("auto", ""):
            return detect_best_encoder(prefer_hevc=False)
        return chosen

    def _launch_stream_pipelines(
        self,
        video: VideoSettings,
        stream: StreamSettings,
        audio: AudioSettings,
    ) -> List[str]:
        urls = stream.active_urls()
        if not urls:
            raise ValueError("Please configure at least one valid RTMP/RTMPS URL and stream key in Settings → Stream.")

        stream_w, stream_h, stream_fps = stream.resolved_resolution_fps(video)
        stream_codec = self._resolve_stream_codec(stream)
        prog_frame = None
        try:
            prog_frame, _ = self.compositor.get_latest_frames()
        except Exception:
            prog_frame = None

        started: List[FFmpegOutputPipeline] = []
        try:
            for url in urls:
                pipeline = FFmpegOutputPipeline(
                    mode="stream",
                    target=url,
                    width=stream_w,
                    height=stream_h,
                    fps=stream_fps,
                    sample_rate=audio.sample_rate,
                    audio_channels=audio.channels,
                    video_codec=stream_codec,
                    preset=stream.preset,
                    video_bitrate_kbps=stream.video_bitrate_kbps,
                    audio_bitrate_kbps=stream.audio_bitrate_kbps,
                    keyframe_interval_sec=stream.keyframe_interval_sec,
                    rate_control=getattr(stream, "rate_control", "cbr"),
                    low_latency=getattr(stream, "low_latency", True),
                    initial_frame=prog_frame,
                )
                pipeline.start()
                self.compositor.add_program_callback(pipeline.push_video_frame)
                self.mixer.add_pcm_callback(pipeline.push_audio_pcm)
                started.append(pipeline)
        except Exception:
            for p in started:
                self.compositor.remove_program_callback(p.push_video_frame)
                self.mixer.remove_pcm_callback(p.push_audio_pcm)
                p.stop()
            raise

        self._streamers = started
        return urls

    def start_streaming(
        self,
        video: VideoSettings,
        stream: StreamSettings,
        audio: AudioSettings,
        rec: Optional[RecordingSettings] = None,
    ) -> List[str]:
        with self._lock:
            self._cleanup_dead_streamers()
            if self.is_streaming:
                return [s.target for s in self._streamers]

            self._reconnect_stop_event.clear()
            self._reconnecting = False
            self._reconnect_attempt = 0

            urls = self._launch_stream_pipelines(video, stream, audio)
            self._stream_wanted = True
            self._stream_cfg = (video, stream, audio)

            self._stream_archive_path = ""
            if stream.auto_archive_stream and rec is not None and not self.is_recording:
                self._stream_archive_path = self.start_recording(video, rec, audio)

            return urls

    def _schedule_auto_reconnect(self) -> None:
        with self._lock:
            if not self._stream_wanted or self._reconnecting or self._stream_cfg is None:
                return
            _video, stream, _audio = self._stream_cfg
            if not getattr(stream, "auto_reconnect", True):
                return
            max_r = max(0, int(getattr(stream, "max_reconnects", 10)))
            if self._reconnect_attempt >= max_r:
                self._stream_wanted = False
                return
            self._reconnecting = True
            self._reconnect_attempt += 1
            attempt = self._reconnect_attempt
            base_delay = max(1, int(getattr(stream, "reconnect_delay_sec", 3)))
            wait_sec = min(15.0, float(base_delay * min(attempt, 4)))

            def _worker() -> None:
                if self._reconnect_stop_event.wait(wait_sec):
                    with self._lock:
                        self._reconnecting = False
                    return
                with self._lock:
                    if not self._stream_wanted or self._stream_cfg is None:
                        self._reconnecting = False
                        return
                    v_cfg, s_cfg, a_cfg = self._stream_cfg
                    self._cleanup_dead_streamers()
                    try:
                        self._launch_stream_pipelines(v_cfg, s_cfg, a_cfg)
                        self._reconnecting = False
                    except Exception as exc:
                        self.last_error = f"Reconnect attempt {attempt} failed: {exc}"
                        self._reconnecting = False

            t = threading.Thread(target=_worker, daemon=True)
            self._reconnect_thread = t
            t.start()

    def stop_streaming(self) -> Optional[str]:
        with self._lock:
            self._stream_wanted = False
            self._reconnecting = False
            self._reconnect_attempt = 0
            self._reconnect_stop_event.set()
            rec_thread = self._reconnect_thread
            self._reconnect_thread = None
            streams = list(self._streamers)
            self._streamers = []
            archive_path = self._stream_archive_path
            self._stream_archive_path = ""

        if rec_thread is not None and rec_thread.is_alive():
            rec_thread.join(timeout=2.0)

        for st in streams:
            self.compositor.remove_program_callback(st.push_video_frame)
            self.mixer.remove_pcm_callback(st.push_audio_pcm)
            st.stop()
            if st.last_error:
                self.last_error = st.last_error

        if archive_path and self.is_recording:
            return self.stop_recording()
        return None

    @property
    def is_reconnecting(self) -> bool:
        with self._lock:
            return self._reconnecting or (self._stream_wanted and not self.is_streaming)

    @property
    def active_stream_count(self) -> int:
        with self._lock:
            return sum(1 for s in self._streamers if s.is_running)

    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._recorder is not None and self._recorder.is_running

    @property
    def is_recording_paused(self) -> bool:
        with self._lock:
            return self._recorder is not None and self._recorder.is_paused

    @property
    def is_streaming(self) -> bool:
        with self._lock:
            return any(s.is_running for s in self._streamers) or self._reconnecting

    @property
    def recording_elapsed(self) -> float:
        with self._lock:
            return self._recorder.elapsed_seconds if self._recorder is not None else 0.0

    @property
    def streaming_elapsed(self) -> float:
        with self._lock:
            running = [s for s in self._streamers if s.is_running]
            return running[0].elapsed_seconds if running else 0.0

    @property
    def dropped_frames(self) -> int:
        total = 0
        with self._lock:
            if self._recorder is not None:
                total += self._recorder.dropped_frames
            for s in self._streamers:
                total += s.dropped_frames
        return total

    def get_stream_telemetry(self) -> dict:
        """Return live streaming telemetry for the UI health HUD and stats panel."""
        with self._lock:
            running = [s for s in self._streamers if s.is_running]
            max_r = int(getattr(self._stream_cfg[1], "max_reconnects", 10)) if self._stream_cfg else 10
            if self._reconnecting:
                return {
                    "is_streaming": True,
                    "is_reconnecting": True,
                    "reconnect_attempt": self._reconnect_attempt,
                    "max_reconnects": max_r,
                    "health": "RECONNECTING",
                    "bitrate_kbps": 0.0,
                    "target_bitrate_kbps": int(self._stream_cfg[1].video_bitrate_kbps) if self._stream_cfg else 0,
                    "fps": 0.0,
                    "speed": 0.0,
                    "dropped_frames": 0,
                    "elapsed_seconds": 0.0,
                    "encoder": "",
                    "resolution": "",
                    "active_count": 0,
                }
            if not running:
                return {
                    "is_streaming": False,
                    "is_reconnecting": False,
                    "reconnect_attempt": 0,
                    "max_reconnects": max_r,
                    "health": "OFFLINE",
                    "bitrate_kbps": 0.0,
                    "target_bitrate_kbps": 0,
                    "fps": 0.0,
                    "speed": 0.0,
                    "dropped_frames": 0,
                    "elapsed_seconds": 0.0,
                    "encoder": "",
                    "resolution": "",
                    "active_count": 0,
                }
            primary = running[0]
            return {
                "is_streaming": True,
                "is_reconnecting": False,
                "reconnect_attempt": self._reconnect_attempt,
                "max_reconnects": max_r,
                "health": primary.stream_health,
                "bitrate_kbps": primary.live_bitrate_kbps,
                "target_bitrate_kbps": primary.video_bitrate_kbps,
                "fps": primary.live_fps or float(primary.fps),
                "speed": primary.live_speed,
                "dropped_frames": sum(s.dropped_frames for s in running),
                "elapsed_seconds": primary.elapsed_seconds,
                "encoder": primary.video_codec,
                "resolution": f"{primary.width}x{primary.height}@{primary.fps}",
                "active_count": len(running),
            }

    def check_errors(self) -> Optional[str]:
        trigger_reconnect = False
        err_msg: Optional[str] = None
        with self._lock:
            dead_streamers = [st for st in self._streamers if not st.is_running]
            if dead_streamers:
                for st in dead_streamers:
                    if st.last_error:
                        err_msg = f"Stream disconnected: {st.last_error}"
                        st.last_error = ""
                self._cleanup_dead_streamers()
                if not self._streamers and self._stream_wanted and self._stream_cfg is not None:
                    stream = self._stream_cfg[1]
                    max_r = max(0, int(getattr(stream, "max_reconnects", 10)))
                    if getattr(stream, "auto_reconnect", True) and self._reconnect_attempt < max_r:
                        trigger_reconnect = True
                        err_msg = (
                            f"Connection hiccup detected — auto-reconnecting "
                            f"({self._reconnect_attempt + 1}/{max_r})..."
                        )
                    else:
                        self._stream_wanted = False
                        if not err_msg:
                            err_msg = "Stream disconnected (max reconnect attempts reached)"

            if err_msg is None and self._recorder is not None and not self._recorder.is_running and self._recorder.last_error:
                err_msg = f"Recording stopped: {self._recorder.last_error}"
                self._recorder.last_error = ""

        if trigger_reconnect:
            self._schedule_auto_reconnect()
        return err_msg

    def shutdown(self) -> None:
        self.stop_virtual_cam()
        self.stop_streaming()
        self.stop_recording()
