from __future__ import annotations

import math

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


def _phase_vocoder_stretch(y: np.ndarray, rate: float, n_fft: int = 1024, hop: int = 256) -> np.ndarray:
    """Fast vectorized STFT phase vocoder time-stretch (rate > 1 speeds up / shortens)."""
    if abs(rate - 1.0) < 1e-3 or y.size < n_fft:
        return y.astype(np.float32)

    window = np.hanning(n_fft).astype(np.float32)
    # Pad edges so framing covers the full clip cleanly
    pad = n_fft // 2
    y_pad = np.pad(y.astype(np.float32), (pad, pad), mode="reflect")
    n_frames = 1 + (len(y_pad) - n_fft) // hop
    if n_frames < 2:
        return y.astype(np.float32)

    # Frame matrix: shape (n_frames, n_fft)
    idx = np.arange(n_fft)[None, :] + (np.arange(n_frames) * hop)[:, None]
    frames = y_pad[idx] * window[None, :]
    spec = np.fft.rfft(frames, axis=1)

    time_steps = np.arange(0.0, n_frames - 1, rate, dtype=np.float64)
    if time_steps.size < 2:
        return y.astype(np.float32)

    omega = 2.0 * np.pi * hop * np.arange(spec.shape[1]) / float(n_fft)
    phase_acc = np.angle(spec[0]).astype(np.float64)
    out_spec = np.empty((len(time_steps), spec.shape[1]), dtype=np.complex64)

    for out_i, t in enumerate(time_steps):
        i0 = int(t)
        frac = t - i0
        s0 = spec[i0]
        s1 = spec[min(i0 + 1, n_frames - 1)]
        mag = (1.0 - frac) * np.abs(s0) + frac * np.abs(s1)
        dphi = np.angle(s1) - np.angle(s0) - omega
        dphi -= 2.0 * np.pi * np.round(dphi / (2.0 * np.pi))
        phase_acc += omega + dphi
        out_spec[out_i] = mag * np.exp(1j * phase_acc)

    inv_frames = np.fft.irfft(out_spec, n=n_fft, axis=1).astype(np.float32) * window[None, :]
    out_len = (len(time_steps) - 1) * hop + n_fft
    out = np.zeros(out_len, dtype=np.float32)
    norm = np.zeros(out_len, dtype=np.float32)
    w2 = window ** 2
    for i in range(len(time_steps)):
        pos = i * hop
        out[pos : pos + n_fft] += inv_frames[i]
        norm[pos : pos + n_fft] += w2

    mask = norm > 1e-6
    out[mask] /= norm[mask]
    # Remove edge padding
    trim = min(pad, out.size // 4)
    return out[trim : max(trim + 1, out.size - trim)].astype(np.float32)


def shift_pitch(audio: np.ndarray, sample_rate: int, semitones: float) -> np.ndarray:
    """Shift pitch in semitones while preserving speech duration."""
    if abs(semitones) < 0.05 or audio.size == 0:
        return audio.astype(np.float32)
    semitones = float(np.clip(semitones, -8.0, 8.0))
    factor = 2.0 ** (semitones / 12.0)

    # Step 1: time-stretch by 1/factor, then resample by 1/factor to keep original duration
    stretched = _phase_vocoder_stretch(audio, rate=1.0 / factor)
    dst_sr = max(4000, int(round(sample_rate / factor)))
    if _soxr is not None:
        if dst_sr == int(sample_rate):
            return stretched.astype(np.float32)
        return _soxr.resample(stretched, int(sample_rate), dst_sr, quality="HQ").astype(np.float32)
    up = 100
    down = max(25, int(round(100 * factor)))
    from scipy.signal import resample_poly

    g = math.gcd(up, down)
    shifted = resample_poly(stretched, up // g, down // g).astype(np.float32)
    return shifted


def apply_brightness(audio: np.ndarray, sample_rate: int, brightness: float) -> np.ndarray:
    """Apply high-shelf timbre EQ (-5..+5 -> -7.5 dB .. +7.5 dB at 3.2 kHz)."""
    if abs(brightness) < 0.1 or audio.size == 0:
        return audio.astype(np.float32)
    from scipy.signal import sosfilt

    gain_db = float(np.clip(brightness, -6.0, 6.0)) * 1.5
    sos = _high_shelf_sos(sample_rate, freq_hz=3200.0, gain_db=gain_db)
    return sosfilt(sos, audio.astype(np.float64)).astype(np.float32)


def normalize_voice_level(audio: np.ndarray, target_rms: float = 0.14) -> np.ndarray:
    if audio.size == 0:
        return audio.astype(np.float32)
    out = np.asarray(audio, dtype=np.float32).copy()
    if not np.isfinite(out).all():
        out = np.nan_to_num(out, nan=0.0, posinf=0.0, neginf=0.0)
    rms = float(np.sqrt(np.mean(out ** 2)))
    if rms > 1e-4:
        gain = min(target_rms / rms, 4.0)
        out *= gain
    peak = float(np.max(np.abs(out)))
    if peak > 0.95:
        out *= 0.95 / peak
    return out


def apply_voice_fx(
    audio: np.ndarray,
    sample_rate: int,
    pitch_semitones: float = 0.0,
    brightness: float = 0.0,
) -> np.ndarray:
    """Apply user voice customization (pitch + timbre brightness + clean level normalization)."""
    if audio.size == 0:
        return audio.astype(np.float32)
    out = np.asarray(audio, dtype=np.float32)
    if not np.isfinite(out).all():
        out = np.nan_to_num(out, nan=0.0, posinf=0.0, neginf=0.0)
    if abs(pitch_semitones) >= 0.05:
        out = shift_pitch(out, sample_rate, pitch_semitones)
    if abs(brightness) >= 0.1:
        out = apply_brightness(out, sample_rate, brightness)
    return normalize_voice_level(out)
