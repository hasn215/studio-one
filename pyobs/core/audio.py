"""Real-time stereo audio mixer with Voice Changer, per-channel Audio DSP, Soundboard, and VU metering."""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np

from pyobs.core.audio_dsp import AudioDSPProcessor
from pyobs.core.soundboard import SoundboardEngine
from pyobs.core.voice_changer import VoiceChangerProcessor, synthesize_voice_preview_clip
from pyobs.models import AudioChannelConfig, SoundPadConfig, VoiceChangerConfig

try:
    import sounddevice as sd
except Exception:
    sd = None


MIN_DB = -60.0


def linear_to_db(level: float) -> float:
    if level <= 1e-6:
        return MIN_DB
    return max(MIN_DB, min(0.0, 20.0 * math.log10(level)))


@dataclass
class MeterReading:
    left_db: float = MIN_DB
    right_db: float = MIN_DB
    peak_left_db: float = MIN_DB
    peak_right_db: float = MIN_DB
    clipping: bool = False


class _AudioChannelState:
    def __init__(self, config: AudioChannelConfig, sample_rate: int, channels: int):
        self.config = config
        self.sample_rate = sample_rate
        self.channels = channels
        self._lock = threading.Lock()
        self._chunks: List[np.ndarray] = []
        self._stream = None
        self._app_capture = None
        self._capture_sr: int = sample_rate
        self._phase_l: float = 0.0
        self._phase_r: float = 0.4
        self.dsp_proc = AudioDSPProcessor(sample_rate, channels)
        self.voice_proc = VoiceChangerProcessor(sample_rate)
        self.meter = MeterReading()
        self._peak_hold_l: float = MIN_DB
        self._peak_hold_r: float = MIN_DB
        self._peak_hold_time_l: float = 0.0
        self._peak_hold_time_r: float = 0.0
        self.device_active: bool = False
        self.status_message: str = ""
        self._open_capture()

    def _open_capture(self) -> None:
        self.close()
        if self.config.channel_type == "test_tone":
            self.device_active = True
            self.status_message = f"Tone {int(self.config.frequency)} Hz"
            return

        if self.config.channel_type == "app_audio":
            from pyobs.core.app_audio import WindowsProcessLoopbackCapture

            def _on_app_pcm(arr: np.ndarray) -> None:
                with self._lock:
                    self._chunks.append(arr)
                    if len(self._chunks) > 16:
                        self._chunks = self._chunks[-8:]

            cap = WindowsProcessLoopbackCapture(
                process_name=self.config.app_process_name,
                pid=self.config.app_pid,
                sample_rate=self.sample_rate,
                channels=self.channels,
                on_samples=_on_app_pcm,
            )
            if cap.start():
                self._app_capture = cap
                self._capture_sr = self.sample_rate
                self.device_active = True
                self.status_message = cap.status or f"App: {self.config.app_process_name}"
                return
            self.status_message = cap.status or f"App audio standby ({self.config.app_process_name or 'pick app'})"
            self.device_active = False
            return

        if sd is None:
            self.status_message = "No audio backend"
            return

        try:
            dev_idx = self.config.device_index
            if dev_idx is None and self.config.channel_type == "desktop":
                dev_idx = AudioMixer.find_loopback_device()
                if dev_idx is None:
                    self.status_message = "No loopback device"
                    return

            dev_info = sd.query_devices(dev_idx, kind="input")
            in_ch = min(self.channels, max(1, int(dev_info.get("max_input_channels", 1))))
            default_sr = int(round(float(dev_info.get("default_samplerate", self.sample_rate) or self.sample_rate)))

            def _cb(indata, frames, time_info, status):
                arr = np.array(indata, dtype=np.float32, copy=True)
                if arr.ndim == 1:
                    arr = arr[:, None]
                if arr.shape[1] == 1 and self.channels > 1:
                    arr = np.repeat(arr, self.channels, axis=1)
                elif arr.shape[1] > self.channels:
                    arr = arr[:, : self.channels]
                with self._lock:
                    self._chunks.append(arr)
                    if len(self._chunks) > 16:
                        self._chunks = self._chunks[-8:]

            # Try mixer sample rate first, fall back to device native rate (fixes 44.1kHz/16kHz Windows Bluetooth/USB mics)
            rates_to_try = [self.sample_rate]
            if default_sr > 0 and default_sr != self.sample_rate:
                rates_to_try.append(default_sr)

            opened = None
            opened_sr = self.sample_rate
            for sr_try in rates_to_try:
                try:
                    st = sd.InputStream(
                        device=dev_idx,
                        samplerate=sr_try,
                        channels=in_ch,
                        dtype="float32",
                        blocksize=1024,
                        callback=_cb,
                    )
                    st.start()
                    opened = st
                    opened_sr = sr_try
                    break
                except Exception:
                    continue

            if opened is None:
                raise RuntimeError("Could not open input stream at any supported sample rate")

            self._stream = opened
            self._capture_sr = opened_sr
            self.device_active = True
            self.status_message = str(dev_info.get("name", "Active"))[:28]
        except Exception:
            self._stream = None
            self.device_active = False
            self.status_message = "Device unavailable"

    def read_block(self, num_frames: int, voice_cfg: Optional[VoiceChangerConfig] = None) -> np.ndarray:
        now = time.perf_counter()

        # Fast-path silent/inactive channels (skip DSP + Voice Changer CPU work completely!)
        if self.config.channel_type != "test_tone" and not self.device_active:
            with self._lock:
                has_chunks = bool(self._chunks)
            if not has_chunks:
                self.meter = MeterReading()
                return np.zeros((num_frames, self.channels), dtype=np.float32)

        raw = np.zeros((num_frames, self.channels), dtype=np.float32)

        if self.config.channel_type == "test_tone":
            freq = max(40.0, min(4000.0, float(self.config.frequency)))
            dphi_l = 2.0 * np.pi * freq / float(self.sample_rate)
            dphi_r = 2.0 * np.pi * (freq * 1.003) / float(self.sample_rate)
            steps = np.arange(num_frames, dtype=np.float64)
            ph_l = self._phase_l + steps * dphi_l
            ph_r = self._phase_r + steps * dphi_r
            self._phase_l = float((ph_l[-1] + dphi_l) % (2.0 * np.pi))
            self._phase_r = float((ph_r[-1] + dphi_r) % (2.0 * np.pi))
            raw[:, 0] = (0.14 * np.sin(ph_l)).astype(np.float32)
            if self.channels > 1:
                raw[:, 1] = (0.14 * np.sin(ph_r)).astype(np.float32)
        else:
            need_in = (
                num_frames
                if self._capture_sr == self.sample_rate
                else max(2, int(round(num_frames * self._capture_sr / float(self.sample_rate))))
            )
            taken: Optional[np.ndarray] = None
            with self._lock:
                if self._chunks:
                    joined = np.concatenate(self._chunks, axis=0) if len(self._chunks) > 1 else self._chunks[0]
                    if len(joined) >= need_in:
                        taken = joined[:need_in]
                        rem = joined[need_in:]
                        self._chunks = [rem] if len(rem) > 0 else []
                    else:
                        taken = joined
                        self._chunks = []
            if taken is not None and len(taken) > 0:
                if self._capture_sr != self.sample_rate and len(taken) > 1:
                    x_old = np.linspace(0.0, 1.0, len(taken), dtype=np.float64)
                    x_new = np.linspace(0.0, 1.0, num_frames, dtype=np.float64)
                    for c in range(min(self.channels, taken.shape[1])):
                        raw[:, c] = np.interp(x_new, x_old, taken[:, c]).astype(np.float32)
                else:
                    n_copy = min(num_frames, len(taken))
                    raw[:n_copy, : min(self.channels, taken.shape[1])] = taken[:n_copy, : min(self.channels, taken.shape[1])]

        if self.config.muted or self.config.volume <= 0.001:
            self._peak_hold_l = max(MIN_DB, self._peak_hold_l - 0.6)
            self._peak_hold_r = max(MIN_DB, self._peak_hold_r - 0.6)
            self.meter = MeterReading(
                left_db=MIN_DB,
                right_db=MIN_DB,
                peak_left_db=self._peak_hold_l,
                peak_right_db=self._peak_hold_r,
                clipping=False,
            )
            return np.zeros((num_frames, self.channels), dtype=np.float32)

        # Per-channel DSP (Sync offset, High-Pass, 3-Band EQ, Noise Gate, Compressor)
        processed = self.dsp_proc.process(raw, self.config.dsp)

        # Global Voice Changer on voice-enabled channels (e.g. Mic)
        if voice_cfg is not None and voice_cfg.enabled and self.config.voice_fx_enabled:
            processed = self.voice_proc.process(processed, voice_cfg)

        vol = float(self.config.volume)
        out = processed if abs(vol - 1.0) < 1e-3 else (processed * vol)

        rms_l = float(np.sqrt(np.mean(out[:, 0] ** 2)))
        rms_r = float(np.sqrt(np.mean(out[:, 1] ** 2))) if self.channels > 1 else rms_l
        peak_l = float(np.max(np.abs(out[:, 0])))
        peak_r = float(np.max(np.abs(out[:, 1]))) if self.channels > 1 else peak_l

        db_l = linear_to_db(rms_l * 1.414)
        db_r = linear_to_db(rms_r * 1.414)
        pdb_l = linear_to_db(peak_l)
        pdb_r = linear_to_db(peak_r)

        if pdb_l >= self._peak_hold_l or (now - self._peak_hold_time_l) > 1.2:
            self._peak_hold_l = pdb_l
            self._peak_hold_time_l = now
        else:
            self._peak_hold_l = max(MIN_DB, self._peak_hold_l - 0.6)

        if pdb_r >= self._peak_hold_r or (now - self._peak_hold_time_r) > 1.2:
            self._peak_hold_r = pdb_r
            self._peak_hold_time_r = now
        else:
            self._peak_hold_r = max(MIN_DB, self._peak_hold_r - 0.6)

        self.meter = MeterReading(
            left_db=db_l,
            right_db=db_r,
            peak_left_db=self._peak_hold_l,
            peak_right_db=self._peak_hold_r,
            clipping=(peak_l >= 0.99 or peak_r >= 0.99),
        )
        return out

    def close(self) -> None:
        if self._app_capture is not None:
            try:
                self._app_capture.stop()
            except Exception:
                pass
            self._app_capture = None
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        self.device_active = False


