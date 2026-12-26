from __future__ import annotations

import functools
import math
from typing import List

import numpy as np

try:
    import soxr as _soxr
except ImportError:
    _soxr = None


def _high_shelf_sos(sample_rate: int, freq_hz: float, gain_db: float, q: float = 0.707) -> np.ndarray:
    """Compute a standard Audio EQ Cookbook 2nd-order high-shelf biquad filter (SOS)."""
    a = 10.0 ** (gain_db / 40.0)
    w0 = 2.0 * math.pi * freq_hz / float(sample_rate)
    cos_w0 = math.cos(w0)
    sin_w0 = math.sin(w0)
    alpha = sin_w0 / (2.0 * q)
    two_sqrt_a_alpha = 2.0 * math.sqrt(a) * alpha

    b0 = a * ((a + 1.0) + (a - 1.0) * cos_w0 + two_sqrt_a_alpha)
    b1 = -2.0 * a * ((a - 1.0) + (a + 1.0) * cos_w0)
    b2 = a * ((a + 1.0) + (a - 1.0) * cos_w0 - two_sqrt_a_alpha)
    a0 = (a + 1.0) - (a - 1.0) * cos_w0 + two_sqrt_a_alpha
    a1 = 2.0 * ((a - 1.0) - (a + 1.0) * cos_w0)
    a2 = (a + 1.0) - (a - 1.0) * cos_w0 - two_sqrt_a_alpha

    return np.array([[b0 / a0, b1 / a0, b2 / a0, 1.0, a1 / a0, a2 / a0]], dtype=np.float64)


