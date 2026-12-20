from __future__ import annotations

import math
import os
import queue
import threading
import time
from collections import OrderedDict, deque
from dataclasses import dataclass
from pathlib import Path
from typing import Deque, List, Optional, Tuple

import numpy as np
import sounddevice as sd
import soundfile as sf

try:
    import soxr as _soxr
except ImportError:
    _soxr = None

MIXER_SR = 48000
BLOCK_SIZE = 960  # Exact 20ms frame at 48 kHz (matches Discord/Opus/WASAPI native pacing)


# Serialize ALL pycaw/comtypes calls across threads — comtypes/pycaw wrapper init is NOT thread-safe
# and concurrent GetAllDevices/GetAllSessions/GetSpeakers calls can trigger a native 0xC0000005 crash!
COM_PYCAW_LOCK = threading.Lock()


def isolate_kokoromicro_sessions() -> int:
    """Mute all non-ZhanulVoice audio sessions on ZhanulMicro / KokoroMicro / VB-Cable render endpoints.

    Guarantees that ONLY audio from this process enters the virtual microphone
    — never PC audio, games, or friends' voices.
    """
    muted = 0
    with COM_PYCAW_LOCK:
        try:
            import comtypes
            from pycaw.constants import DEVICE_STATE, EDataFlow
            from pycaw.pycaw import (
                AudioUtilities,
                IAudioSessionControl2,
                IAudioSessionManager2,
                ISimpleAudioVolume,
            )

            comtypes.CoInitialize()
            devs = mgr = enum = ctl = ctl2 = vol = None
            try:
                own_pid = os.getpid()
                devs = AudioUtilities.GetAllDevices(
                    data_flow=EDataFlow.eRender.value,
                    device_state=DEVICE_STATE.ACTIVE.value,
                )
                for d in devs:
                    name = (getattr(d, "FriendlyName", "") or "").lower()
                    if not any(
                        k in name
                        for k in ("zhanulmicro", "kokoromicro", "vb-audio virtual cable", "cable input")
                    ):
                        continue
                    raw = getattr(d, "_dev", d)
                    mgr = raw.Activate(
                        IAudioSessionManager2._iid_, comtypes.CLSCTX_ALL, None
                    ).QueryInterface(IAudioSessionManager2)
                    enum = mgr.GetSessionEnumerator()
                    for i in range(enum.GetCount()):
                        ctl = enum.GetSession(i)
                        ctl2 = ctl.QueryInterface(IAudioSessionControl2)
                        pid = int(ctl2.GetProcessId())
                        vol = ctl.QueryInterface(ISimpleAudioVolume)
                        if pid != own_pid:
                            vol.SetMute(1, None)
                            muted += 1
                        else:
                            vol.SetMute(0, None)
            finally:
                devs = mgr = enum = ctl = ctl2 = vol = None
                comtypes.CoUninitialize()
        except Exception:
            pass
    return muted


@dataclass
class AudioDeviceInfo:
    index: int
    name: str
    hostapi_name: str
    max_output_channels: int
    max_input_channels: int
    default_samplerate: float


def _hostapi_priority(api_name: str) -> int:
    low = api_name.lower()
    if "wasapi" in low:
        return 0
    if "directsound" in low:
        return 1
    if "mme" in low:
        return 2
    return 3


def _get_windows_default_speaker_id() -> str:
    """Fast read of the current Windows default playback endpoint ID (for hot-plug detection)."""
    with COM_PYCAW_LOCK:
        try:
            import comtypes
            from pycaw.pycaw import AudioUtilities

            comtypes.CoInitialize()
            spk = None
            try:
                spk = AudioUtilities.GetSpeakers()
                return str(getattr(spk, "id", "") or "")
            finally:
                spk = None
                comtypes.CoUninitialize()
        except Exception:
            return ""


def refresh_audio_devices() -> None:
    """Re-initialize PortAudio so newly installed/renamed devices appear without restarting."""
    try:
        sd._terminate()
        sd._initialize()
    except Exception:
        pass


def list_output_devices() -> List[AudioDeviceInfo]:
    """Return deduplicated output devices preferring WASAPI -> DirectSound -> MME."""
    devices = sd.query_devices()
    hostapis = sd.query_hostapis()
    by_name: dict[str, AudioDeviceInfo] = {}

    for idx, dev in enumerate(devices):
        if dev["max_output_channels"] <= 0:
            continue
        api_name = hostapis[dev["hostapi"]]["name"]
        if "wdm-ks" in api_name.lower():
            continue
        dev_name_low = dev["name"].strip().lower()
        if any(
            skip in dev_name_low
            for skip in (
                "первичный звуковой драйвер",
                "primary sound driver",
                "переназначение звуковых",
                "microsoft sound mapper",
            )
        ):
            continue
        info = AudioDeviceInfo(
            index=idx,
            name=dev["name"],
            hostapi_name=api_name,
            max_output_channels=int(dev["max_output_channels"]),
            max_input_channels=int(dev["max_input_channels"]),
            default_samplerate=float(dev["default_samplerate"]),
        )
        key = info.name.strip().lower()
        existing = by_name.get(key)
        if existing is None or _hostapi_priority(info.hostapi_name) < _hostapi_priority(
            existing.hostapi_name
        ):
            by_name[key] = info

    result = sorted(
        by_name.values(),
        key=lambda d: (_hostapi_priority(d.hostapi_name), d.name.lower()),
    )
    deduped: List[AudioDeviceInfo] = []
    for d in result:
        is_mme_trunc = any(
            existing.name.lower().startswith(d.name.lower())
            and len(existing.name) > len(d.name)
            for existing in deduped
        )
        if not is_mme_trunc:
            deduped.append(d)
    return deduped


