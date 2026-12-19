from __future__ import annotations

from collections import OrderedDict
import gc
import re
import threading
import unicodedata
from pathlib import Path
from typing import Callable, Dict, Iterator, List, Optional, Tuple

import numpy as np
import soundfile as sf

from app.config import POCKET_MODELS_ROOT, QWEN_MODELS_ROOT, VOICE_MODELS_ROOT
from app.cpu_scheduler import get_cpu_scheduler
from app.i18n import tr
from app.tts_engine import _split_chunks, preprocess_text
from app.voice_fx import _phase_vocoder_stretch, normalize_voice_level

POCKET_MODELS_DIR = POCKET_MODELS_ROOT
POCKET_VOICES_DIR = POCKET_MODELS_DIR / "voices"
POCKET_CLONED_DIR = POCKET_MODELS_DIR / "cloned_voices"
POCKET_CONFIG_PATH = POCKET_MODELS_DIR / "russian_local.yaml"

SAMPLE_RATE = 24000

BUILTIN_VOICES: Dict[str, Tuple[str, str]] = {
    "male_deep": ("voice_pocket_male_deep", "voice_3_male_deep.safetensors"),
    "female_silky": ("voice_pocket_female_silky", "voice_2_female_silky.safetensors"),
    "male_authoritative": ("voice_pocket_male_auth", "voice_1_male_authoritative.safetensors"),
}

COMBINING_ACUTE = "\u0301"
RUSSIAN_VOWELS = "аеёиоуыэюяАЕЁИОУЫЭЮЯ"
_PREFIX_STRESS = re.compile(rf"\+([{RUSSIAN_VOWELS}])")
_SUFFIX_STRESS = re.compile(rf"([{RUSSIAN_VOWELS}]){COMBINING_ACUTE}")
_PREFIX_YO_STRESS = re.compile(r"\+([ёЁ])")
_SUFFIX_YO_STRESS = re.compile(rf"([ёЁ]){COMBINING_ACUTE}")
_MANUAL_STRESS_SKIP_REGEX = rf"(?iu:(?<![а-яё])[а-яё]+{COMBINING_ACUTE}[а-яё]*(?![а-яё]))"
_RUACCENT_SKIP_REGEX = r"[^\w\s]"


def _to_model_stress(text: str) -> str:
    norm = unicodedata.normalize("NFC", text)
    norm = _PREFIX_YO_STRESS.sub(r"\1", norm)
    norm = _SUFFIX_YO_STRESS.sub(r"\1", norm)
    norm = _PREFIX_STRESS.sub(rf"\1{COMBINING_ACUTE}", norm)
    return unicodedata.normalize("NFC", norm)


def _write_local_yaml(models_dir: Path, yaml_path: Path) -> Path:
    """Create a 100% local russian_local.yaml pointing to weights inside tts/models/pocket-tts."""
    weights = (models_dir / "model" / "model.safetensors").resolve().as_posix()
    tok = (models_dir / "model" / "tokenizer.model").resolve().as_posix()
    content = f"""weights_path: "{weights}"
default_temperature: 0.5
flow_lm:
  insert_bos_before_voice: true
  dtype: float32
  flow:
    depth: 6
    dim: 512
  transformer:
    d_model: 1024
    hidden_scale: 4
    max_period: 10000
    num_heads: 16
    num_layers: 6
  lookup_table:
    dim: 1024
    n_bins: 5000
    tokenizer: sentencepiece
    tokenizer_path: "{tok}"
mimi:
  dtype: float32
  sample_rate: 24000
  inner_dim: 32
  outer_dim: 512
  channels: 1
  frame_rate: 12.5
  seanet:
    dimension: 512
    channels: 1
    n_filters: 64
    n_residual_layers: 1
    ratios:
    - 6
    - 5
    - 4
    kernel_size: 7
    residual_kernel_size: 3
    last_kernel_size: 3
    dilation_base: 2
    pad_mode: constant
    compress: 2
  transformer:
    d_model: 512
    num_heads: 8
    num_layers: 2
    layer_scale: 0.01
    context: 250
    dim_feedforward: 2048
    input_dimension: 512
    output_dimensions:
    - 512
  quantizer:
    dimension: 32
    output_dimension: 512
"""
    yaml_path.write_text(content, encoding="utf-8")
    return yaml_path