@functools.lru_cache(maxsize=8)
def _pv_constants(n_fft: int, hop: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    window = np.hanning(n_fft).astype(np.float32)
    w2 = window * window
    omega = (2.0 * np.pi * hop / float(n_fft)) * np.arange(n_fft // 2 + 1, dtype=np.float64)
    return window, w2, omega


def _phase_vocoder_stretch(y: np.ndarray, rate: float, n_fft: int = 1024, hop: int = 256) -> np.ndarray:
    """Fast vectorized STFT phase vocoder time-stretch (rate > 1 speeds up / shortens)."""
    arr = np.asarray(y, dtype=np.float32)
    if abs(rate - 1.0) < 1e-3 or arr.size < n_fft:
        return arr

    window, w2, omega = _pv_constants(n_fft, hop)
    pad = n_fft // 2
    y_pad = np.pad(arr, (pad, pad), mode="reflect")
    n_frames = 1 + (len(y_pad) - n_fft) // hop
    if n_frames < 2:
        return arr

    stride = y_pad.strides[0]
    frames = (
        np.lib.stride_tricks.as_strided(
            y_pad, shape=(n_frames, n_fft), strides=(hop * stride, stride)
        )
        * window[None, :]
    )
    spec = np.fft.rfft(frames, axis=1)

    target_len = max(1, int(round(arr.size / float(rate))))
    n_out_frames = max(2, int(round(target_len / float(hop))) + 1)
    time_steps = np.linspace(0.0, float(n_frames - 1), n_out_frames, dtype=np.float64)

    i0 = np.minimum(time_steps.astype(np.int64), n_frames - 1)
    i1 = np.minimum(i0 + 1, n_frames - 1)
    frac = (time_steps - i0).astype(np.float32)[:, None]

    mag_all = np.abs(spec)
    ang_all = np.angle(spec).astype(np.float64)
    mag = (1.0 - frac) * mag_all[i0] + frac * mag_all[i1]

    dphi = ang_all[i1] - ang_all[i0] - omega[None, :]
    dphi -= 2.0 * np.pi * np.round(dphi / (2.0 * np.pi))
    phase_acc = ang_all[0][None, :] + np.cumsum(omega[None, :] + dphi, axis=0)
    two_pi = 2.0 * np.pi
    p32 = ((phase_acc + np.pi) % two_pi - np.pi).astype(np.float32, copy=False)

    out_spec = np.empty(mag.shape, dtype=np.complex64)
    out_spec.real = mag * np.cos(p32)
    out_spec.imag = mag * np.sin(p32)
    inv_frames = np.fft.irfft(out_spec, n=n_fft, axis=1).astype(np.float32, copy=False)
    inv_frames *= window[None, :]

    out_len = (n_out_frames - 1) * hop + n_fft
    out = np.zeros(out_len, dtype=np.float32)
    norm = np.zeros(out_len, dtype=np.float32)

    if n_fft % hop == 0:
        ratio = n_fft // hop
        for k in range(ratio):
            sub = inv_frames[k::ratio]
            cnt = sub.shape[0]
            if cnt == 0:
                continue
            start = k * hop
            end = start + cnt * n_fft
            out[start:end].reshape(cnt, n_fft)[:] += sub
            norm[start:end].reshape(cnt, n_fft)[:] += w2
    else:
        for i in range(n_out_frames):
            pos = i * hop
            out[pos : pos + n_fft] += inv_frames[i]
            norm[pos : pos + n_fft] += w2

    mask = norm > 1e-6
    out[mask] /= norm[mask]
    start_trim = min(pad, max(0, out.size - target_len))
    return out[start_trim : start_trim + target_len].astype(np.float32, copy=False)


def _resample_pitch(audio: np.ndarray, sample_rate: int, factor: float) -> np.ndarray:
    dst_sr = max(4000, int(round(sample_rate / factor)))
    if _soxr is not None:
        if dst_sr == int(sample_rate):
            return np.asarray(audio, dtype=np.float32)
        return _soxr.resample(audio, int(sample_rate), dst_sr, quality="HQ").astype(
            np.float32, copy=False
        )
    up = 100
    down = max(25, int(round(100 * factor)))
    from scipy.signal import resample_poly

    g = math.gcd(up, down)
    return resample_poly(audio, up // g, down // g).astype(np.float32, copy=False)


def apply_brightness(audio: np.ndarray, sample_rate: int, brightness: float) -> np.ndarray:
    """Apply high-shelf timbre EQ (-5..+5 -> -7.5 dB .. +7.5 dB at 3.2 kHz)."""
    if abs(brightness) < 0.1 or audio.size == 0:
        return np.asarray(audio, dtype=np.float32)
    from scipy.signal import sosfilt

    gain_db = float(np.clip(brightness, -6.0, 6.0)) * 1.5
    sos = _high_shelf_sos(sample_rate, freq_hz=3200.0, gain_db=gain_db)
    return sosfilt(sos, audio.astype(np.float64)).astype(np.float32)


def _soft_clip(
    audio: np.ndarray,
    threshold: float = 0.85,
    ceiling: float = 0.95,
    *,
    inplace: bool = False,
) -> np.ndarray:
    arr = np.asarray(audio, dtype=np.float32)
    if arr.size == 0:
        return arr
    if float(arr.max()) <= threshold and float(arr.min()) >= -threshold:
        return arr
    ax = np.abs(arr)
    over = ax > threshold
    out = arr if inplace else arr.copy()
    span = max(1e-4, ceiling - threshold)
    vals = out[over]
    out[over] = np.sign(vals) * (
        threshold + span * np.tanh((ax[over] - threshold) / span)
    )
    return out


soft_limit = _soft_clip


def normalize_voice_level(audio: np.ndarray, target_rms: float = 0.14) -> np.ndarray:
    if audio.size == 0:
        return audio.astype(np.float32, copy=False)
    out = np.asarray(audio, dtype=np.float32).copy()
    if not np.isfinite(out).all():
        out = np.nan_to_num(out, nan=0.0, posinf=0.0, neginf=0.0)
    rms = math.sqrt(float(np.dot(out, out)) / float(out.size))
    if rms > 1e-4:
        gain = min(target_rms / rms, 4.0)
        out *= gain
    peak = float(np.max(np.abs(out)))
    if peak > 0.95:
        out *= 0.95 / peak
    return out


class StreamingLeveler:
    """Zero-latency click-free vocal leveler matching `normalize_voice_level(target_rms=0.14)`."""

    def __init__(
        self,
        sample_rate: int = 24000,
        *,
        target_rms: float = 0.14,
        init_gain: float = 1.15,
        min_gain: float = 0.85,
        max_gain: float = 3.6,
        ramp_sec: float = 0.015,
    ) -> None:
        self.sample_rate = max(4000, int(sample_rate))
        self.target_rms = float(target_rms)
        self.min_gain = float(min_gain)
        self.max_gain = float(max_gain)
        self.gain = float(np.clip(init_gain, self.min_gain, self.max_gain))
        self.calibrated = False
        self._ramp_samples = max(64, int(round(self.sample_rate * max(0.005, ramp_sec))))
        self._min_active = max(240, int(round(self.sample_rate * 0.025)))

    def process(self, chunk: np.ndarray) -> np.ndarray:
        if chunk.size == 0:
            return chunk.astype(np.float32, copy=False)
        arr = np.asarray(chunk, dtype=np.float32)
        if not np.isfinite(arr).all():
            arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)

        prev_gain = self.gain
        new_gain = prev_gain
        abs_arr = np.abs(arr)
        peak = float(np.max(abs_arr))
        if peak > 1e-4:
            gate = 0.004
            active = arr[abs_arr >= gate]
            if active.size >= min(arr.size, self._min_active):
                act_rms = math.sqrt(float(np.dot(active, active)) / float(active.size))
                if act_rms > 1e-4:
                    desired = (self.target_rms * 1.15) / act_rms
                    desired = min(desired, 1.40 / peak)
                    desired = float(np.clip(desired, self.min_gain, self.max_gain))
                    if not self.calibrated:
                        if arr.size >= int(self.sample_rate * 0.25):
                            new_gain = desired
                        else:
                            new_gain = prev_gain + 0.85 * (desired - prev_gain)
                        self.calibrated = True
                    else:
                        alpha = 0.15 if desired >= prev_gain else 0.25
                        new_gain = prev_gain + alpha * (desired - prev_gain)
                    new_gain = float(np.clip(new_gain, self.min_gain, self.max_gain))

        if abs(new_gain - prev_gain) > 1e-3 and arr.size > 1:
            n_ramp = min(arr.size, self._ramp_samples)
            out = arr.astype(np.float32, copy=True)
            ramp = np.linspace(prev_gain, new_gain, n_ramp, dtype=np.float32)
            out[:n_ramp] *= ramp
            if n_ramp < arr.size:
                out[n_ramp:] *= new_gain
        else:
            out = (arr * new_gain).astype(np.float32, copy=False)

        self.gain = new_gain
        return _soft_clip(out, threshold=0.85, ceiling=0.95, inplace=True)


def apply_voice_fx(
    audio: np.ndarray,
    sample_rate: int,
    pitch_semitones: float = 0.0,
    brightness: float = 0.0,
    speed: float = 1.0,
    *,
    normalize: bool = True,
    clip: bool = True,
) -> np.ndarray:
    """Apply user voice customization (fused speed + pitch + timbre EQ + optional normalization)."""
    if audio.size == 0:
        return audio.astype(np.float32, copy=False)
    out = np.asarray(audio, dtype=np.float32)
    if not np.isfinite(out).all():
        out = np.nan_to_num(out, nan=0.0, posinf=0.0, neginf=0.0)

    speed_val = float(np.clip(speed, 0.5, 2.0))
    has_pitch = abs(pitch_semitones) >= 0.05
    factor = 2.0 ** (float(np.clip(pitch_semitones, -8.0, 8.0)) / 12.0) if has_pitch else 1.0
    pv_rate = speed_val / factor

    # Single fused phase-vocoder pass for BOTH speed and pitch (3x faster than chaining 2 PVs!)
    if abs(pv_rate - 1.0) >= 0.02:
        out = _phase_vocoder_stretch(out, rate=pv_rate)
    if has_pitch:
        out = _resample_pitch(out, sample_rate, factor)
    if abs(brightness) >= 0.1:
        out = apply_brightness(out, sample_rate, brightness)
    if normalize:
        return normalize_voice_level(out)
    if not np.isfinite(out).all():
        out = np.nan_to_num(out, nan=0.0, posinf=0.0, neginf=0.0)
    if not clip:
        return out.astype(np.float32, copy=False)
    return np.clip(out, -0.98, 0.98).astype(np.float32, copy=False)


class StreamingVoiceFx:
    """Overlap-add crossfaded streaming wrapper around fused `apply_voice_fx`.

    Emits processed audio macro-blocks immediately so speech playback starts without
    waiting for the full utterance to finish generating.
    """

    def __init__(
        self,
        sample_rate: int,
        speed: float = 1.0,
        pitch_semitones: float = 0.0,
        brightness: float = 0.0,
        block_sec: float = 0.64,
        first_block_sec: float = 0.50,
        xfade_sec: float = 0.03,
    ) -> None:
        self.sample_rate = max(4000, int(sample_rate))
        self.speed = float(np.clip(speed, 0.5, 2.0))
        self.pitch_semitones = float(pitch_semitones)
        self.brightness = float(brightness)
        self.block_samples = max(1024, int(round(self.sample_rate * max(0.25, block_sec))))
        self.first_block_samples = max(
            1024, int(round(self.sample_rate * max(0.25, first_block_sec)))
        )
        self.xfade_samples = max(128, int(round(self.sample_rate * max(0.01, xfade_sec))))
        # Match raw carry window to the exact timeline span of xfade_samples after time-stretch
        carry_from_xfade = int(round(self.xfade_samples * self.speed))
        self._carry_raw_samples = min(self.block_samples // 2, carry_from_xfade)
        self._raw_buf: np.ndarray = np.zeros(0, dtype=np.float32)
        self._raw_carry: np.ndarray = np.zeros(0, dtype=np.float32)
        self._prev_tail: np.ndarray = np.zeros(0, dtype=np.float32)
        self._emitted_any: bool = False
        self._leveler = StreamingLeveler(
            self.sample_rate,
            target_rms=0.14,
            init_gain=1.25,
            min_gain=0.85,
            max_gain=4.0,
        )

    def _run_fx(self, data: np.ndarray, *, normalize: bool) -> np.ndarray:
        return apply_voice_fx(
            data,
            self.sample_rate,
            pitch_semitones=self.pitch_semitones,
            brightness=self.brightness,
            speed=self.speed,
            normalize=normalize,
            clip=normalize,
        )

    @staticmethod
    def _crossfade(prev_tail: np.ndarray, head: np.ndarray) -> np.ndarray:
        n = min(prev_tail.size, head.size)
        if n <= 0:
            return head
        fade = 0.5 * (1.0 - np.cos(np.pi * np.linspace(0.0, 1.0, n, dtype=np.float32)))
        blended = prev_tail[-n:] * (1.0 - fade) + head[:n] * fade
        parts: List[np.ndarray] = []
        if prev_tail.size > n:
            parts.append(prev_tail[:-n])
        parts.append(blended)
        if head.size > n:
            parts.append(head[n:])
        return np.concatenate(parts).astype(np.float32, copy=False)

    def push(self, chunk: np.ndarray) -> List[np.ndarray]:
        arr = np.asarray(chunk, dtype=np.float32).reshape(-1)
        if arr.size == 0:
            return []
        self._raw_buf = arr if self._raw_buf.size == 0 else np.concatenate((self._raw_buf, arr))
        outputs: List[np.ndarray] = []

        while True:
            need = self.first_block_samples if not self._emitted_any else self.block_samples
            if self._raw_buf.size < need:
                break
            block = self._raw_buf[:need]
            self._raw_buf = self._raw_buf[need:]

            if not self._emitted_any:
                proc = self._leveler.process(self._run_fx(block, normalize=False))
                if proc.size > self.xfade_samples:
                    outputs.append(proc[: -self.xfade_samples])
                    self._prev_tail = proc[-self.xfade_samples :].copy()
                else:
                    outputs.append(proc)
                    self._prev_tail = np.zeros(0, dtype=np.float32)
                self._emitted_any = True
            else:
                seg = (
                    np.concatenate((self._raw_carry, block))
                    if self._raw_carry.size > 0
                    else block
                )
                proc = self._leveler.process(self._run_fx(seg, normalize=False))
                if proc.size > self.xfade_samples:
                    body = proc[: -self.xfade_samples]
                    new_tail = proc[-self.xfade_samples :].copy()
                else:
                    body = proc
                    new_tail = np.zeros(0, dtype=np.float32)
                if self._prev_tail.size > 0:
                    body = self._crossfade(self._prev_tail, body)
                outputs.append(body)
                self._prev_tail = new_tail

            c_len = min(self._carry_raw_samples, block.size)
            self._raw_carry = block[-c_len:].copy() if c_len > 0 else np.zeros(0, dtype=np.float32)

        return [o for o in outputs if o.size > 0]

    def flush(self) -> List[np.ndarray]:
        if not self._emitted_any:
            if self._raw_buf.size == 0:
                return []
            out = self._run_fx(self._raw_buf, normalize=True)
            self._raw_buf = np.zeros(0, dtype=np.float32)
            self._emitted_any = True
            return [out] if out.size > 0 else []

        outputs: List[np.ndarray] = []
        if self._raw_buf.size > 0:
            seg = (
                np.concatenate((self._raw_carry, self._raw_buf))
                if self._raw_carry.size > 0
                else self._raw_buf
            )
            proc = self._leveler.process(self._run_fx(seg, normalize=False))
            if self._prev_tail.size > 0:
                proc = self._crossfade(self._prev_tail, proc)
            if proc.size > 0:
                outputs.append(proc)
        elif self._prev_tail.size > 0:
            outputs.append(self._prev_tail)

        self._raw_buf = np.zeros(0, dtype=np.float32)
        self._raw_carry = np.zeros(0, dtype=np.float32)
        self._prev_tail = np.zeros(0, dtype=np.float32)
        return outputs
