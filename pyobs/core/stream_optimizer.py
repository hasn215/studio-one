"""Recommended streaming presets (Kick, Twitch, YouTube), Bitrate Advisor, Ingest Ping Tester & Upload Speed Optimizer."""

from __future__ import annotations

import concurrent.futures
import socket
import time
import urllib.request
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from pyobs.models import StreamSettings, normalize_server_url


KICK_DEFAULT_SERVER_URL = "rtmps://fa723fc1b171.global-contribute.live-video.net:443/app"


STREAM_PRESETS: Dict[str, Dict[str, Any]] = {
    "kick_1080p60_safe": {
        "label": "Kick Rock-Solid — 1080p 60 FPS (6000 kbps CBR, Main) ★ Recommended",
        "service": "Kick",
        "width": 1920,
        "height": 1080,
        "fps": 60,
        "video_bitrate_kbps": 6000,
        "audio_bitrate_kbps": 160,
        "keyframe_interval_sec": 2,
        "preset": "veryfast",
        "rate_control": "cbr",
        "low_latency": True,
        "min_upload_mbps": 10.0,
        "note": "Best Kick 1080p60 balance: H.264 Main, Strict CBR, 2s keyframes (needs ~10–12 Mbps upload).",
    },
    "kick_1080p60": {
        "label": "Kick Max Quality — 1080p 60 FPS (8000 kbps CBR, Main)",
        "service": "Kick",
        "width": 1920,
        "height": 1080,
        "fps": 60,
        "video_bitrate_kbps": 8000,
        "audio_bitrate_kbps": 160,
        "keyframe_interval_sec": 2,
        "preset": "veryfast",
        "rate_control": "cbr",
        "low_latency": True,
        "min_upload_mbps": 14.0,
        "note": "Kick maximum 8000 kbps ceiling for ultra-sharp fast games (needs ~14–16 Mbps stable upload).",
    },
    "kick_720p60": {
        "label": "Kick Smooth — 720p 60 FPS (4500 kbps CBR, Main)",
        "service": "Kick",
        "width": 1280,
        "height": 720,
        "fps": 60,
        "video_bitrate_kbps": 4500,
        "audio_bitrate_kbps": 160,
        "keyframe_interval_sec": 2,
        "preset": "veryfast",
        "rate_control": "cbr",
        "low_latency": True,
        "min_upload_mbps": 7.5,
        "note": "Zero-stutter 60 FPS Kick stream when upload is 7–10 Mbps.",
    },
    "kick_720p30": {
        "label": "Kick Balanced — 720p 30 FPS (3000 kbps CBR, Main)",
        "service": "Kick",
        "width": 1280,
        "height": 720,
        "fps": 30,
        "video_bitrate_kbps": 3000,
        "audio_bitrate_kbps": 128,
        "keyframe_interval_sec": 2,
        "preset": "veryfast",
        "rate_control": "cbr",
        "low_latency": True,
        "min_upload_mbps": 5.0,
        "note": "Rock-solid Kick stream for moderate connections (5–7 Mbps upload).",
    },
    "kick_480p30": {
        "label": "Kick Low-Bandwidth Safe — 480p 30 FPS (1800 kbps CBR, Main)",
        "service": "Kick",
        "width": 854,
        "height": 480,
        "fps": 30,
        "video_bitrate_kbps": 1800,
        "audio_bitrate_kbps": 128,
        "keyframe_interval_sec": 2,
        "preset": "superfast",
        "rate_control": "cbr",
        "low_latency": True,
        "min_upload_mbps": 3.0,
        "note": "Never triggers UNSTABLE even on slow Wi-Fi or 3 Mbps upload.",
    },
    "twitch_720p60": {
        "label": "Twitch Rock-Solid — 720p 60 FPS (4500 kbps CBR)",
        "service": "Twitch",
        "width": 1280,
        "height": 720,
        "fps": 60,
        "video_bitrate_kbps": 4500,
        "audio_bitrate_kbps": 160,
        "keyframe_interval_sec": 2,
        "preset": "veryfast",
        "rate_control": "cbr",
        "low_latency": True,
        "min_upload_mbps": 7.0,
        "note": "Zero-stutter 60 FPS sweet spot for Twitch (needs ~7+ Mbps upload).",
    },
    "twitch_936p60": {
        "label": "Twitch Crisp Pro — 936p 60 FPS (6000 kbps CBR)",
        "service": "Twitch",
        "width": 1664,
        "height": 936,
        "fps": 60,
        "video_bitrate_kbps": 6000,
        "audio_bitrate_kbps": 160,
        "keyframe_interval_sec": 2,
        "preset": "veryfast",
        "rate_control": "cbr",
        "low_latency": True,
        "min_upload_mbps": 9.0,
        "note": "Pro streamer resolution — sharper in fast games than 1080p60 at Twitch's 6000 kbps cap.",
    },
    "twitch_1080p60": {
        "label": "Twitch Full HD — 1080p 60 FPS (6000 kbps CBR)",
        "service": "Twitch",
        "width": 1920,
        "height": 1080,
        "fps": 60,
        "video_bitrate_kbps": 6000,
        "audio_bitrate_kbps": 160,
        "keyframe_interval_sec": 2,
        "preset": "veryfast",
        "rate_control": "cbr",
        "low_latency": True,
        "min_upload_mbps": 9.5,
        "note": "Twitch maximum recommended CBR bitrate (needs ~10+ Mbps stable upload).",
    },
    "twitch_720p30": {
        "label": "Twitch Balanced — 720p 30 FPS (3000 kbps CBR)",
        "service": "Twitch",
        "width": 1280,
        "height": 720,
        "fps": 30,
        "video_bitrate_kbps": 3000,
        "audio_bitrate_kbps": 128,
        "keyframe_interval_sec": 2,
        "preset": "veryfast",
        "rate_control": "cbr",
        "low_latency": True,
        "min_upload_mbps": 4.8,
        "note": "Great for moderate upload connections (5+ Mbps upload).",
    },
    "low_bandwidth_480p30": {
        "label": "Ultra-Stable Low Bandwidth — 480p 30 FPS (1800 kbps CBR)",
        "service": "Twitch",
        "width": 854,
        "height": 480,
        "fps": 30,
        "video_bitrate_kbps": 1800,
        "audio_bitrate_kbps": 128,
        "keyframe_interval_sec": 2,
        "preset": "superfast",
        "rate_control": "cbr",
        "low_latency": True,
        "min_upload_mbps": 2.8,
        "note": "Never drops even on slow Wi-Fi or 3 Mbps upload.",
    },
    "youtube_1080p60": {
        "label": "YouTube Live — 1080p 60 FPS (8000 kbps CBR)",
        "service": "YouTube - RTMPS",
        "width": 1920,
        "height": 1080,
        "fps": 60,
        "video_bitrate_kbps": 8000,
        "audio_bitrate_kbps": 160,
        "keyframe_interval_sec": 2,
        "preset": "veryfast",
        "rate_control": "cbr",
        "low_latency": True,
        "min_upload_mbps": 12.0,
        "note": "Crisp YouTube Live 1080p60 recommendation.",
    },
    "youtube_1440p60": {
        "label": "YouTube Live QHD — 1440p 60 FPS (16000 kbps CBR)",
        "service": "YouTube - RTMPS",
        "width": 2560,
        "height": 1440,
        "fps": 60,
        "video_bitrate_kbps": 16000,
        "audio_bitrate_kbps": 192,
        "keyframe_interval_sec": 2,
        "preset": "veryfast",
        "rate_control": "cbr",
        "low_latency": True,
        "min_upload_mbps": 24.0,
        "note": "Forces YouTube's VP9 transcoder for razor-sharp gaming streams.",
    },
}