def list_input_devices() -> List[AudioDeviceInfo]:
    """Return input (microphone) devices preferring WASAPI full names."""
    devices = sd.query_devices()
    hostapis = sd.query_hostapis()
    out: List[AudioDeviceInfo] = []
    for idx, dev in enumerate(devices):
        if dev["max_input_channels"] <= 0:
            continue
        api_name = hostapis[dev["hostapi"]]["name"]
        if "wdm-ks" in api_name.lower():
            continue
        out.append(
            AudioDeviceInfo(
                index=idx,
                name=dev["name"],
                hostapi_name=api_name,
                max_output_channels=int(dev["max_output_channels"]),
                max_input_channels=int(dev["max_input_channels"]),
                default_samplerate=float(dev["default_samplerate"]),
            )
        )
    out.sort(key=lambda d: (_hostapi_priority(d.hostapi_name), d.name.lower()))
    return out


def detect_virtual_mic_status() -> Tuple[bool, Optional[AudioDeviceInfo], Optional[str]]:
    outputs = list_output_devices()
    inputs = list_input_devices()

    playback_target: Optional[AudioDeviceInfo] = None
    for pattern in ("zhanulmicro", "kokoromicro", "cable input", "vb-audio virtual cable"):
        for d in outputs:
            if pattern in d.name.lower():
                playback_target = d
                break
        if playback_target:
            break

    capture_name: Optional[str] = None
    for pattern in ("zhanulmicro", "kokoromicro", "cable output", "vb-audio virtual cable"):
        for d in inputs:
            if pattern in d.name.lower():
                capture_name = d.name
                break
        if capture_name:
            break

    return (playback_target is not None and capture_name is not None), playback_target, capture_name


def find_device_by_name(
    name: str, outputs: Optional[List[AudioDeviceInfo]] = None
) -> Optional[AudioDeviceInfo]:
    if not name:
        return None
    devs = outputs if outputs is not None else list_output_devices()
    target = name.strip().lower()
    for d in devs:
        if d.name.strip().lower() == target:
            return d
    for d in devs:
        if target in d.name.strip().lower():
            return d
    return None