class PocketRuEngine:
    """Russian xVibePocketTTS engine (Kyutai Pocket TTS 90M fine-tune) with voice cloning.

    Supports:
      - 3 built-in studio Russian voices
      - Instant voice cloning from ANY 3–30s `.wav` / `.mp3` / `.ogg` / `.flac` clip
        dropped into `tts/models/pocket-tts/voices/`
      - CUDA GPU streaming (~40–80ms time-to-first-chunk on RTX 3060)
      - 100% offline local operation inside `tts/models/pocket-tts/`
    """

    engine_id = "pocket_tts"
    display_name = "xVibePocketTTS (клонирование голоса, GPU CUDA)"

    def __init__(self, models_dir: Path = POCKET_MODELS_DIR):
        self.models_dir = Path(models_dir)
        self.voices_dir = self.models_dir / "voices"
        self.cloned_dir = self.models_dir / "cloned_voices"
        self.voices_dir.mkdir(parents=True, exist_ok=True)
        self.cloned_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._model = None
        self._accent = None
        self._accent_lock = threading.Lock()
        self._accent_loading = False
        self._voice_states: "OrderedDict[str, dict]" = OrderedDict()
        self._voice_states_max: int = 8
        self._ready = False
        self._preferred_device: str = "gpu"
        self.active_provider: str = "CPU"

    def clear_voice_cache(self) -> None:
        with self._lock:
            self._voice_states.clear()

    def unload(self) -> None:
        """Free PocketTTS PyTorch model & voice state tensors from GPU VRAM / RAM."""
        with self._lock:
            self._voice_states.clear()
            self._model = None
            self._ready = False
            gc.collect()
            try:
                import torch
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception:
                pass

    @staticmethod
    def list_all_cloned_voice_files() -> List[Path]:
        """Find EVERY user-cloned voice file across cloned_voices/, voices/ (non-builtin), and Qwen voices/."""
        exts = {".wav", ".mp3", ".ogg", ".flac", ".m4a", ".aiff", ".safetensors"}
        builtin_names = {fname.lower() for _, fname in BUILTIN_VOICES.values()}
        found: List[Path] = []
        seen: set[str] = set()

        def _collect(directory: Path, skip_builtins: bool = False) -> None:
            if not directory.exists():
                return
            for f in sorted(directory.iterdir()):
                if not f.is_file() or f.name.startswith("."):
                    continue
                if f.suffix.lower() not in exts:
                    continue
                if skip_builtins and f.name.lower() in builtin_names:
                    continue
                key = str(f.resolve()).lower()
                if key not in seen:
                    seen.add(key)
                    found.append(f)

        _collect(POCKET_CLONED_DIR, skip_builtins=False)
        _collect(POCKET_VOICES_DIR, skip_builtins=True)
        _collect(QWEN_MODELS_ROOT / "voices", skip_builtins=False)
        return found

    @classmethod
    def delete_all_cloned_voices(cls) -> int:
        """Delete every user-cloned voice file plus its .txt transcript & hidden 24k WAV cache."""
        files = cls.list_all_cloned_voice_files()
        removed = 0
        for f in files:
            try:
                stem = f.stem
                parent = f.parent
                f.unlink(missing_ok=True)
                removed += 1
                # Also clean companion transcript and hidden resampled prompt caches
                f.with_suffix(".txt").unlink(missing_ok=True)
                (parent / f".{stem}_24k.wav").unlink(missing_ok=True)
                (POCKET_CLONED_DIR / f".{stem}_24k.wav").unlink(missing_ok=True)
                (POCKET_VOICES_DIR / f".{stem}_24k.wav").unlink(missing_ok=True)
            except Exception:
                pass
        return removed

    def set_device(self, device: str) -> None:
        dev = "cpu" if str(device).lower() == "cpu" else "gpu"
        with self._lock:
            if dev == self._preferred_device:
                return
            self._preferred_device = dev
            if self._model is not None:
                import torch

                target = "cuda" if (dev == "gpu" and torch.cuda.is_available()) else "cpu"
                self._model = self._model.to(target)
                self._voice_states.clear()
                if target == "cpu" and torch.cuda.is_available():
                    torch.cuda.empty_cache()
                self.active_provider = "GPU CUDA" if target == "cuda" else "CPU"
            else:
                self.active_provider = "CPU" if dev == "cpu" else "GPU CUDA"

    @property
    def is_ready(self) -> bool:
        return self._ready

    def is_installed(self) -> bool:
        return (self.models_dir / "model" / "model.safetensors").exists() and (
            self.models_dir / "model" / "tokenizer.model"
        ).exists()

    def discover_voices(self) -> Dict[str, Dict[str, str]]:
        self.voices_dir.mkdir(parents=True, exist_ok=True)
        self.cloned_dir.mkdir(parents=True, exist_ok=True)
        voices: Dict[str, Dict[str, str]] = {}
        builtin_files = set()

        for key, (label_key, fname) in BUILTIN_VOICES.items():
            fpath = self.voices_dir / fname
            if fpath.exists():
                voices[key] = {"label": tr(label_key), "path": str(fpath)}
                builtin_files.add(fname.lower())

        clone_tag = tr("voice_tag_clone")
        # Dedicated cloned_voices folder (primary location for all cloned voices)
        for ext in ("*.wav", "*.mp3", "*.ogg", "*.flac", "*.safetensors"):
            for p in sorted(self.cloned_dir.glob(ext)):
                if p.name.startswith("."):
                    continue
                key = f"clone:{p.stem}"
                voices[key] = {
                    "label": f"{p.stem} ({clone_tag})",
                    "path": str(p),
                }

        # Backwards compatibility: also scan any user files dropped in voices/
        for ext in ("*.wav", "*.mp3", "*.ogg", "*.flac", "*.safetensors"):
            for p in sorted(self.voices_dir.glob(ext)):
                if p.name.lower() in builtin_files or p.name.startswith("."):
                    continue
                key = f"clone:{p.stem}"
                if key not in voices:
                    voices[key] = {
                        "label": f"{p.stem} ({clone_tag})",
                        "path": str(p),
                    }
        return voices

    def _ensure_ruaccent(self):
        if self._accent is None:
            import os
            import ruaccent as ruaccent_pkg
            from ruaccent import RUAccent

            # Prefer pre-installed dev venv ruaccent dir if it already has nn/;
            # otherwise persist downloaded ruaccent models inside VoiceModels/ruaccent
            # so frozen .exe builds never try to write into ephemeral _MEIPASS!
            pkg_dir = Path(ruaccent_pkg.__file__).resolve().parent
            if (pkg_dir / "nn").is_dir():
                workdir_path = pkg_dir
            else:
                workdir_path = VOICE_MODELS_ROOT / "ruaccent"
                workdir_path.mkdir(parents=True, exist_ok=True)

            need_dl = not (workdir_path / "nn").is_dir()
            prev_hf = os.environ.pop("HF_HUB_OFFLINE", None) if need_dl else None
            prev_tf = os.environ.pop("TRANSFORMERS_OFFLINE", None) if need_dl else None
            prev_const = None
            if need_dl:
                try:
                    from huggingface_hub import constants as hf_constants
                    prev_const = getattr(hf_constants, "HF_HUB_OFFLINE", False)
                    hf_constants.HF_HUB_OFFLINE = False
                except Exception:
                    pass
            try:
                acc = RUAccent()
                acc.load(
                    omograph_model_size="turbo3.1",
                    use_dictionary=True,
                    device="CPU",
                    workdir=str(workdir_path),
                    tiny_mode=False,
                )
            finally:
                if prev_const is not None:
                    try:
                        from huggingface_hub import constants as hf_constants
                        hf_constants.HF_HUB_OFFLINE = prev_const
                    except Exception:
                        pass
                if prev_hf is not None:
                    os.environ["HF_HUB_OFFLINE"] = prev_hf
                if prev_tf is not None:
                    os.environ["TRANSFORMERS_OFFLINE"] = prev_tf
            # transformers compat shim for token_type_ids (bound per-tokenizer, no loop closure bug)
            class _TokenTypeIdsShim:
                def __init__(self, wrapped_tok):
                    self._wrapped_tok = wrapped_tok

                def __call__(self, *args, **kwargs):
                    enc = self._wrapped_tok(*args, **kwargs)
                    if "token_type_ids" not in enc:
                        enc["token_type_ids"] = np.zeros_like(enc["input_ids"])
                    return enc

                def __getattr__(self, name):
                    return getattr(self._wrapped_tok, name)

            for attr in ("accent_model", "omograph_model", "stress_usage_predictor"):
                m = getattr(acc, attr, None)
                sess = getattr(m, "session", None)
                tok = getattr(m, "tokenizer", None)
                if sess is not None and tok is not None:
                    if "token_type_ids" in {i.name for i in sess.get_inputs()}:
                        m.tokenizer = _TokenTypeIdsShim(tok)
            self._accent = acc
        return self._accent

    def _start_ruaccent_warmup(self) -> None:
        """Warm up RUAccent silently in a low-priority background thread after PocketTTS is already ready."""
        if self._accent is not None or self._accent_loading:
            return
        self._accent_loading = True

        def _warm() -> None:
            try:
                import ctypes
                k32 = ctypes.windll.kernel32
                k32.SetThreadPriority(k32.GetCurrentThread(), -2)  # THREAD_PRIORITY_LOWEST
            except Exception:
                pass
            try:
                self._ensure_ruaccent()
            except Exception as exc:
                print(f"[PocketRuEngine] Background RUAccent warmup failed: {exc}")
            finally:
                self._accent_loading = False

        threading.Thread(target=_warm, daemon=True).start()

    def _prepare_russian_text(self, text: str) -> str:
        # Preserve manual +vowel / combining-acute marks while letting RUAccent stress the rest
        prepared = _to_model_stress(text)
        protected: Dict[str, str] = {}

        def _hide(m: re.Match) -> str:
            ph = f"POCKETTTSMANUALSTRESS{len(protected):04d}TOKEN"
            protected[ph] = m.group(0)
            return ph

        prepared = re.sub(_MANUAL_STRESS_SKIP_REGEX, _hide, prepared)
        acc = self._accent
        if acc is not None:
            try:
                prepared = acc.process_all(prepared, skip_regex=_RUACCENT_SKIP_REGEX)
            except Exception as exc:
                print(f"[PocketRuEngine] RUAccent fallback: {exc}")
        elif not self._accent_loading:
            self._start_ruaccent_warmup()
        for ph, orig in protected.items():
            prepared = re.sub(re.escape(ph), lambda _, r=orig: r, prepared, count=1, flags=re.I)
        res = _to_model_stress(prepared)
        # If a short Russian utterance has ZERO stress marks and no 'ё' (e.g. "щас.", "да.", "нет."),
        # xVibePocketTTS can drift into its English base accent — mark the sole vowel explicitly!
        if COMBINING_ACUTE not in res and not re.search(r"[ёЁ]", res):
            vowels = list(re.finditer(rf"[{RUSSIAN_VOWELS}]", res))
            if len(vowels) == 1:
                pos = vowels[0].end()
                res = res[:pos] + COMBINING_ACUTE + res[pos:]
        return res

    def load(self, progress_cb: Optional[Callable[[str], None]] = None) -> None:
        with self._lock:
            if self._ready:
                return
            if not self.is_installed():
                raise FileNotFoundError(
                    f"Веса xVibePocketTTS не найдены в {self.models_dir}"
                )

            if progress_cb:
                progress_cb("Загрузка xVibePocketTTS (PyTorch)...")

            import torch
            from pocket_tts import TTSModel

            yaml_path = _write_local_yaml(self.models_dir, POCKET_CONFIG_PATH)
            device = (
                "cuda"
                if (self._preferred_device == "gpu" and torch.cuda.is_available())
                else "cpu"
            )
            if device == "cpu":
                sched = get_cpu_scheduler()
                if sched.is_active:
                    alloc = sched.get_allocation(refresh=True)
                    torch.set_num_threads(alloc.num_threads)
            self._model = TTSModel.load_model(
                config=yaml_path, temp=0.5, eos_threshold=-1.0
            ).to(device)
            self._model.eval()
            self.active_provider = "GPU CUDA" if device == "cuda" else "CPU"
            self._ready = True
            # Warm up RUAccent silently in the background so PocketTTS is ready to speak IMMEDIATELY!
            self._start_ruaccent_warmup()
            if progress_cb:
                progress_cb(f"xVibePocketTTS готов ({self.active_provider})!")

    def _get_voice_state(self, voice_key: str) -> dict:
        voices = self.discover_voices()
        if voice_key not in voices:
            if not voices:
                raise RuntimeError("Нет доступных голосов для xVibePocketTTS.")
            voice_key = next(iter(voices))
        path = Path(voices[voice_key]["path"])
        cache_key = f"{voice_key}:{path.stat().st_mtime_ns}"
        if cache_key in self._voice_states:
            self._voice_states.move_to_end(cache_key)
            return self._voice_states[cache_key]
        # Evict stale entries for same voice_key when sample file was edited
        for old_k in [k for k in self._voice_states if k.startswith(f"{voice_key}:")]:
            self._voice_states.pop(old_k, None)
        # If user dropped an mp3/ogg/flac, convert once to a temporary clean 24kHz wav
        # so pocket_tts loads it reliably without external ffmpeg!
        if path.suffix.lower() in (".mp3", ".ogg", ".flac", ".aiff"):
            data, sr = sf.read(str(path), dtype="float32", always_2d=True)
            mono = np.mean(data, axis=1)
            # Cap prompt at 25 seconds for best cloning speed & stability
            max_samples = int(sr * 25)
            if mono.size > max_samples:
                mono = mono[:max_samples]
            wav_cache = self.cloned_dir / f".{path.stem}_24k.wav"
            sf.write(str(wav_cache), mono, sr, subtype="PCM_16")
            prompt_path = wav_cache
        else:
            prompt_path = path
        self._voice_states[cache_key] = self._model.get_state_for_audio_prompt(prompt_path)
        self._voice_states.move_to_end(cache_key)
        while len(self._voice_states) > self._voice_states_max:
            self._voice_states.popitem(last=False)
        return self._voice_states[cache_key]

    @staticmethod
    def save_cloned_voice_sample(
        src_path: Path | str,
        voice_name: str,
        start_sec: float = 0.0,
        end_sec: Optional[float] = None,
        trim_silence: bool = True,
        dst_dir: Path = POCKET_CLONED_DIR,
    ) -> Tuple[Path, float]:
        """Convert, trim, normalize and save a clean 24 kHz mono WAV clone sample into cloned_voices/."""
        from scipy.signal import resample_poly
        import math

        src = Path(src_path)
        if not src.exists():
            raise FileNotFoundError(f"Файл не найден: {src}")

        safe_name = re.sub(r'[<>:"/\\|?*]+', "_", voice_name.strip()).strip(". ")
        if not safe_name:
            safe_name = src.stem

        dst_dir.mkdir(parents=True, exist_ok=True)
        out_path = dst_dir / f"{safe_name}.wav"

        data, sr = sf.read(str(src), dtype="float32", always_2d=True)
        mono = np.mean(data, axis=1).astype(np.float32)

        # Slice time range
        s_idx = max(0, int(round(max(0.0, start_sec) * sr)))
        e_idx = mono.size if end_sec is None or end_sec <= 0 else min(mono.size, int(round(end_sec * sr)))
        if e_idx <= s_idx:
            raise ValueError("Конец фрагмента должен быть больше начала.")
        mono = mono[s_idx:e_idx]

        # Optional leading/trailing silence trim
        if trim_silence and mono.size > 0:
            peak = float(np.max(np.abs(mono)))
            if peak > 1e-4:
                thresh = peak * 0.025
                active = np.where(np.abs(mono) > thresh)[0]
                if active.size > 0:
                    pad = int(sr * 0.05)
                    a = max(0, int(active[0]) - pad)
                    b = min(mono.size, int(active[-1]) + pad)
                    mono = mono[a:b]

        # Cap at 28 seconds (PocketTTS clones best from 5-25s clean speech)
        max_len = int(sr * 28.0)
        if mono.size > max_len:
            mono = mono[:max_len]

        # Resample to 24000 Hz
        if sr != SAMPLE_RATE and mono.size > 0:
            g = math.gcd(int(sr), SAMPLE_RATE)
            mono = resample_poly(mono, SAMPLE_RATE // g, int(sr) // g).astype(np.float32)

        mono = normalize_voice_level(mono, target_rms=0.14)
        sf.write(str(out_path), mono, SAMPLE_RATE, subtype="PCM_16")
        return out_path, float(mono.size) / float(SAMPLE_RATE)

    def synthesize_stream(
        self,
        text: str,
        voice: str = "male_deep",
        speed: float = 1.0,
        ignore_urls: bool = True,
        expand_slang: bool = False,
        temperature: float = 0.45,
    ) -> Iterator[Tuple[np.ndarray, int]]:
        if not self._ready:
            self.load()

        clean = preprocess_text(
            text, ignore_urls=ignore_urls, expand_slang=expand_slang
        )
        if not clean:
            return

        speed_val = float(np.clip(speed, 0.6, 1.6))
        temp_val = float(np.clip(temperature, 0.05, 1.4))
        # Normal messages (<= 220 chars) stay intact; long walls of text split by sentences
        text_segments = _split_chunks(clean, max_chars=220)

        with self._lock:
            # Apply live temperature without reloading the model!
            self._model.temp = temp_val
            state = self._get_voice_state(voice)
            need_fx_whole = abs(speed_val - 1.0) >= 0.04

            for seg in text_segments:
                prepared = self._prepare_russian_text(seg)
                # Pad with spaces ONLY for ultra-short 1-word phrases (<= 5 letters like "щас"/"чё")
                # so normal phrases keep 100% original silky flow!
                letters_only = re.sub(r"[^а-яА-ЯёЁa-zA-Z]", "", seg)
                if len(letters_only) <= 5:
                    prepared = "    " + prepared
                if need_fx_whole:
                    # When time-stretching speed, process each sentence as a whole to avoid seam clicks
                    all_chunks: List[np.ndarray] = []
                    for chunk_tensor in self._model.generate_audio_stream(
                        state, prepared, copy_state=True
                    ):
                        arr = chunk_tensor.detach().float().cpu().numpy().squeeze()
                        if arr.ndim == 1 and arr.size > 0:
                            all_chunks.append(arr)
                    if all_chunks:
                        full = np.concatenate(all_chunks)
                        full = _phase_vocoder_stretch(full, rate=speed_val)
                        yield normalize_voice_level(full), SAMPLE_RATE
                    continue

                # Seamless continuous streaming (NO per-chunk RMS jumping, NO artificial gaps!)
                # Small initial buffer (~0.18s) ensures smooth hardware playback from sample 0
                acc_chunks: List[np.ndarray] = []
                acc_len = 0
                first_sent = False
                first_buf = int(SAMPLE_RATE * 0.18)

                for chunk_tensor in self._model.generate_audio_stream(
                    state, prepared, copy_state=True
                ):
                    arr = chunk_tensor.detach().float().cpu().numpy().squeeze()
                    if arr.ndim != 1 or arr.size == 0:
                        continue
                    if not first_sent:
                        acc_chunks.append(arr)
                        acc_len += arr.size
                        if acc_len >= first_buf:
                            pkt = np.concatenate(acc_chunks).astype(np.float32)
                            acc_chunks.clear()
                            acc_len = 0
                            first_sent = True
                            yield np.clip(pkt * 1.15, -0.95, 0.95), SAMPLE_RATE
                    else:
                        yield np.clip(arr.astype(np.float32) * 1.15, -0.95, 0.95), SAMPLE_RATE

                if acc_chunks:
                    pkt = np.concatenate(acc_chunks).astype(np.float32)
                    yield np.clip(pkt * 1.15, -0.95, 0.95), SAMPLE_RATE