def _soft_limit(x: np.ndarray, knee: float = 0.85) -> np.ndarray:
    """Transparent soft-knee limiter: untouched below knee, smooth saturation above."""
    abs_x = np.abs(x)
    if float(np.max(abs_x)) <= knee:
        return x
    over = np.maximum(0.0, abs_x - knee)
    limited = knee + (1.0 - knee) * np.tanh(over / max(1e-4, 1.0 - knee))
    return np.where(abs_x > knee, np.sign(x) * limited, x).astype(np.float32)


class AudioMixer:
    """Mixes multiple stereo audio channels + Voice Changer + Soundboard + local monitor playback."""

    def __init__(
        self,
        channels_cfg: List[AudioChannelConfig],
        sample_rate: int = 48000,
        num_channels: int = 2,
        voice_changer: Optional[VoiceChangerConfig] = None,
    ):
        self.sample_rate = sample_rate
        self.num_channels = num_channels
        self.voice_changer = voice_changer or VoiceChangerConfig()
        self.soundboard = SoundboardEngine(sample_rate, num_channels)
        self._lock = threading.RLock()
        self._states: Dict[str, _AudioChannelState] = {}
        self._configs: List[AudioChannelConfig] = []
        self._pcm_callbacks: List[Callable[[bytes], None]] = []
        self._multitrack_callbacks: List[Callable[[bytes, bytes, bytes], None]] = []
        self.ptt_pressed: bool = False
        self.auto_ducking_enabled: bool = False
        self.auto_ducking_db: float = -9.0
        self._duck_gain: float = 1.0
        self.plugin_manager = None
        self._master_meter = MeterReading()
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._block_frames = 1024

        # Optional local monitor playback (for Soundboard + Voice Changer "Hear Myself")
        self._monitor_lock = threading.Lock()
        self._monitor_queue: List[np.ndarray] = []
        self._out_stream = None
        self.sync_channels(channels_cfg)

    @staticmethod
    def list_input_devices() -> List[Dict[str, object]]:
        if sd is None:
            return []
        try:
            devices = sd.query_devices()
            hostapis = sd.query_hostapis()
            result = []
            for idx, d in enumerate(devices):
                if int(d.get("max_input_channels", 0)) > 0:
                    api_idx = int(d.get("hostapi", -1))
                    api_name = ""
                    if 0 <= api_idx < len(hostapis):
                        api_name = str(hostapis[api_idx].get("name", ""))
                    name = str(d.get("name", f"Device {idx}"))
                    if api_name and api_name.lower() not in name.lower():
                        display_name = f"{name} ({api_name})"
                    else:
                        display_name = name
                    result.append(
                        {
                            "index": idx,
                            "name": display_name,
                            "channels": int(d.get("max_input_channels", 1)),
                            "samplerate": int(d.get("default_samplerate", 48000)),
                        }
                    )
            return result
        except Exception:
            return []

    @staticmethod
    def find_loopback_device() -> Optional[int]:
        for dev in AudioMixer.list_input_devices():
            name = str(dev["name"]).lower()
            if any(k in name for k in ("monitor", "loopback", "stereo mix", "what u hear", "blackhole")):
                return int(dev["index"])
        return None

    def _ensure_monitor_stream(self) -> None:
        if sd is None or self._out_stream is not None:
            return
        try:
            def _out_cb(outdata, frames, time_info, status):
                outdata.fill(0)
                with self._monitor_lock:
                    if not self._monitor_queue:
                        return
                    joined = (
                        np.concatenate(self._monitor_queue, axis=0)
                        if len(self._monitor_queue) > 1
                        else self._monitor_queue[0]
                    )
                    take = min(frames, len(joined))
                    outdata[:take] = joined[:take, : outdata.shape[1]]
                    rem = joined[take:]
                    self._monitor_queue = [rem] if len(rem) > 0 else []

            self._out_stream = sd.OutputStream(
                samplerate=self.sample_rate,
                channels=self.num_channels,
                dtype="float32",
                blocksize=1024,
                callback=_out_cb,
            )
            self._out_stream.start()
        except Exception:
            self._out_stream = None

    def _push_monitor(self, block: np.ndarray) -> None:
        if self._out_stream is None:
            self._ensure_monitor_stream()
        if self._out_stream is None:
            return
        with self._monitor_lock:
            self._monitor_queue.append(block.copy())
            if len(self._monitor_queue) > 12:
                self._monitor_queue = self._monitor_queue[-6:]

    def trigger_soundpad(self, pad: SoundPadConfig) -> bool:
        return self.soundboard.trigger_pad(pad)

    def preview_voice_preset(self, preset: str) -> None:
        def _bg() -> None:
            clip = synthesize_voice_preview_clip(preset, sample_rate=self.sample_rate, duration_sec=1.35)
            self.soundboard.trigger_raw_pcm(clip, volume=0.9)

        threading.Thread(target=_bg, daemon=True).start()

    def sync_channels(self, channels_cfg: List[AudioChannelConfig]) -> None:
        with self._lock:
            self._configs = list(channels_cfg)
            valid_ids = {c.id for c in channels_cfg}
            for cid in list(self._states.keys()):
                if cid not in valid_ids:
                    self._states.pop(cid).close()
            for cfg in channels_cfg:
                state = self._states.get(cfg.id)
                if state is None:
                    self._states[cfg.id] = _AudioChannelState(cfg, self.sample_rate, self.num_channels)
                else:
                    need_reopen = (
                        state.config.channel_type != cfg.channel_type
                        or state.config.device_index != cfg.device_index
                    )
                    state.config = cfg
                    if need_reopen:
                        state._open_capture()

    def add_pcm_callback(self, cb: Callable[[bytes], None]) -> None:
        with self._lock:
            if cb not in self._pcm_callbacks:
                self._pcm_callbacks.append(cb)

    def remove_pcm_callback(self, cb: Callable[[bytes], None]) -> None:
        with self._lock:
            if cb in self._pcm_callbacks:
                self._pcm_callbacks.remove(cb)

    def add_multitrack_callback(self, cb: Callable[[bytes, bytes, bytes], None]) -> None:
        with self._lock:
            if cb not in self._multitrack_callbacks:
                self._multitrack_callbacks.append(cb)

    def remove_multitrack_callback(self, cb: Callable[[bytes, bytes, bytes], None]) -> None:
        with self._lock:
            if cb in self._multitrack_callbacks:
                self._multitrack_callbacks.remove(cb)

    def get_meter(self, channel_id: str) -> MeterReading:
        # Lock-free snapshot read so UI meter ticks never wait on audio DSP
        st = self._states.get(channel_id)
        return st.meter if st is not None else MeterReading()

    def get_channel_status(self, channel_id: str) -> str:
        st = self._states.get(channel_id)
        return st.status_message if st is not None else ""

    def get_master_meter(self) -> MeterReading:
        return self._master_meter

    def mix_block(self, num_frames: Optional[int] = None) -> Tuple[np.ndarray, bytes]:
        n = num_frames or self._block_frames
        mix = np.zeros((n, self.num_channels), dtype=np.float32)
        monitor_buf: Optional[np.ndarray] = None

        # Snapshot active channel states under microsecond lock so DSP/VoiceFX runs completely lock-free!
        with self._lock:
            pairs = [(cfg, self._states.get(cfg.id)) for cfg in self._configs]
            callbacks = list(self._pcm_callbacks)
            mt_callbacks = list(self._multitrack_callbacks)

        need_stems = bool(mt_callbacks) or self.auto_ducking_enabled
        mic_mix = np.zeros((n, self.num_channels), dtype=np.float32) if need_stems else None
        game_mix = np.zeros((n, self.num_channels), dtype=np.float32) if need_stems else None

        vc_cfg = self.voice_changer
        eff_vc = (
            VoiceChangerConfig(
                enabled=bool(vc_cfg.enabled and (not vc_cfg.push_to_talk or self.ptt_pressed)),
                preset=vc_cfg.preset,
                pitch_semitones=vc_cfg.pitch_semitones,
                mix=vc_cfg.mix,
                hear_myself=vc_cfg.hear_myself,
                push_to_talk=vc_cfg.push_to_talk,
            )
            if vc_cfg.push_to_talk
            else vc_cfg
        )

        for cfg, st in pairs:
            if st is None:
                continue
            blk = st.read_block(n, eff_vc)
            is_mic = cfg.channel_type == "microphone" or (
                cfg.voice_fx_enabled and cfg.channel_type not in ("desktop", "app_audio")
            )
            if need_stems and mic_mix is not None and game_mix is not None:
                if is_mic:
                    mic_mix += blk
                else:
                    game_mix += blk
            else:
                mix += blk
            if cfg.monitoring or (eff_vc.hear_myself and cfg.voice_fx_enabled):
                if monitor_buf is None:
                    monitor_buf = blk.copy()
                else:
                    monitor_buf += blk

        # Fast-skip soundboard allocation when no SFX pads are playing
        if self.soundboard.has_active():
            sfx = self.soundboard.read_mix(n)
            if need_stems and game_mix is not None:
                game_mix += sfx
            else:
                mix += sfx
            if monitor_buf is None:
                monitor_buf = sfx.copy()
            else:
                monitor_buf += sfx

        # Smart Auto-Ducking: smoothly lower game/desktop audio whenever the streamer talks
        if need_stems and mic_mix is not None and game_mix is not None:
            if self.auto_ducking_enabled:
                mic_rms = float(np.sqrt(np.mean(mic_mix * mic_mix)))
                mic_db = linear_to_db(mic_rms)
                duck_target = (10.0 ** (max(-24.0, min(-1.0, float(self.auto_ducking_db))) / 20.0)) if mic_db > -34.0 else 1.0
                alpha = 0.35 if duck_target < self._duck_gain else 0.08
                prev_d = self._duck_gain
                self._duck_gain += (duck_target - self._duck_gain) * alpha
                if abs(self._duck_gain - prev_d) > 1e-4:
                    ramp = np.linspace(prev_d, self._duck_gain, n, dtype=np.float32)[:, None]
                    game_mix = game_mix * ramp
                else:
                    game_mix = game_mix * self._duck_gain
            else:
                self._duck_gain = 1.0
            mix = mic_mix + game_mix

        if self.plugin_manager is not None:
            mix = self.plugin_manager.apply_audio_hooks(mix, self.sample_rate)

        mix = _soft_limit(mix)
        rms_l = float(np.sqrt(np.mean(mix[:, 0] ** 2)))
        rms_r = float(np.sqrt(np.mean(mix[:, 1] ** 2))) if self.num_channels > 1 else rms_l
        peak_l = float(np.max(np.abs(mix[:, 0])))
        peak_r = float(np.max(np.abs(mix[:, 1]))) if self.num_channels > 1 else peak_l
        self._master_meter = MeterReading(
            left_db=linear_to_db(rms_l * 1.414),
            right_db=linear_to_db(rms_r * 1.414),
            peak_left_db=linear_to_db(peak_l),
            peak_right_db=linear_to_db(peak_r),
            clipping=(peak_l >= 0.98 or peak_r >= 0.98),
        )

        if monitor_buf is not None and self._running:
            self._push_monitor(_soft_limit(monitor_buf))

        pcm_i16 = np.clip(mix * 32767.0, -32768, 32767).astype("<i2")
        pcm_bytes = pcm_i16.tobytes()

        for cb in callbacks:
            try:
                cb(pcm_bytes)
            except Exception:
                pass

        if mt_callbacks and mic_mix is not None and game_mix is not None:
            mic_b = np.clip(_soft_limit(mic_mix) * 32767.0, -32768, 32767).astype("<i2").tobytes()
            game_b = np.clip(_soft_limit(game_mix) * 32767.0, -32768, 32767).astype("<i2").tobytes()
            for cb in mt_callbacks:
                try:
                    cb(pcm_bytes, mic_b, game_b)
                except Exception:
                    pass
        return mix, pcm_bytes

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        self.soundboard.stop_all()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        with self._monitor_lock:
            self._monitor_queue.clear()
            stream = self._out_stream
            self._out_stream = None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
        with self._lock:
            for st in self._states.values():
                st.close()
            self._states.clear()

    def _loop(self) -> None:
        import os as _os

        winmm = None
        if _os.name == "nt":
            try:
                import ctypes

                winmm = ctypes.windll.winmm
                winmm.timeBeginPeriod(1)
            except Exception:
                winmm = None
        try:
            block_dur = self._block_frames / float(self.sample_rate)
            next_tick = time.perf_counter()
            while self._running:
                self.mix_block(self._block_frames)
                next_tick += block_dur
                now = time.perf_counter()
                if next_tick < now - block_dur * 2:
                    next_tick = now
                delay = next_tick - now
                if delay > 0:
                    time.sleep(delay)
        finally:
            if winmm is not None:
                try:
                    winmm.timeEndPeriod(1)
                except Exception:
                    pass