def _resample_mono(audio: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    buf = np.asarray(audio, dtype=np.float32)
    if buf.size == 0 or src_sr == dst_sr:
        return buf
    if _soxr is not None:
        return _soxr.resample(buf, int(src_sr), int(dst_sr), quality="HQ").astype(np.float32)
    from scipy.signal import resample_poly

    g = math.gcd(int(src_sr), int(dst_sr))
    return resample_poly(buf, int(dst_sr) // g, int(src_sr) // g).astype(np.float32)


class _ContinuousResampler:
    """Click-free, drift-free streaming linear resampler carrying phase & edge sample across blocks."""

    def __init__(self, src_sr: int, dst_sr: int):
        self.src_sr = int(src_sr)
        self.dst_sr = int(dst_sr)
        self.step = float(self.src_sr) / float(self.dst_sr)
        self.phase: float = 0.0
        self.prev: float = 0.0
        self.initialized: bool = False

    def process(self, block: np.ndarray) -> np.ndarray:
        if self.src_sr == self.dst_sr or block.size == 0:
            return block
        if not self.initialized:
            self.prev = float(block[0])
            self.phase = 0.0
            self.initialized = True
        ext = np.empty(block.size + 1, dtype=np.float32)
        ext[0] = self.prev
        ext[1:] = block
        # ext[0] sits at position 0.0 (= previous block's last sample),
        # ext[1..N] sit at positions 1.0..N.0. We sample all positions in [0, N)
        # so i0 is strictly in [0, N-1] and i1 = i0 + 1 is strictly in [1, N] (never clamped!).
        n = float(block.size)
        if self.phase >= n:
            self.phase -= n
            self.prev = float(block[-1])
            return np.zeros(0, dtype=np.float32)
        count = int(math.floor((n - self.phase - 1e-12) / self.step)) + 1
        pos = self.phase + np.arange(count, dtype=np.float64) * self.step
        i0 = np.floor(pos).astype(np.int32)
        frac = (pos - i0).astype(np.float32)
        out = ext[i0] * (1.0 - frac) + ext[i0 + 1] * frac
        self.phase = float(pos[-1] + self.step - n)
        self.prev = float(block[-1])
        return out.astype(np.float32)


def _to_channels(mono: np.ndarray, channels: int) -> np.ndarray:
    if channels <= 1:
        return mono.reshape(-1, 1)
    return np.repeat(mono.reshape(-1, 1), channels, axis=1)


def _soft_limit(x: np.ndarray, threshold: float = 0.85, ceiling: float = 0.98) -> np.ndarray:
    """Smooth broadcast-style soft limiter so 200-300% volume boost sounds loud without harsh clipping."""
    ax = np.abs(x)
    over = ax > threshold
    if not np.any(over):
        return x
    out = x.copy()
    span = ceiling - threshold
    out[over] = np.sign(x[over]) * (
        threshold + span * np.tanh((ax[over] - threshold) / span)
    )
    return out


class AudioRouter:
    """Real-time 2-channel audio mixer (Kokoro TTS voice + background beat/audio).

    Mixes synthesized speech and an optional attached audio file (WAV/MP3/OGG/FLAC)
    simultaneously into KokoroMicro (virtual cable) and optional headphone monitor.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._voice_queue: Deque[Tuple[np.ndarray, int, threading.Event]] = deque()
        self._active_voice: Optional[np.ndarray] = None
        self._active_voice_pos: int = 0
        self._active_voice_done: Optional[threading.Event] = None

        # Background / Beat track state
        self._bg_path: str = ""
        self._bg_track: Optional[np.ndarray] = None  # 48 kHz mono float32
        self._bg_pos: int = 0
        self._bg_playing: bool = False
        self._bg_loop: bool = True
        self._bg_volume: float = 0.40
        self._bg_ducking: bool = True
        self._duck_env: float = 1.0

        # Soundboard / SFX channel state (bounded LRU of 48 kHz mono float32 clips)
        self._sfx_cache: "OrderedDict[str, Tuple[float, np.ndarray]]" = OrderedDict()
        self._sfx_cache_max: int = 24
        self._active_sfx: List[Tuple[np.ndarray, int]] = []
        self._sfx_volume: float = 1.0

        # Per-window WASAPI Process Loopback channel (routed to KokoroMicro ONLY — no headphone echo!)
        self._lb_queue: Deque[np.ndarray] = deque()
        self._lb_samples: int = 0
        self._lb_volume: float = 1.0
        self._lb_ducking: bool = True
        self._lb_duck_env: float = 1.0
        self._lb_capturer = None

        # Live mic-output preview (listen to exact KokoroMicro mix in headphones) & FFT spectrum meter
        self._mic_preview: bool = False
        self._meter_enabled: bool = True
        self._meter_bands: Tuple[float, ...] = (0.0,) * 20
        self._meter_peak_db: float = -60.0
        self._meter_active: bool = False

        # Output routing settings (updated live!)
        self._mic_device_name: str = ""
        self._mic_volume: float = 1.0
        self._voice_gain_db: float = 0.0
        self._monitor_enabled: bool = True
        self._monitor_device_name: str = ""
        self._monitor_volume: float = 0.85

        self._mixer_thread: Optional[threading.Thread] = None
        self._mixer_running: bool = False
        self._keepalive: bool = False
        self._device_rev: int = 0
        self._need_pa_refresh: bool = False
        self._pa_refresh_cbs: List[Callable[[], None]] = []
        self._shutdown: bool = False

    def start_keepalive(self) -> None:
        """Keep ZhanulMicro Input permanently open & clocked so Discord never loses mic clock (Error 3002)."""
        with self._lock:
            self._keepalive = True
        self._ensure_mixer_started()

    def force_device_refresh(self, on_done: Optional[Callable[[], None]] = None) -> None:
        """Safely schedule PortAudio re-scan & stream reconnect inside _mixer_loop (never crashes live streams)."""
        with self._lock:
            self._need_pa_refresh = True
            self._device_rev += 1
            if on_done is not None:
                self._pa_refresh_cbs.append(on_done)
            running = self._mixer_running
        if not running:
            refresh_audio_devices()
            if on_done is not None:
                try:
                    on_done()
                except Exception:
                    pass

    # --- Live parameter controls ---

    def update_settings(
        self,
        mic_device_name: str = "",
        mic_volume: float = 1.0,
        voice_gain_db: float = 0.0,
        monitor_enabled: bool = True,
        monitor_device_name: str = "",
        monitor_volume: float = 0.85,
        bg_volume: float = 0.40,
        bg_loop: bool = True,
        bg_ducking: bool = True,
        sfx_volume: float = 1.0,
        loopback_volume: float = 1.0,
        loopback_ducking: bool = True,
    ) -> None:
        with self._lock:
            if (
                mic_device_name != self._mic_device_name
                or monitor_device_name != self._monitor_device_name
            ):
                self._device_rev += 1
            self._mic_device_name = mic_device_name
            self._mic_volume = float(mic_volume)
            self._voice_gain_db = float(voice_gain_db)
            self._monitor_enabled = bool(monitor_enabled)
            self._monitor_device_name = monitor_device_name
            self._monitor_volume = float(monitor_volume)
            self._bg_volume = float(bg_volume)
            self._bg_loop = bool(bg_loop)
            self._bg_ducking = bool(bg_ducking)
            self._sfx_volume = float(sfx_volume)
            self._lb_volume = float(loopback_volume)
            self._lb_ducking = bool(loopback_ducking)

    # --- Audio file decoding helper ---

    @staticmethod
    def _decode_audio_48k(file_path: str) -> Tuple[str, np.ndarray]:
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"Файл не найден: {path}")
        try:
            data, sr = sf.read(str(path), dtype="float32", always_2d=True)
            mono = np.mean(data, axis=1).astype(np.float32)
            if sr != MIXER_SR:
                mono = _resample_mono(mono, int(sr), MIXER_SR)
        except Exception:
            import librosa

            mono, _ = librosa.load(str(path), sr=MIXER_SR, mono=True)
            mono = np.asarray(mono, dtype=np.float32)
        peak = float(np.max(np.abs(mono))) if mono.size else 0.0
        if peak > 0.95:
            mono *= 0.95 / peak
        return path.name, mono

    # --- Background / Beat track controls ---

    @property
    def bg_playing(self) -> bool:
        with self._lock:
            return self._bg_playing

    @property
    def bg_path(self) -> str:
        with self._lock:
            return self._bg_path

    def load_bg_audio(self, file_path: str) -> Tuple[str, float]:
        """Load WAV/MP3/OGG/FLAC into RAM resampled to 48 kHz mono. Returns (filename, duration_sec)."""
        name, mono = self._decode_audio_48k(file_path)
        with self._lock:
            self._bg_path = str(Path(file_path))
            self._bg_track = mono
            self._bg_pos = 0
        return name, float(mono.size) / float(MIXER_SR)

    # --- Soundboard / SFX controls ---

    @property
    def sfx_playing(self) -> bool:
        with self._lock:
            return bool(self._active_sfx)

    def _cache_sfx_put(self, key: str, mtime: float, mono: np.ndarray) -> None:
        self._sfx_cache[key] = (mtime, mono)
        self._sfx_cache.move_to_end(key)
        while len(self._sfx_cache) > self._sfx_cache_max:
            self._sfx_cache.popitem(last=False)

    def evict_sfx(self, file_path: str) -> None:
        """Remove a deleted/replaced soundboard clip from RAM cache."""
        if not file_path:
            return
        with self._lock:
            self._sfx_cache.pop(str(Path(file_path)), None)

    def preload_sfx(self, file_path: str) -> Tuple[str, float]:
        """Decode and cache a soundboard clip in RAM for instant (<5ms) playback."""
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"Файл не найден: {path}")
        key = str(path)
        mtime = path.stat().st_mtime
        with self._lock:
            cached = self._sfx_cache.get(key)
            if cached is not None and cached[0] == mtime:
                self._sfx_cache.move_to_end(key)
                return path.name, float(cached[1].size) / float(MIXER_SR)
        name, mono = self._decode_audio_48k(key)
        with self._lock:
            self._cache_sfx_put(key, mtime, mono)
        return name, float(mono.size) / float(MIXER_SR)

    def play_sfx(self, file_path: str, overlap: bool = False) -> Tuple[str, float]:
        """Play a soundboard sound immediately into ZhanulMicro + monitor."""
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"Файл не найден: {path}")
        key = str(path)
        mtime = path.stat().st_mtime
        mono: Optional[np.ndarray] = None
        with self._lock:
            cached = self._sfx_cache.get(key)
            if cached is not None and cached[0] == mtime:
                self._sfx_cache.move_to_end(key)
                mono = cached[1]
        if mono is None:
            _, mono = self._decode_audio_48k(key)
            with self._lock:
                self._cache_sfx_put(key, mtime, mono)
        with self._lock:
            if not overlap:
                self._active_sfx.clear()
            if mono.size > 0:
                self._active_sfx.append((mono, 0))
        self._ensure_mixer_started()
        return path.name, float(mono.size) / float(MIXER_SR)

    def stop_sfx(self) -> None:
        with self._lock:
            self._active_sfx.clear()

    # --- Per-window WASAPI Process Loopback controls ---

    @property
    def loopback_running(self) -> bool:
        cap = self._lb_capturer
        return bool(cap is not None and cap.is_running)

    @property
    def loopback_label(self) -> str:
        cap = self._lb_capturer
        return cap.target_label if cap is not None and cap.is_running else ""

    def _push_loopback_chunk(self, mono_48k: np.ndarray) -> None:
        if mono_48k.size == 0:
            return
        with self._lock:
            self._lb_queue.append(mono_48k)
            self._lb_samples += int(mono_48k.size)
            # Keep latency tightly bounded (~100 ms max) by dropping stale oldest packets
            max_buffered = int(MIXER_SR * 0.12)
            while self._lb_samples > max_buffered and len(self._lb_queue) > 1:
                old = self._lb_queue.popleft()
                self._lb_samples -= int(old.size)

    def start_loopback(self, target_pid: int, label: str = "", on_error=None) -> None:
        """Start capturing a specific Windows window/process tree into KokoroMicro (no headphone echo)."""
        from app.app_loopback import ProcessLoopbackCapturer

        self.stop_loopback()
        cap = ProcessLoopbackCapturer(
            on_audio=self._push_loopback_chunk,
            on_error=on_error,
        )
        cap.start(target_pid, label=label)
        self._lb_capturer = cap
        self._ensure_mixer_started()

    def stop_loopback(self) -> None:
        cap = self._lb_capturer
        self._lb_capturer = None
        if cap is not None:
            try:
                cap.stop()
            except Exception:
                pass
        with self._lock:
            self._lb_queue.clear()
            self._lb_samples = 0

    # --- Live Mic-Output Preview & Real-Time Spectrum Meter ---

    @property
    def mic_preview(self) -> bool:
        with self._lock:
            return self._mic_preview

    def set_mic_preview(self, enabled: bool) -> None:
        """Route the exact final KokoroMicro mix into headphones so the user can audition mic output."""
        with self._lock:
            new_val = bool(enabled)
            if new_val != self._mic_preview:
                self._mic_preview = new_val
                if new_val and not self._monitor_enabled:
                    self._device_rev += 1

    def set_meter_enabled(self, enabled: bool) -> None:
        """Enable or disable 50 Hz FFT spectrum computation (skip when UI/overlay are hidden)."""
        with self._lock:
            val = bool(enabled)
            self._meter_enabled = val
            if not val:
                self._meter_bands = (0.0,) * 20
                self._meter_peak_db = -60.0
                self._meter_active = False

    def get_meter_snapshot(self) -> Tuple[Tuple[float, ...], float, bool]:
        """Return (20 normalized FFT bands 0..1, peak_dbfs, has_signal) for the live UI equalizer."""
        with self._lock:
            return self._meter_bands, self._meter_peak_db, self._meter_active

    def clear_bg_audio(self) -> None:
        with self._lock:
            self._bg_playing = False
            self._bg_track = None
            self._bg_path = ""
            self._bg_pos = 0

    def start_bg(self, restart: bool = True) -> bool:
        with self._lock:
            if self._bg_track is None or self._bg_track.size == 0:
                return False
            if restart:
                self._bg_pos = 0
            self._bg_playing = True
        self._ensure_mixer_started()
        return True

    def stop_bg(self) -> None:
        with self._lock:
            self._bg_playing = False
            self._bg_pos = 0

    # --- Voice channel controls ---

    def stop(self) -> None:
        """Stop ONLY the Kokoro TTS voice channel (keeps background beat running)."""
        with self._lock:
            if self._active_voice_done is not None:
                self._active_voice_done.set()
            self._active_voice = None
            self._active_voice_pos = 0
            self._active_voice_done = None
            while self._voice_queue:
                _, _, ev = self._voice_queue.popleft()
                ev.set()

    def stop_all(self) -> None:
        self.stop()
        self.stop_bg()
        self.stop_sfx()
        self.stop_loopback()

    def shutdown(self) -> None:
        self._shutdown = True
        self.stop_all()
        if self._mixer_thread and self._mixer_thread.is_alive():
            self._mixer_thread.join(timeout=1.5)

    def push_voice(
        self,
        audio: np.ndarray,
        sample_rate: int,
        mic_device_name: str = "",
        mic_volume: float = 1.0,
        monitor_enabled: bool = True,
        monitor_device_name: str = "",
        monitor_volume: float = 0.85,
        add_tail: bool = False,
    ) -> threading.Event:
        """Non-blocking push of a voice chunk into the gapless mixer. Returns completion Event."""
        done_ev = threading.Event()
        if audio.size == 0:
            done_ev.set()
            return done_ev
        buf = _resample_mono(audio, int(sample_rate), MIXER_SR)
        if add_tail:
            tail = np.zeros(int(MIXER_SR * 0.05), dtype=np.float32)
            buf = np.concatenate([buf, tail])

        with self._lock:
            dev_changed = (
                mic_device_name != self._mic_device_name
                or monitor_device_name != self._monitor_device_name
            )
            self._mic_device_name = mic_device_name
            self._mic_volume = float(mic_volume)
            self._monitor_enabled = bool(monitor_enabled)
            self._monitor_device_name = monitor_device_name
            self._monitor_volume = float(monitor_volume)
            if dev_changed:
                self._device_rev += 1
            self._voice_queue.append((buf, 0, done_ev))

        self._ensure_mixer_started()
        return done_ev

    def play(
        self,
        audio: np.ndarray,
        sample_rate: int,
        mic_device_name: str = "",
        mic_volume: float = 1.0,
        monitor_enabled: bool = True,
        monitor_device_name: str = "",
        monitor_volume: float = 0.85,
    ) -> None:
        """Queue a synthesized voice buffer into the live mixer and wait until spoken or stopped."""
        done_ev = self.push_voice(
            audio,
            sample_rate,
            mic_device_name=mic_device_name,
            mic_volume=mic_volume,
            monitor_enabled=monitor_enabled,
            monitor_device_name=monitor_device_name,
            monitor_volume=monitor_volume,
            add_tail=True,
        )
        done_ev.wait()

    # --- Internal real-time mixer loop ---

    def _ensure_mixer_started(self) -> None:
        with self._lock:
            if self._mixer_running:
                return
            self._mixer_running = True
            self._mixer_thread = threading.Thread(target=self._mixer_loop, daemon=True)
            self._mixer_thread.start()

    def _resolve_devices(self) -> Tuple[Optional[int], int, Optional[int], int, int]:
        outputs = list_output_devices()
        with self._lock:
            mic_name = self._mic_device_name
            mon_enabled = self._monitor_enabled or self._mic_preview
            mon_name = self._monitor_device_name

        mic_dev = find_device_by_name(mic_name, outputs)
        if mic_dev is None:
            _, detected, _ = detect_virtual_mic_status()
            mic_dev = detected

        mic_idx = mic_dev.index if mic_dev is not None else None
        mic_ch = min(2, max(1, mic_dev.max_output_channels)) if mic_dev is not None else 2

        mon_idx: Optional[int] = None
        mon_sr = MIXER_SR
        mon_ch = 2
        if mon_enabled:
            mon_dev = find_device_by_name(mon_name, outputs) if mon_name else None
            if mon_dev is None:
                try:
                    def_idx = sd.default.device[1]
                    if def_idx is not None and def_idx >= 0:
                        def_info = sd.query_devices(def_idx, "output")
                        mon_dev = find_device_by_name(def_info["name"], outputs)
                        if mon_dev is None and (mic_dev is None or def_info["name"] != mic_dev.name):
                            mon_idx = int(def_idx)
                            mon_sr = int(def_info["default_samplerate"]) or MIXER_SR
                            mon_ch = min(2, max(1, int(def_info["max_output_channels"])))
                except Exception:
                    mon_dev = None
            if mon_dev is not None:
                if mic_dev is None or mon_dev.name != mic_dev.name:
                    mon_idx = mon_dev.index
                    mon_sr = int(mon_dev.default_samplerate) or MIXER_SR
                    mon_ch = min(2, max(1, mon_dev.max_output_channels))

        if mic_idx is not None and mon_idx == mic_idx:
            mon_idx = None

        return mic_idx, mic_ch, mon_idx, mon_sr, mon_ch

    def _pull_voice_block(self) -> Tuple[np.ndarray, bool]:
        out = np.zeros(BLOCK_SIZE, dtype=np.float32)
        filled = 0
        had_voice = False
        while filled < BLOCK_SIZE:
            if self._active_voice is None:
                if not self._voice_queue:
                    break
                buf, pos, ev = self._voice_queue.popleft()
                self._active_voice = buf
                self._active_voice_pos = pos
                self._active_voice_done = ev
            had_voice = True
            rem = self._active_voice.size - self._active_voice_pos
            need = BLOCK_SIZE - filled
            take = min(rem, need)
            out[filled : filled + take] = self._active_voice[
                self._active_voice_pos : self._active_voice_pos + take
            ]
            self._active_voice_pos += take
            filled += take
            if self._active_voice_pos >= self._active_voice.size:
                if self._active_voice_done is not None:
                    self._active_voice_done.set()
                self._active_voice = None
                self._active_voice_pos = 0
                self._active_voice_done = None
        return out, had_voice

    def _pull_bg_block(self) -> Tuple[np.ndarray, bool]:
        if not self._bg_playing or self._bg_track is None or self._bg_track.size == 0:
            return np.zeros(BLOCK_SIZE, dtype=np.float32), False
        out = np.zeros(BLOCK_SIZE, dtype=np.float32)
        filled = 0
        track = self._bg_track
        while filled < BLOCK_SIZE:
            rem = track.size - self._bg_pos
            if rem <= 0:
                if self._bg_loop:
                    self._bg_pos = 0
                    rem = track.size
                else:
                    self._bg_playing = False
                    self._bg_pos = 0
                    break
            take = min(rem, BLOCK_SIZE - filled)
            out[filled : filled + take] = track[self._bg_pos : self._bg_pos + take]
            self._bg_pos += take
            filled += take
        return out, True

    def _pull_sfx_block(self) -> Tuple[np.ndarray, bool]:
        if not self._active_sfx:
            return np.zeros(BLOCK_SIZE, dtype=np.float32), False
        out = np.zeros(BLOCK_SIZE, dtype=np.float32)
        still_active: List[Tuple[np.ndarray, int]] = []
        had_sfx = False
        for buf, pos in self._active_sfx:
            rem = buf.size - pos
            if rem <= 0:
                continue
            take = min(rem, BLOCK_SIZE)
            out[:take] += buf[pos : pos + take]
            had_sfx = True
            new_pos = pos + take
            if new_pos < buf.size:
                still_active.append((buf, new_pos))
        self._active_sfx = still_active
        return out, had_sfx

    def _pull_loopback_block(self) -> Tuple[np.ndarray, bool]:
        if not self._lb_queue:
            return np.zeros(BLOCK_SIZE, dtype=np.float32), False
        out = np.zeros(BLOCK_SIZE, dtype=np.float32)
        filled = 0
        had_lb = False
        while filled < BLOCK_SIZE and self._lb_queue:
            head = self._lb_queue[0]
            need = BLOCK_SIZE - filled
            if head.size <= need:
                self._lb_queue.popleft()
                out[filled : filled + head.size] = head
                filled += int(head.size)
                self._lb_samples -= int(head.size)
            else:
                out[filled : filled + need] = head[:need]
                self._lb_queue[0] = head[need:]
                filled += need
                self._lb_samples -= need
            had_lb = True
        if self._lb_samples < 0:
            self._lb_samples = 0
        return out, had_lb

    def _mixer_loop(self) -> None:
        # Protect real-time audio mixer thread from Smart CPU synthesis pinning/throttling
        try:
            from app.cpu_scheduler import get_cpu_scheduler
            get_cpu_scheduler().register_protected_current_thread()
        except Exception:
            pass
        # Outer reconnect loop supports 24/7 keep-alive on KokoroMicro Input and seamless device changes
        rng = np.random.default_rng()
        dither_len = MIXER_SR  # 48000 samples (1s circular -100 dBFS dither buffer)
        dither_buf = rng.uniform(-1e-5, 1e-5, size=dither_len).astype(np.float32)
        dither_buf.setflags(write=False)
        dither_pos = 0
        zero_block = np.zeros(BLOCK_SIZE, dtype=np.float32)
        zero_block.setflags(write=False)
        hann = np.hanning(BLOCK_SIZE).astype(np.float32)
        # Precompute 20 logarithmic frequency band bin ranges (60 Hz .. 14 kHz) for rfft(960 @ 48 kHz)
        freqs = np.fft.rfftfreq(BLOCK_SIZE, d=1.0 / float(MIXER_SR))
        edges = np.geomspace(60.0, 14000.0, 21)
        band_slices: List[Tuple[int, int]] = []
        for bi in range(20):
            i0 = int(np.searchsorted(freqs, edges[bi], side="left"))
            i1 = int(np.searchsorted(freqs, edges[bi + 1], side="right"))
            if i1 <= i0:
                i1 = min(i0 + 1, freqs.size)
            band_slices.append((min(i0, freqs.size - 1), min(i1, freqs.size)))
        try:
            while not self._shutdown:
                mic_stream = None
                mon_queue: Optional["queue.Queue[Optional[np.ndarray]]"] = None
                mon_thread: Optional[threading.Thread] = None

                mon_failed = False

                mon_stop_ev: Optional[threading.Event] = None

                def _start_mon(m_idx: int, m_sr: int, m_ch: int):
                    q: "queue.Queue[Optional[np.ndarray]]" = queue.Queue(maxsize=64)
                    stop_ev = threading.Event()

                    def _mon_writer() -> None:
                        nonlocal mon_failed
                        try:
                            from app.cpu_scheduler import get_cpu_scheduler
                            get_cpu_scheduler().register_protected_current_thread()
                        except Exception:
                            pass
                        stream = None
                        try:
                            stream = sd.OutputStream(
                                samplerate=m_sr,
                                device=m_idx,
                                channels=m_ch,
                                dtype="float32",
                                blocksize=0,
                            )
                            stream.start()
                            while not stop_ev.is_set():
                                try:
                                    blk = q.get(timeout=0.15)
                                except queue.Empty:
                                    continue
                                if blk is None or stop_ev.is_set():
                                    break
                                stream.write(blk)
                        except Exception as exc:
                            mon_failed = True
                            print(f"[AudioRouter] Monitor stream error: {exc}")
                        finally:
                            if stream is not None:
                                try:
                                    stream.stop()
                                    stream.close()
                                except Exception:
                                    pass

                    t = threading.Thread(target=_mon_writer, daemon=True)
                    t.start()
                    return q, t, stop_ev

                def _stop_mon() -> None:
                    nonlocal mon_queue, mon_thread, mon_stop_ev
                    if mon_stop_ev is not None:
                        mon_stop_ev.set()
                    if mon_queue is not None:
                        while not mon_queue.empty():
                            try:
                                mon_queue.get_nowait()
                            except queue.Empty:
                                break
                        try:
                            mon_queue.put_nowait(None)
                        except Exception:
                            pass
                    if mon_thread is not None:
                        mon_thread.join(timeout=1.0)
                    mon_queue = None
                    mon_thread = None
                    mon_stop_ev = None

                should_reconnect = False
                do_pa_refresh = False
                pa_cbs: List[Callable[[], None]] = []
                try:
                    with self._lock:
                        cur_rev = self._device_rev
                        keepalive_on = self._keepalive
                        if self._need_pa_refresh:
                            do_pa_refresh = True
                            self._need_pa_refresh = False
                            pa_cbs = list(self._pa_refresh_cbs)
                            self._pa_refresh_cbs.clear()
                    if do_pa_refresh:
                        refresh_audio_devices()
                        do_pa_refresh = False
                        for cb in pa_cbs:
                            try:
                                cb()
                            except Exception:
                                pass
                        pa_cbs.clear()
                    last_win_spk = _get_windows_default_speaker_id()
                    mic_idx, mic_ch, mon_idx, mon_sr, mon_ch = self._resolve_devices()

                    # Open primary pacing stream (KokoroMicro Input, or fallback to monitor if no virtual mic)
                    has_virtual_mic = mic_idx is not None
                    primary_idx = mic_idx
                    primary_sr = MIXER_SR
                    primary_ch = mic_ch
                    if primary_idx is None:
                        primary_idx = mon_idx
                        primary_sr = mon_sr
                        primary_ch = mon_ch
                        mon_idx = None

                    primary_resampler = _ContinuousResampler(MIXER_SR, primary_sr)
                    mon_resampler = _ContinuousResampler(MIXER_SR, mon_sr)

                    if primary_idx is not None:
                        dev_info = sd.query_devices(primary_idx, "output")
                        primary_sr = int(dev_info["default_samplerate"]) or MIXER_SR
                        primary_resampler = _ContinuousResampler(MIXER_SR, primary_sr)
                        mic_stream = sd.OutputStream(
                            samplerate=primary_sr,
                            device=primary_idx,
                            channels=primary_ch,
                            dtype="float32",
                            blocksize=0,
                        )
                        mic_stream.start()
                    else:
                        break

                    idle_blocks = 0
                    mon_idle_blocks = 0
                    spk_poll_blocks = 0
                    while not self._shutdown:
                        with self._lock:
                            v_blk, has_v = self._pull_voice_block()
                            b_blk, has_b = self._pull_bg_block()
                            s_blk, has_s = self._pull_sfx_block()
                            l_blk, has_l = self._pull_loopback_block()
                            mic_vol = self._mic_volume
                            voice_db = self._voice_gain_db
                            mon_vol = self._monitor_volume
                            mon_on = self._monitor_enabled
                            mon_name_cfg = self._monitor_device_name
                            bg_vol = self._bg_volume
                            bg_duck = self._bg_ducking
                            sfx_vol = self._sfx_volume
                            lb_vol = self._lb_volume
                            lb_duck = self._lb_ducking
                            mic_preview = self._mic_preview
                            meter_enabled = self._meter_enabled
                            keepalive_on = self._keepalive
                            if self._device_rev != cur_rev:
                                should_reconnect = True
                                break

                        # Auto-detect hot-plugged headphones or changed Windows default output (~every 2s or on monitor error)
                        spk_poll_blocks += 1
                        if mon_failed or ((mon_on or mic_preview) and not mon_name_cfg and spk_poll_blocks >= 100):
                            spk_poll_blocks = 0
                            cur_win_spk = _get_windows_default_speaker_id()
                            if mon_failed or (cur_win_spk and last_win_spk and cur_win_spk != last_win_spk):
                                with self._lock:
                                    self._need_pa_refresh = True
                                should_reconnect = True
                                break

                        active_mon = has_v or has_b or has_s
                        active_mic = active_mon or has_l
                        want_mon_audio = (mon_on and active_mon) or (mic_preview and active_mic)
                        if not active_mic:
                            idle_blocks += 1
                            if not (keepalive_on and has_virtual_mic):
                                if idle_blocks >= 22:  # ~440ms idle
                                    break
                        else:
                            idle_blocks = 0

                        if not want_mon_audio:
                            mon_idle_blocks += 1
                            # Close headphone monitor lazily after ~1.2s idle so headphones stay free
                            if mon_queue is not None and mon_idle_blocks >= 60:
                                _stop_mon()
                        else:
                            mon_idle_blocks = 0

                        # Apply dedicated voice dB pre-amp (+dB / -dB) before mixing
                        if has_v and abs(voice_db) >= 0.1:
                            v_blk = _soft_limit(
                                v_blk * float(10.0 ** (voice_db / 20.0)),
                                threshold=0.78,
                                ceiling=0.98,
                            )

                        # Smooth ducking envelopes when voice speaks over background beat or window broadcast
                        target_duck = 0.42 if (has_v and has_b and bg_duck) else 1.0
                        self._duck_env += (target_duck - self._duck_env) * 0.25
                        bg_scaled = b_blk * (bg_vol * self._duck_env)
                        sfx_scaled = s_blk * sfx_vol

                        target_lb_duck = 0.35 if (has_v and has_l and lb_duck) else 1.0
                        self._lb_duck_env += (target_lb_duck - self._lb_duck_env) * 0.25
                        lb_scaled = l_blk * (lb_vol * self._lb_duck_env)

                        if active_mic:
                            mic_mix = _soft_limit(v_blk * mic_vol + bg_scaled + sfx_scaled + lb_scaled)
                            if meter_enabled:
                                peak_val = float(np.max(np.abs(mic_mix)))
                                if peak_val > 1e-4:
                                    spec = np.abs(np.fft.rfft(mic_mix * hann)) * (2.0 / float(BLOCK_SIZE))
                                    bands_out = []
                                    for bi, (i0, i1) in enumerate(band_slices):
                                        # Band energy (RSS across bins) + gentle high-frequency tilt for lively music/voice response
                                        b_energy = float(np.sqrt(np.sum(spec[i0:i1] ** 2)))
                                        tilt = 1.0 + 0.08 * bi
                                        db_b = 20.0 * math.log10(b_energy * tilt + 1e-6)
                                        norm_b = max(0.0, min(1.0, (db_b + 58.0) / 46.0))
                                        bands_out.append(norm_b)
                                    peak_db = max(-60.0, 20.0 * math.log10(peak_val + 1e-6))
                                    with self._lock:
                                        self._meter_bands = tuple(bands_out)
                                        self._meter_peak_db = peak_db
                                        self._meter_active = True
                                elif self._meter_active:
                                    with self._lock:
                                        self._meter_bands = (0.0,) * 20
                                        self._meter_peak_db = -60.0
                                        self._meter_active = False
                        else:
                            # Ultra-quiet -100 dBFS dither keeps VB-Cable clock alive for Discord (fixes Error 3002)
                            # without ever triggering any noise gate or being audible!
                            dither_end = dither_pos + BLOCK_SIZE
                            if dither_end <= dither_len:
                                mic_mix = dither_buf[dither_pos:dither_end]
                                dither_pos = 0 if dither_end == dither_len else dither_end
                            else:
                                mic_mix = np.roll(dither_buf, -dither_pos)[:BLOCK_SIZE]
                                dither_pos = dither_end % dither_len
                            if meter_enabled and self._meter_active:
                                with self._lock:
                                    self._meter_bands = (0.0,) * 20
                                    self._meter_peak_db = -60.0
                                    self._meter_active = False

                        if mic_preview and active_mic:
                            # Audition mode: play the exact KokoroMicro output mix in headphones!
                            preview_gain = min(max(mon_vol, 0.25), 1.5)
                            mon_mix = _soft_limit(mic_mix * preview_gain)
                        elif mon_on and active_mon:
                            # Normal mode: voice + beat + sfx (window loopback excluded to avoid headphone echo)
                            mon_mix = _soft_limit(
                                v_blk * mon_vol
                                + (bg_scaled + sfx_scaled) * min(mon_vol, 1.5)
                            )
                        else:
                            mon_mix = zero_block

                        if mon_idx is not None and (mon_on or mic_preview) and (want_mon_audio or mon_queue is not None):
                            if mon_queue is None and want_mon_audio:
                                mon_resampler = _ContinuousResampler(MIXER_SR, mon_sr)
                                mon_queue, mon_thread, mon_stop_ev = _start_mon(mon_idx, mon_sr, mon_ch)
                            if mon_queue is not None:
                                m_res = mon_resampler.process(mon_mix)
                                if m_res.size > 0:
                                    m_out = _to_channels(m_res, mon_ch)
                                    try:
                                        mon_queue.put_nowait(m_out)
                                    except queue.Full:
                                        pass
                        elif not (mon_on or mic_preview) and mon_queue is not None:
                            _stop_mon()

                        p_mix = mic_mix if has_virtual_mic else mon_mix
                        p_res = primary_resampler.process(p_mix)
                        if p_res.size > 0:
                            mic_stream.write(_to_channels(p_res, primary_ch))
                except Exception as exc:
                    print(f"[AudioRouter] Mixer error: {exc}")
                    with self._lock:
                        should_reconnect = self._keepalive and not self._shutdown
                    if should_reconnect:
                        time.sleep(0.5)
                finally:
                    _stop_mon()
                    if mic_stream is not None:
                        try:
                            mic_stream.stop()
                            mic_stream.close()
                        except Exception:
                            pass

                if not should_reconnect:
                    break
        finally:
            with self._lock:
                self._mixer_running = False
                # Signal any lingering waiter events
                if self._active_voice_done is not None:
                    self._active_voice_done.set()
                    self._active_voice = None
                    self._active_voice_done = None
                # If new audio arrived right as we closed, restart immediately
                if (self._voice_queue or self._bg_playing or self._active_sfx or self._lb_queue) and not self._shutdown:
                    self._mixer_running = True
                    self._mixer_thread = threading.Thread(target=self._mixer_loop, daemon=True)
                    self._mixer_thread.start()