TWITCH_INGEST_SERVERS: List[Tuple[str, str]] = [
    ("Auto (Twitch Global Anycast)", "rtmp://live.twitch.tv/app"),
    ("Middle East / EU — Frankfurt (DE)", "rtmp://fra05.contribute.live-video.net/app"),
    ("Middle East / EU — Vienna (AT)", "rtmp://vie02.contribute.live-video.net/app"),
    ("Europe — Amsterdam (NL)", "rtmp://ams03.contribute.live-video.net/app"),
    ("Europe — London (UK)", "rtmp://lhr04.contribute.live-video.net/app"),
    ("Europe — Paris (FR)", "rtmp://cdg05.contribute.live-video.net/app"),
    ("Europe — Stockholm (SE)", "rtmp://arn03.contribute.live-video.net/app"),
    ("Asia — Singapore (SG)", "rtmp://sin04.contribute.live-video.net/app"),
    ("Asia — Tokyo (JP)", "rtmp://tyo05.contribute.live-video.net/app"),
    ("US East — Ashburn (VA)", "rtmp://iad05.contribute.live-video.net/app"),
    ("US Central — Dallas (TX)", "rtmp://dfw05.contribute.live-video.net/app"),
    ("US West — San Jose (CA)", "rtmp://sjc05.contribute.live-video.net/app"),
    ("South America — São Paulo (BR)", "rtmp://sao05.contribute.live-video.net/app"),
]


