"""Recommended streaming presets, Bitrate Advisor, Ingest Ping Tester, and Upload Speed Optimizer."""

from __future__ import annotations

import concurrent.futures
import socket
import time
import urllib.request
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from pyobs.models import StreamSettings


STREAM_PRESETS: Dict[str, Dict[str, Any]] = {
    "twitch_720p60": {
        "label": "Twitch Rock-Solid — 720p 60 FPS (4500 kbps CBR) ★ Recommended",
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
    "kick_1080p60": {
        "label": "Kick Full HD — 1080p 60 FPS (8000 kbps CBR)",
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
        "min_upload_mbps": 12.0,
        "note": "Kick allows up to 8000 kbps for ultra-clean 1080p60.",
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


def recommend_stream_settings(upload_mbps: float, service: str = "Twitch") -> StreamRecommendation:
    """Compute rock-solid stream settings using 70% upload headroom & platform caps."""
    safe_total_kbps = max(1200, int(round(max(0.5, float(upload_mbps)) * 1000.0 * 0.70)))
    max_cap = platform_max_bitrate_kbps(service)
    low_svc = (service or "").lower()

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
                f"{upload_mbps:.1f} Mbps upload fits YouTube 1080p60 CBR ({vbr} kbps) with 30% safety headroom.",
            )

    if "kick" in low_svc and safe_total_kbps >= 8200:
        vbr = min(max_cap, 8000)
        return StreamRecommendation(
            "kick_1080p60", STREAM_PRESETS["kick_1080p60"]["label"],
            1920, 1080, 60, vbr, 160, 2, "cbr",
            f"{upload_mbps:.1f} Mbps upload fits Kick 1080p60 CBR ({vbr} kbps) with 30% safety headroom.",
        )

    # Twitch / universal safe tiers
    if safe_total_kbps >= 6200:
        vbr = min(max_cap, 6000)
        return StreamRecommendation(
            "twitch_936p60", STREAM_PRESETS["twitch_936p60"]["label"],
            1664, 936, 60, vbr, 160, 2, "cbr",
            f"{upload_mbps:.1f} Mbps upload supports max Twitch CBR ({vbr} kbps). 936p60 gives sharper motion than 1080p60.",
        )
    if safe_total_kbps >= 4700:
        vbr = min(max_cap, max(4000, ((safe_total_kbps - 160) // 250) * 250))
        return StreamRecommendation(
            "twitch_720p60", STREAM_PRESETS["twitch_720p60"]["label"],
            1280, 720, 60, min(4500, vbr), 160, 2, "cbr",
            f"{upload_mbps:.1f} Mbps upload is ideal for smooth 720p60 CBR ({min(4500, vbr)} kbps) with zero drops.",
        )
    if safe_total_kbps >= 3000:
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
    service: str = "Twitch",
    keyframe_sec: int = 2,
    rate_control: str = "cbr",
) -> Tuple[str, str]:
    """Return (severity: 'ok'|'warn'|'danger', message) for the Stream Settings advisor banner."""
    low = (service or "").lower()
    if keyframe_sec != 2:
        return ("warn", f"Keyframe interval is {keyframe_sec}s — Twitch/YouTube/Kick strongly recommend 2s for stable ingest.")
    if (rate_control or "cbr").lower() != "cbr":
        return ("warn", "VBR mode can trigger Twitch 'UNSTABLE' warnings on static screens — Strict CBR is strongly recommended.")
    if "twitch" in low:
        if bitrate_kbps > 6000:
            return ("danger", f"{bitrate_kbps} kbps exceeds Twitch's 6000 kbps recommendation — lower to 4500–6000 kbps to prevent UNSTABLE!")
        if height >= 1080 and fps >= 60 and bitrate_kbps < 4500:
            return ("warn", f"{bitrate_kbps} kbps is low for 1080p60 — use 6000 kbps or switch to 720p60 @ 4500 kbps for crisp video.")
        if height >= 720 and fps >= 60 and bitrate_kbps < 3000:
            return ("warn", f"{bitrate_kbps} kbps is low for 720p60 — switch to 720p30 or raise to 4500 kbps.")
    elif "kick" in low and bitrate_kbps > 8000:
        return ("danger", f"{bitrate_kbps} kbps exceeds Kick's 8000 kbps cap — lower to 6000–8000 kbps.")
    if fps > 60:
        return ("danger", f"{fps} FPS exceeds RTMP's 60 FPS cap — Studio One will automatically cap streaming to 60 FPS.")
    return ("ok", f"Optimal CBR config: {width}x{height} @ {fps} FPS, {bitrate_kbps} kbps, 2s keyframes.")


def _tcp_ping_host(name: str, url: str, timeout: float = 1.5) -> IngestPingResult:
    parsed = urlparse(url)
    host = parsed.hostname or ""
    port = parsed.port or (443 if parsed.scheme == "rtmps" else 1935)
    if not host:
        return IngestPingResult(name, url, host, None, False)
    t0 = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            ms = (time.perf_counter() - t0) * 1000.0
            return IngestPingResult(name, url, host, round(ms, 1), True)
    except OSError:
        return IngestPingResult(name, url, host, None, False)


def ping_ingest_servers(
    servers: Optional[List[Tuple[str, str]]] = None,
    timeout: float = 1.5,
) -> List[IngestPingResult]:
    """Concurrently measure TCP connect latency (ms) to RTMP ingest servers; fastest first."""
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


def run_stream_optimizer(service: str = "Twitch", timeout: float = 5.0) -> OptimizerReport:
    """Run upload speed test + Twitch ingest latency test concurrently and recommend optimal settings."""
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        up_fut = ex.submit(measure_upload_speed_mbps, timeout)
        ping_fut = ex.submit(ping_ingest_servers, TWITCH_INGEST_SERVERS, min(1.8, timeout))
        upload_mbps = up_fut.result()
        ingests = ping_fut.result()

    best_ingest = next((r for r in ingests if r.reachable and "auto" not in r.name.lower()), None)
    if best_ingest is None:
        best_ingest = next((r for r in ingests if r.reachable), None)

    if upload_mbps is not None:
        rec = recommend_stream_settings(upload_mbps, service=service)
        up_str = f"Measured upload: {upload_mbps:.1f} Mbps"
    else:
        # Offline/blocked fallback: safe rock-solid 720p60 4500 kbps CBR
        rec = recommend_stream_settings(7.5, service=service)
        up_str = "Upload probe unreachable (using safe 720p60 4500 kbps CBR default)"

    ping_str = (
        f"Fastest Twitch ingest: {best_ingest.name} ({best_ingest.ping_ms:.0f} ms)"
        if best_ingest is not None and best_ingest.ping_ms is not None
        else "Ingest ping: Auto (Global)"
    )
    summary = f"{up_str} • {ping_str} • Recommended: {rec.width}x{rec.height}@{rec.fps} @ {rec.video_bitrate_kbps} kbps CBR"
    return OptimizerReport(
        upload_mbps=upload_mbps,
        recommendation=rec,
        best_ingest=best_ingest,
        all_ingests=ingests,
        summary=summary,
    )