KICK_INGEST_SERVERS: List[Tuple[str, str]] = [
    ("Kick Global RTMPS (Amazon IVS :443)", KICK_DEFAULT_SERVER_URL),
]


@dataclass
class IngestPingResult:
    name: str
    url: str
    host: str
    ping_ms: Optional[float]
    reachable: bool


@dataclass
class StreamRecommendation:
    preset_key: str
    label: str
    width: int
    height: int
    fps: int
    video_bitrate_kbps: int
    audio_bitrate_kbps: int
    keyframe_interval_sec: int
    rate_control: str
    reason: str


@dataclass
class OptimizerReport:
    upload_mbps: Optional[float]
    recommendation: StreamRecommendation
    best_ingest: Optional[IngestPingResult]
    all_ingests: List[IngestPingResult]
    summary: str


def apply_stream_preset(stream: StreamSettings, preset_key: str) -> bool:
    """Apply a recommended preset directly onto a StreamSettings object."""
    cfg = STREAM_PRESETS.get(preset_key)
    if not cfg:
        return False
    stream.stream_profile = preset_key
    stream.stream_width = int(cfg["width"])
    stream.stream_height = int(cfg["height"])
    stream.stream_fps = int(cfg["fps"])
    stream.video_bitrate_kbps = int(cfg["video_bitrate_kbps"])
    stream.audio_bitrate_kbps = int(cfg["audio_bitrate_kbps"])
    stream.keyframe_interval_sec = int(cfg["keyframe_interval_sec"])
    stream.preset = str(cfg["preset"])
    stream.rate_control = str(cfg["rate_control"])
    stream.low_latency = bool(cfg["low_latency"])
    return True


def platform_max_bitrate_kbps(service: str) -> int:
    low = (service or "").lower()
    if "twitch" in low:
        return 6000
    if "kick" in low:
        return 8000
    if "youtube" in low:
        return 18000
    return 12000


def recommend_stream_settings(upload_mbps: float, service: str = "Kick") -> StreamRecommendation:
    """Compute rock-solid stream settings using safe upload headroom & platform limits."""
    safe_total_kbps = max(1200, int(round(max(0.5, float(upload_mbps)) * 1000.0 * 0.65)))
    max_cap = platform_max_bitrate_kbps(service)
    low_svc = (service or "").lower()

    if "kick" in low_svc:
        # Kick official limits: H.264 Main, Strict CBR only, 1000–8000 kbps, 1080p60 max, 2s keyframes
        if safe_total_kbps >= 8200:
            vbr = min(max_cap, 8000)
            return StreamRecommendation(
                "kick_1080p60", STREAM_PRESETS["kick_1080p60"]["label"],
                1920, 1080, 60, vbr, 160, 2, "cbr",
                f"{upload_mbps:.1f} Mbps upload easily sustains Kick's max 8000 kbps CBR (1080p60, H.264 Main).",
            )
        if safe_total_kbps >= 6100:
            vbr = min(max_cap, 6000)
            return StreamRecommendation(
                "kick_1080p60_safe", STREAM_PRESETS["kick_1080p60_safe"]["label"],
                1920, 1080, 60, vbr, 160, 2, "cbr",
                f"{upload_mbps:.1f} Mbps upload is ideal for Kick Rock-Solid 1080p60 @ 6000 kbps CBR (H.264 Main).",
            )
        if safe_total_kbps >= 4500:
            vbr = max(4000, min(4500, ((safe_total_kbps - 160) // 250) * 250))
            return StreamRecommendation(
                "kick_720p60", STREAM_PRESETS["kick_720p60"]["label"],
                1280, 720, 60, vbr, 160, 2, "cbr",
                f"{upload_mbps:.1f} Mbps upload fits Kick 720p60 @ {vbr} kbps CBR cleanly with zero UNSTABLE warnings.",
            )
        if safe_total_kbps >= 2900:
            vbr = max(2500, min(3500, ((safe_total_kbps - 128) // 250) * 250))
            return StreamRecommendation(
                "kick_720p30", STREAM_PRESETS["kick_720p30"]["label"],
                1280, 720, 30, vbr, 128, 2, "cbr",
                f"{upload_mbps:.1f} Mbps upload works best on Kick at 720p30 @ {vbr} kbps CBR.",
            )
        vbr = max(1200, min(2000, ((safe_total_kbps - 128) // 100) * 100))
        return StreamRecommendation(
            "kick_480p30", STREAM_PRESETS["kick_480p30"]["label"],
            854, 480, 30, vbr, 128, 2, "cbr",
            f"Low upload ({upload_mbps:.1f} Mbps) — Kick 480p30 @ {vbr} kbps CBR keeps your stream green without drops.",
        )

    if "youtube" in low_svc:
        if safe_total_kbps >= 16500:
            vbr = min(max_cap, 16000)
            return StreamRecommendation(
                "youtube_1440p60", STREAM_PRESETS["youtube_1440p60"]["label"],
                2560, 1440, 60, vbr, 192, 2, "cbr",
                f"{upload_mbps:.1f} Mbps upload easily handles YouTube 1440p60 CBR ({vbr} kbps).",
            )
        if safe_total_kbps >= 8200:
            vbr = min(max_cap, 8000)
            return StreamRecommendation(
                "youtube_1080p60", STREAM_PRESETS["youtube_1080p60"]["label"],
                1920, 1080, 60, vbr, 160, 2, "cbr",
                f"{upload_mbps:.1f} Mbps upload fits YouTube 1080p60 CBR ({vbr} kbps) with safety headroom.",
            )

    # Twitch / universal safe tiers
    if safe_total_kbps >= 6200:
        vbr = min(max_cap, 6000)
        return StreamRecommendation(
            "twitch_936p60", STREAM_PRESETS["twitch_936p60"]["label"],
            1664, 936, 60, vbr, 160, 2, "cbr",
            f"{upload_mbps:.1f} Mbps upload supports max Twitch CBR ({vbr} kbps). 936p60 gives sharper motion than 1080p60.",
        )
    if safe_total_kbps >= 4500:
        vbr = min(max_cap, max(4000, ((safe_total_kbps - 160) // 250) * 250))
        return StreamRecommendation(
            "twitch_720p60", STREAM_PRESETS["twitch_720p60"]["label"],
            1280, 720, 60, min(4500, vbr), 160, 2, "cbr",
            f"{upload_mbps:.1f} Mbps upload is ideal for smooth 720p60 CBR ({min(4500, vbr)} kbps) with zero drops.",
        )
    if safe_total_kbps >= 2900:
        vbr = max(2500, min(3500, ((safe_total_kbps - 128) // 250) * 250))
        return StreamRecommendation(
            "twitch_720p30", STREAM_PRESETS["twitch_720p30"]["label"],
            1280, 720, 30, vbr, 128, 2, "cbr",
            f"{upload_mbps:.1f} Mbps upload works best at 720p30 CBR ({vbr} kbps) to prevent UNSTABLE warnings.",
        )

    vbr = max(1200, min(2200, ((safe_total_kbps - 128) // 100) * 100))
    return StreamRecommendation(
        "low_bandwidth_480p30", STREAM_PRESETS["low_bandwidth_480p30"]["label"],
        854, 480, 30, vbr, 128, 2, "cbr",
        f"Low upload ({upload_mbps:.1f} Mbps) — 480p30 CBR ({vbr} kbps) keeps your stream online without disconnects.",
    )


def advise_bitrate(
    bitrate_kbps: int,
    width: int,
    height: int,
    fps: int,
    service: str = "Kick",
    keyframe_sec: int = 2,
    rate_control: str = "cbr",
) -> Tuple[str, str]:
    """Return (severity: 'ok'|'warn'|'danger', message) for the Stream Settings advisor banner."""
    low = (service or "").lower()
    if keyframe_sec != 2:
        return ("warn", f"Keyframe interval is {keyframe_sec}s — Kick/Twitch/YouTube require 2s keyframes for stable ingest.")
    if (rate_control or "cbr").lower() != "cbr":
        return ("danger" if "kick" in low else "warn", "Kick does NOT support VBR and flags bitrate spikes as UNSTABLE — switch to Strict CBR!")
    if "kick" in low:
        if bitrate_kbps > 8000:
            return ("danger", f"{bitrate_kbps} kbps exceeds Kick's 8000 kbps limit — lower to 4500–8000 kbps CBR to avoid UNSTABLE!")
        if bitrate_kbps < 1000:
            return ("warn", f"{bitrate_kbps} kbps is below Kick's 1000 kbps minimum.")
        if height > 1080:
            return ("danger", f"{width}x{height} exceeds Kick's 1080p max — Studio One will auto-cap streaming to 1080p.")
        if height >= 1080 and fps >= 60 and bitrate_kbps < 4500:
            return ("warn", f"{bitrate_kbps} kbps is low for Kick 1080p60 — use 6000 kbps or switch to 720p60 @ 4500 kbps.")
    elif "twitch" in low:
        if bitrate_kbps > 6000:
            return ("danger", f"{bitrate_kbps} kbps exceeds Twitch's 6000 kbps recommendation — lower to 4500–6000 kbps to prevent UNSTABLE!")
        if height >= 1080 and fps >= 60 and bitrate_kbps < 4500:
            return ("warn", f"{bitrate_kbps} kbps is low for 1080p60 — use 6000 kbps or switch to 720p60 @ 4500 kbps for crisp video.")
        if height >= 720 and fps >= 60 and bitrate_kbps < 3000:
            return ("warn", f"{bitrate_kbps} kbps is low for 720p60 — switch to 720p30 or raise to 4500 kbps.")
    if fps > 60:
        return ("danger", f"{fps} FPS exceeds RTMP's 60 FPS cap — Studio One will automatically cap streaming to 60 FPS.")
    platform_lbl = "Kick (H.264 Main CBR)" if "kick" in low else (service or "RTMP")
    return ("ok", f"Optimal {platform_lbl} config: {width}x{height} @ {fps} FPS, {bitrate_kbps} kbps CBR, 2s keyframes.")


def _tcp_ping_host(name: str, url: str, timeout: float = 1.5) -> IngestPingResult:
    norm = normalize_server_url(url)
    parsed = urlparse(norm)
    host = parsed.hostname or ""
    port = parsed.port or (443 if parsed.scheme == "rtmps" else 1935)
    if not host:
        return IngestPingResult(name, norm, host, None, False)
    t0 = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            ms = (time.perf_counter() - t0) * 1000.0
            return IngestPingResult(name, norm, host, round(ms, 1), True)
    except OSError:
        return IngestPingResult(name, norm, host, None, False)


def ping_ingest_servers(
    servers: Optional[List[Tuple[str, str]]] = None,
    timeout: float = 1.5,
) -> List[IngestPingResult]:
    """Concurrently measure TCP connect latency (ms) to RTMP/RTMPS ingest servers; fastest first."""
    targets = servers if servers is not None else TWITCH_INGEST_SERVERS
    results: List[IngestPingResult] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(16, max(1, len(targets)))) as ex:
        futs = [ex.submit(_tcp_ping_host, name, url, timeout) for name, url in targets]
        for f in concurrent.futures.as_completed(futs):
            results.append(f.result())
    results.sort(key=lambda r: (not r.reachable, r.ping_ms if r.ping_ms is not None else 99999.0))
    return results


def measure_upload_speed_mbps(timeout: float = 5.0) -> Optional[float]:
    """Measure real outbound upload bandwidth (Mbps) using Cloudflare's public speed-test endpoint."""
    payload_bytes = 1_500_000  # 1.5 MB probe (~0.2-2.0s on typical connections)
    data = b"\x00" * payload_bytes
    req = urllib.request.Request(
        "https://speed.cloudflare.com/__up",
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/octet-stream",
            "User-Agent": "StudioOne-StreamOptimizer/3.7",
        },
    )
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp.read(64)
        elapsed = max(0.05, time.perf_counter() - t0)
        mbps = (payload_bytes * 8.0) / (elapsed * 1_000_000.0)
        return round(mbps, 2)
    except Exception:
        return None


def run_stream_optimizer(
    service: str = "Kick",
    timeout: float = 5.0,
    current_server_url: str = "",
) -> OptimizerReport:
    """Run upload speed test + platform ingest ping test concurrently and recommend optimal settings."""
    low = (service or "").lower()
    if "kick" in low:
        targets = list(KICK_INGEST_SERVERS)
        cur = normalize_server_url(current_server_url, service)
        if cur and all(cur != u for _, u in targets):
            targets.insert(0, ("Your Kick Stream URL", cur))
    elif "youtube" in low:
        targets = [
            ("YouTube Primary RTMPS", "rtmps://a.rtmps.youtube.com/live2"),
            ("YouTube Backup RTMPS", "rtmps://b.rtmps.youtube.com/live2?backup=1"),
        ]
    else:
        targets = list(TWITCH_INGEST_SERVERS)

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        up_fut = ex.submit(measure_upload_speed_mbps, timeout)
        ping_fut = ex.submit(ping_ingest_servers, targets, min(1.8, timeout))
        upload_mbps = up_fut.result()
        ingests = ping_fut.result()

    best_ingest = next((r for r in ingests if r.reachable and "auto" not in r.name.lower()), None)
    if best_ingest is None:
        best_ingest = next((r for r in ingests if r.reachable), None)

    if upload_mbps is not None:
        rec = recommend_stream_settings(upload_mbps, service=service)
        up_str = f"Measured upload: {upload_mbps:.1f} Mbps"
    else:
        rec = recommend_stream_settings(7.5, service=service)
        up_str = "Upload probe unreachable (using safe 720p60 4500 kbps CBR default)"

    ping_str = (
        f"Ingest ping ({best_ingest.name}): {best_ingest.ping_ms:.0f} ms"
        if best_ingest is not None and best_ingest.ping_ms is not None
        else "Ingest ping: Auto"
    )
    summary = f"{up_str} • {ping_str} • Recommended: {rec.width}x{rec.height}@{rec.fps} @ {rec.video_bitrate_kbps} kbps CBR"
    return OptimizerReport(
        upload_mbps=upload_mbps,
        recommendation=rec,
        best_ingest=best_ingest,
        all_ingests=ingests,
        summary=summary,
    )
