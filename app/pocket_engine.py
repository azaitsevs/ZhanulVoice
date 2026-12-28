from __future__ import annotations

from collections import OrderedDict
import gc
import os
import re
import threading
import time
import unicodedata
from pathlib import Path
from typing import Callable, Dict, Iterator, List, Optional, Tuple

import numpy as np
import soundfile as sf

from app.config import POCKET_MODELS_ROOT, QWEN_MODELS_ROOT
from app.cpu_scheduler import get_cpu_scheduler
from app.i18n import tr
from app.ruaccent_shared import (
    get_shared_ruaccent,
    is_shared_ruaccent_loaded,
    process_russian_stress,
)
from app.tts_engine import _split_chunks, preprocess_text
from app.voice_fx import StreamingLeveler, _phase_vocoder_stretch, normalize_voice_level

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
_PREFIX_YO_STRESS = re.compile(r"\+([ёЁ])")
_SUFFIX_YO_STRESS = re.compile(rf"([ёЁ]){COMBINING_ACUTE}")
_MANUAL_STRESS_SKIP_REGEX = rf"(?iu:(?<![а-яё])[а-яё]+{COMBINING_ACUTE}[а-яё]*(?![а-яё]))"
_RUACCENT_SKIP_REGEX = r"[^\w\s]"
_YO_RE = re.compile(r"[ёЁ]")
_RU_VOWEL_RE = re.compile(rf"[{RUSSIAN_VOWELS}]")
_NON_LETTER_RE = re.compile(r"[^а-яА-ЯёЁa-zA-Z]")
_FAST_IMPORT_LOCK = threading.Lock()


def _lazy_convert_audio(wav, from_rate, to_rate, to_channels):
    """Drop-in replacement for pocket_tts.data.audio_utils.convert_audio without eager scipy import."""
    import torch

    if from_rate != to_rate:
        wav_np = wav.detach().cpu().numpy()
        try:
            import soxr

            if wav_np.ndim == 2:
                res = soxr.resample(wav_np.T, int(from_rate), int(to_rate), quality="HQ").T
            else:
                res = soxr.resample(wav_np, int(from_rate), int(to_rate), quality="HQ")
        except Exception:
            import math
            from scipy.signal import resample_poly

            g = math.gcd(int(from_rate), int(to_rate))
            res = resample_poly(wav_np, int(to_rate) // g, int(from_rate) // g, axis=-1)
        wav = torch.from_numpy(np.asarray(res, dtype=np.float32)).to(wav.device).to(wav.dtype)
    assert wav.shape[-2] == to_channels
    return wav


def _import_pocket_tts_fast():
    """Import pocket_tts.TTSModel skipping ~3s of unused torch._dynamo and scipy.signal imports."""
    with _FAST_IMPORT_LOCK:
        import sys
        import types

        os.environ.setdefault("POCKET_TTS_NO_BEARTYPE", "1")
        import torch

        if "pocket_tts.data.audio_utils" not in sys.modules:
            au_mod = types.ModuleType("pocket_tts.data.audio_utils")
            au_mod.convert_audio = _lazy_convert_audio
            sys.modules["pocket_tts.data.audio_utils"] = au_mod

        compiler_mod = getattr(torch, "compiler", None)
        orig_disable = getattr(compiler_mod, "disable", None)
        if compiler_mod is not None and orig_disable is not None:
            compiler_mod.disable = (
                lambda fn=None, *a, **kw: fn if fn is not None else (lambda f: f)
            )
        try:
            from pocket_tts import TTSModel
        finally:
            if compiler_mod is not None and orig_disable is not None:
                compiler_mod.disable = orig_disable
        return TTSModel


def _load_pocket_model_fast(
    TTSModel,
    yaml_path: Path,
    weights_file: Path,
    device: str,
    temp: float = 0.5,
    eos_threshold: float = -1.0,
):
    """Construct PocketTTS skipping dummy nn.init RNG fills and assigning safetensors zero-copy."""
    try:
        import torch
        import safetensors.torch
        from pocket_tts.models.tts_model import build_mimi, stamp_state_names
        from pocket_tts.utils.config import load_config

        cfg = load_config(str(yaml_path))
        init_names = (
            "kaiming_uniform_",
            "kaiming_normal_",
            "uniform_",
            "normal_",
            "xavier_uniform_",
            "xavier_normal_",
            "trunc_normal_",
        )
        saved_inits = {
            n: getattr(torch.nn.init, n)
            for n in init_names
            if hasattr(torch.nn.init, n)
        }
        noop_init = lambda t, *a, **kw: t
        try:
            for n in saved_inits:
                setattr(torch.nn.init, n, noop_init)
            model = TTSModel._from_pydantic_config(
                cfg, temp, 1, None, eos_threshold, origin=Path(yaml_path)
            )
            model.flow_lm.speaker_proj_weight = torch.nn.Parameter(
                torch.empty(
                    (
                        cfg.flow_lm.transformer.d_model,
                        cfg.mimi.inner_dim or cfg.mimi.seanet.dimension,
                    ),
                    dtype=torch.float32,
                )
            )
            model.mimi = build_mimi(cfg.mimi)
        finally:
            for n, fn in saved_inits.items():
                setattr(torch.nn.init, n, fn)

        sd = safetensors.torch.load_file(str(weights_file), device=device)
        model.load_state_dict(sd, strict=True, assign=True)
        if str(device) != "cpu":
            model.to(device)
        model.mimi.eval()
        model.eval()
        stamp_state_names(model)
        return model
    except Exception as exc:
        print(f"[PocketRuEngine] Fast load fallback to stock load_model: {exc}")
        return TTSModel.load_model(
            config=yaml_path, temp=temp, eos_threshold=eos_threshold
        ).to(device)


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
        self._accent_lock = threading.Lock()
        self._accent_loading = False
        self._voice_states: "OrderedDict[str, dict]" = OrderedDict()
        self._voice_hm_states: "OrderedDict[str, list]" = OrderedDict()
        self._voice_states_max: int = 8
        self._phrase_cache: "OrderedDict[Tuple[str, str, int, int], np.ndarray]" = OrderedDict()
        self._phrase_cache_max: int = 64
        self._voice_stream_gain: Dict[str, float] = {}
        self._voices_cache: Tuple[float, Dict[str, Dict[str, str]]] = (0.0, {})
        self._fast_runner = None
        self._ready = False
        self._preferred_device: str = "gpu"
        self.active_provider: str = "CPU"

    def clear_voice_cache(self) -> None:
        with self._lock:
            self._voice_states.clear()
            self._voice_hm_states.clear()
            self._phrase_cache.clear()
            self._voice_stream_gain.clear()
            self._voices_cache = (0.0, {})

    def unload(self) -> None:
        """Free PocketTTS PyTorch model & voice state tensors from GPU VRAM / RAM."""
        with self._lock:
            self._voice_states.clear()
            self._voice_hm_states.clear()
            self._phrase_cache.clear()
            self._voice_stream_gain.clear()
            self._voices_cache = (0.0, {})
            if self._fast_runner is not None:
                try:
                    self._fast_runner.release()
                except Exception:
                    pass
                self._fast_runner = None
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
                # Also clean companion transcript and hidden resampled/state caches
                f.with_suffix(".txt").unlink(missing_ok=True)
                (parent / f".{stem}_24k.wav").unlink(missing_ok=True)
                (POCKET_CLONED_DIR / f".{stem}_24k.wav").unlink(missing_ok=True)
                (POCKET_VOICES_DIR / f".{stem}_24k.wav").unlink(missing_ok=True)
                for d in (parent, POCKET_CLONED_DIR, POCKET_VOICES_DIR):
                    if d.exists():
                        for sc in d.glob(f".{stem}_*.state.safetensors"):
                            sc.unlink(missing_ok=True)
            except Exception:
                pass
        return removed

    def _build_fast_runner(self, target_device: str) -> None:
        if self._fast_runner is not None:
            try:
                self._fast_runner.release()
            except Exception:
                pass
            self._fast_runner = None
        if self._model is None:
            return
        try:
            from app.pocket_fast import PocketFastRunner

            runner = PocketFastRunner(self._model, target_device)
            if runner.supported:
                if target_device == "cuda":
                    runner.warmup_cuda()
                self._fast_runner = runner
            else:
                runner.release()
        except Exception as exc:
            print(f"[PocketRuEngine] PocketFastRunner init failed, using stock stream: {exc}")
            self._fast_runner = None

    def set_device(self, device: str) -> None:
        dev = "cpu" if str(device).lower() == "cpu" else "gpu"
        with self._lock:
            if dev == self._preferred_device:
                return
            self._preferred_device = dev
            if self._model is not None:
                import torch

                target = "cuda" if (dev == "gpu" and torch.cuda.is_available()) else "cpu"
                if self._fast_runner is not None:
                    try:
                        self._fast_runner.release()
                    except Exception:
                        pass
                    self._fast_runner = None
                self._voice_states.clear()
                self._voice_hm_states.clear()
                self._phrase_cache.clear()
                if target == "cpu":
                    sched = get_cpu_scheduler()
                    alloc = sched.get_allocation(refresh=sched.is_active)
                    # Override pocket_tts import-time torch.set_num_threads(1) & match 3T sweet spot
                    sched.set_torch_threads_override(min(3, max(2, alloc.num_threads)))
                self._model = self._model.to(target)
                self._build_fast_runner(target)
                if target == "cpu" and torch.cuda.is_available():
                    gc.collect()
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
        allowed_exts = {".wav", ".mp3", ".ogg", ".flac", ".aiff", ".safetensors"}

        for key, (label_key, fname) in BUILTIN_VOICES.items():
            fpath = self.voices_dir / fname
            if fpath.exists():
                voices[key] = {"label": tr(label_key), "path": str(fpath)}
                builtin_files.add(fname.lower())

        clone_tag = tr("voice_tag_clone")
        for folder, check_builtin in ((self.cloned_dir, False), (self.voices_dir, True)):
            entries = sorted(
                (p for p in folder.iterdir() if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in allowed_exts),
                key=lambda x: x.name.lower(),
            )
            for p in entries:
                if check_builtin and p.name.lower() in builtin_files:
                    continue
                key = f"clone:{p.stem}"
                if key not in voices:
                    voices[key] = {
                        "label": f"{p.stem} ({clone_tag})",
                        "path": str(p),
                    }
        return voices

    def _start_ruaccent_warmup(self) -> None:
        """Warm up the shared RUAccent silently in a low-priority background thread after PocketTTS is already ready."""
        with self._accent_lock:
            if is_shared_ruaccent_loaded() or self._accent_loading:
                return
            self._accent_loading = True

        def _warm() -> None:
            try:
                get_cpu_scheduler().pin_current_thread(
                    get_cpu_scheduler()._full_mask, priority=-2
                )
            except Exception:
                pass
            try:
                get_shared_ruaccent()
            except Exception as exc:
                print(f"[PocketRuEngine] Background RUAccent warmup failed: {exc}")
            finally:
                with self._accent_lock:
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
        if is_shared_ruaccent_loaded():
            try:
                prepared = process_russian_stress(prepared, skip_regex=_RUACCENT_SKIP_REGEX)
            except Exception as exc:
                print(f"[PocketRuEngine] RUAccent fallback: {exc}")
        elif not self._accent_loading:
            self._start_ruaccent_warmup()
        for ph, orig in protected.items():
            prepared = re.sub(re.escape(ph), lambda _, r=orig: r, prepared, count=1, flags=re.I)
        res = _to_model_stress(prepared)
        # If a short Russian utterance has ZERO stress marks and no 'ё' (e.g. "щас.", "да.", "нет."),
        # xVibePocketTTS can drift into its English base accent — mark the sole vowel explicitly!
        if COMBINING_ACUTE not in res and not _YO_RE.search(res):
            vowels = list(_RU_VOWEL_RE.finditer(res))
            if len(vowels) == 1:
                pos = vowels[0].end()
                res = res[:pos] + COMBINING_ACUTE + res[pos:]
        return res

    def _get_voices_fast(self) -> Dict[str, Dict[str, str]]:
        now = time.monotonic()
        ts, cached = self._voices_cache
        if cached and (now - ts) < 1.5:
            return cached
        voices = self.discover_voices()
        self._voices_cache = (now, voices)
        return voices

    def _resolve_voice_entry(self, voice_key: str) -> Tuple[str, Path, int, str]:
        voices = self._get_voices_fast()
        if voice_key not in voices:
            voices = self.discover_voices()
            self._voices_cache = (time.monotonic(), voices)
        if voice_key not in voices:
            if not voices:
                raise RuntimeError("Нет доступных голосов для xVibePocketTTS.")
            voice_key = next(iter(voices))
        path = Path(voices[voice_key]["path"])
        mtime_ns = path.stat().st_mtime_ns
        cache_key = f"{voice_key}:{mtime_ns}"
        return voice_key, path, mtime_ns, cache_key

    @staticmethod
    def preload_imports() -> None:
        """Warm up torch + pocket_tts imports on a background thread during Qt startup."""
        try:
            _import_pocket_tts_fast()
        except Exception:
            pass

    def load(
        self,
        progress_cb: Optional[Callable[[str], None]] = None,
        initial_voice: Optional[str] = None,
    ) -> None:
        preload_bg_voice: Optional[str] = None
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
            # Disable pocket_tts beartype runtime type-checking & skip eager dynamo/scipy imports
            TTSModel = _import_pocket_tts_fast()

            yaml_path = self.models_dir / "russian_local.yaml"
            _write_local_yaml(self.models_dir, yaml_path)
            device = (
                "cuda"
                if (self._preferred_device == "gpu" and torch.cuda.is_available())
                else "cpu"
            )
            if device == "cpu":
                sched = get_cpu_scheduler()
                alloc = sched.get_allocation(refresh=sched.is_active)
                # pocket_tts sets torch.set_num_threads(1) at import; restore optimal 3T sweet spot
                sched.set_torch_threads_override(min(3, max(2, alloc.num_threads)))
            self._model = _load_pocket_model_fast(
                TTSModel,
                yaml_path=yaml_path,
                weights_file=self.models_dir / "model" / "model.safetensors",
                device=device,
                temp=0.5,
                eos_threshold=-1.0,
            )
            self._build_fast_runner(device)
            self.active_provider = "GPU CUDA" if device == "cuda" else "CPU"
            self._ready = True

            # Preload initial voice immediately when fast (.safetensors or cached state exists).
            if initial_voice:
                try:
                    resolved_k, vpath, mtime_ns, _ = self._resolve_voice_entry(initial_voice)
                    state_cache = self.cloned_dir / f".{vpath.stem}_{mtime_ns}.state.safetensors"
                    if vpath.suffix.lower() == ".safetensors" or state_cache.exists():
                        self._get_voice_state_and_hm(resolved_k)
                    else:
                        preload_bg_voice = resolved_k
                except Exception as exc:
                    print(f"[PocketRuEngine] Initial voice preload skipped: {exc}")

            # Warm up RUAccent silently in the background so PocketTTS is ready to speak IMMEDIATELY!
            self._start_ruaccent_warmup()
            if progress_cb:
                progress_cb(f"xVibePocketTTS готов ({self.active_provider})!")

        if preload_bg_voice:
            def _preload_voice() -> None:
                try:
                    with self._lock:
                        if self._ready and self._model is not None:
                            self._get_voice_state_and_hm(preload_bg_voice)
                except Exception as exc:
                    print(f"[PocketRuEngine] Background voice preload failed: {exc}")

            threading.Thread(target=_preload_voice, daemon=True).start()

    def _get_voice_state_and_hm(self, voice_key: str) -> Tuple[str, dict, Optional[list]]:
        voice_key, path, mtime_ns, cache_key = self._resolve_voice_entry(voice_key)
        if cache_key in self._voice_states:
            self._voice_states.move_to_end(cache_key)
            state = self._voice_states[cache_key]
            hm = self._voice_hm_states.get(cache_key)
            if hm is None and self._fast_runner is not None and self._fast_runner.supported:
                hm = self._fast_runner.prep_voice_hm(state)
                self._voice_hm_states[cache_key] = hm
            if cache_key in self._voice_hm_states:
                self._voice_hm_states.move_to_end(cache_key)
            return cache_key, state, hm

        # Evict stale entries for same voice_key when sample file was edited
        stale_prefix = f"{voice_key}:"
        for old_k in [k for k in self._voice_states if k.startswith(stale_prefix)]:
            self._voice_states.pop(old_k, None)
            self._voice_hm_states.pop(old_k, None)
            self._voice_stream_gain.pop(old_k, None)
        for old_pk in [pk for pk in self._phrase_cache if pk[1].startswith(stale_prefix)]:
            self._phrase_cache.pop(old_pk, None)

        suffix = path.suffix.lower()
        if suffix == ".safetensors":
            state = self._model.get_state_for_audio_prompt(path)
        else:
            state_cache = self.cloned_dir / f".{path.stem}_{mtime_ns}.state.safetensors"
            if state_cache.exists():
                try:
                    state = self._model.get_state_for_audio_prompt(state_cache)
                except Exception:
                    state_cache.unlink(missing_ok=True)
                    state = None
            else:
                state = None

            if state is None:
                # If user dropped an mp3/ogg/flac, convert once to a temporary clean 24kHz wav
                # so pocket_tts loads it reliably without external ffmpeg!
                if suffix in (".mp3", ".ogg", ".flac", ".aiff"):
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
                state = self._model.get_state_for_audio_prompt(prompt_path)
                try:
                    for old_sc in self.cloned_dir.glob(f".{path.stem}_*.state.safetensors"):
                        old_sc.unlink(missing_ok=True)
                    from pocket_tts.models.tts_model import export_model_state

                    export_model_state(state, state_cache)
                except Exception as exc:
                    print(f"[PocketRuEngine] Disk voice-state cache write failed: {exc}")

        self._voice_states[cache_key] = state
        self._voice_states.move_to_end(cache_key)
        hm = None
        if self._fast_runner is not None and self._fast_runner.supported:
            hm = self._fast_runner.prep_voice_hm(state)
            self._voice_hm_states[cache_key] = hm
            self._voice_hm_states.move_to_end(cache_key)

        while len(self._voice_states) > self._voice_states_max:
            evicted_k, _ = self._voice_states.popitem(last=False)
            self._voice_hm_states.pop(evicted_k, None)
            self._voice_stream_gain.pop(evicted_k, None)
        return cache_key, state, hm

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
            try:
                import soxr
                mono = soxr.resample(mono, int(sr), SAMPLE_RATE, quality="HQ").astype(np.float32, copy=False)
            except Exception:
                import math
                from scipy.signal import resample_poly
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
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> Iterator[Tuple[np.ndarray, int]]:
        if not self._ready:
            self.load()

        def _cancelled() -> bool:
            return cancel_check is not None and bool(cancel_check())

        if _cancelled():
            return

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
            if _cancelled():
                return
            # Apply live temperature without reloading the model!
            self._model.temp = temp_val
            voice_cache_key, state, voice_hm = self._get_voice_state_and_hm(voice)
            phrase_key = (
                clean,
                voice_cache_key,
                int(round(speed_val * 100)),
                int(round(temp_val * 100)),
            )
            cached = self._phrase_cache.get(phrase_key)
            if cached is not None:
                self._phrase_cache.move_to_end(phrase_key)
                yield cached, SAMPLE_RATE
                return

            from app.pocket_fast import SAFE_MAX_TOKENS_PER_CHUNK, split_text_for_pocket

            tok = self._model.flow_lm.conditioner.tokenizer
            pad_short = self._model.pad_with_spaces_for_short_inputs
            rm_semi = self._model.remove_semicolons

            need_fx_whole = abs(speed_val - 1.0) >= 0.04
            use_fast = (
                self._fast_runner is not None
                and self._fast_runner.supported
                and voice_hm is not None
            )
            should_cache = len(text_segments) == 1 and len(clean) <= 120
            max_cache_samples = int(SAMPLE_RATE * 6.0)
            cached_parts: List[np.ndarray] = []
            cached_len = 0

            def _record(pkt: np.ndarray) -> None:
                nonlocal should_cache, cached_len
                if not should_cache:
                    return
                cached_len += pkt.size
                if cached_len <= max_cache_samples:
                    cached_parts.append(pkt)
                else:
                    should_cache = False
                    cached_parts.clear()

            leveler: Optional[StreamingLeveler] = None
            if not need_fx_whole:
                # Single StreamingLeveler across all segments & token-safe sub-chunks
                # so loudness gain never resets mid-sentence on long unpunctuated text.
                leveler = StreamingLeveler(
                    SAMPLE_RATE,
                    target_rms=0.14,
                    init_gain=self._voice_stream_gain.get(voice_cache_key, 2.2),
                    min_gain=0.85,
                    max_gain=3.6,
                )

            for seg in text_segments:
                if _cancelled():
                    return
                prepared = self._prepare_russian_text(seg)
                # Pad with spaces ONLY for ultra-short 1-word phrases (<= 5 letters like "щас"/"чё")
                # so normal phrases keep 100% original silky flow!
                letters_only = _NON_LETTER_RE.sub("", seg)
                if len(letters_only) <= 5:
                    prepared = "    " + prepared

                sub_chunks = split_text_for_pocket(
                    tok,
                    prepared,
                    max_tokens=SAFE_MAX_TOKENS_PER_CHUNK,
                    pad_with_spaces_for_short_inputs=pad_short,
                    remove_semicolons=rm_semi,
                )
                if not sub_chunks:
                    continue

                if need_fx_whole:
                    # When time-stretching speed, process each sentence as a whole to avoid seam clicks
                    all_chunks: List[np.ndarray] = []
                    for sub_chunk in sub_chunks:
                        if _cancelled():
                            return
                        before_len = len(all_chunks)
                        stream_iter = None
                        if use_fast:
                            try:
                                for chunk_tensor in self._fast_runner.generate_audio_stream(
                                    voice_hm,
                                    sub_chunk,
                                    cancel_check=cancel_check,
                                    pre_split=True,
                                ):
                                    if _cancelled():
                                        return
                                    arr = chunk_tensor.detach().float().cpu().numpy().squeeze()
                                    if arr.ndim == 1 and arr.size > 0:
                                        all_chunks.append(arr)
                                stream_iter = True
                            except Exception as exc:
                                if len(all_chunks) > before_len:
                                    raise
                                print(f"[PocketRuEngine] Fast runner fallback (fx): {exc}")
                                stream_iter = None
                        if stream_iter is None:
                            for chunk_tensor in self._model.generate_audio_stream(
                                state, sub_chunk, copy_state=True
                            ):
                                if _cancelled():
                                    return
                                arr = chunk_tensor.detach().float().cpu().numpy().squeeze()
                                if arr.ndim == 1 and arr.size > 0:
                                    all_chunks.append(arr)
                    if all_chunks and not _cancelled():
                        full = np.concatenate(all_chunks)
                        full = _phase_vocoder_stretch(full, rate=speed_val)
                        out_pkt = normalize_voice_level(full)
                        _record(out_pkt)
                        yield out_pkt, SAMPLE_RATE
                    continue

                assert leveler is not None
                for sub_chunk in sub_chunks:
                    if _cancelled():
                        return
                    if use_fast:
                        yielded_any = False
                        try:
                            # Fast runner yields a full 80 ms frame on chunk 1 (4x WASAPI blocks),
                            # then batches [2, 4, 6] frames — zero redundant 180 ms delay needed!
                            for chunk_tensor in self._fast_runner.generate_audio_stream(
                                voice_hm,
                                sub_chunk,
                                cancel_check=cancel_check,
                                pre_split=True,
                            ):
                                if _cancelled():
                                    return
                                arr = chunk_tensor.detach().float().cpu().numpy().squeeze()
                                if arr.ndim != 1 or arr.size == 0:
                                    continue
                                pkt = leveler.process(arr)
                                yielded_any = True
                                _record(pkt)
                                yield pkt, SAMPLE_RATE
                            continue
                        except Exception as exc:
                            if yielded_any:
                                raise
                            print(f"[PocketRuEngine] Fast runner fallback: {exc}")

                    # Stock fallback streaming (with small 0.18s initial buffer for smooth playback)
                    acc_chunks: List[np.ndarray] = []
                    acc_len = 0
                    first_sent = False
                    first_buf = int(SAMPLE_RATE * 0.18)

                    for chunk_tensor in self._model.generate_audio_stream(
                        state, sub_chunk, copy_state=True
                    ):
                        if _cancelled():
                            return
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
                                out_pkt = leveler.process(pkt)
                                _record(out_pkt)
                                yield out_pkt, SAMPLE_RATE
                        else:
                            out_pkt = leveler.process(arr)
                            _record(out_pkt)
                            yield out_pkt, SAMPLE_RATE

                    if acc_chunks and not _cancelled():
                        pkt = np.concatenate(acc_chunks).astype(np.float32)
                        out_pkt = leveler.process(pkt)
                        _record(out_pkt)
                        yield out_pkt, SAMPLE_RATE

            if leveler is not None and leveler.calibrated and not _cancelled():
                self._voice_stream_gain[voice_cache_key] = leveler.gain

            # Store ONLY completely finished short phrases in RAM LRU cache (0 ms repeat playback)
            if should_cache and cached_parts and not _cancelled():
                self._phrase_cache[phrase_key] = np.concatenate(cached_parts).astype(
                    np.float32, copy=False
                )
                self._phrase_cache.move_to_end(phrase_key)
                while len(self._phrase_cache) > self._phrase_cache_max:
                    self._phrase_cache.popitem(last=False)

    def touch_working_set(self) -> int:
        """Lightly touch 1 element per 4KB page of CPU weights to prevent post-idle page-fault lag."""
        if not self._ready or self._model is None or self.active_provider != "CPU":
            return 0
        if not self._lock.acquire(blocking=False):
            return 0
        tensors = []
        try:
            if not self._ready or self._model is None or self.active_provider != "CPU":
                return 0
            for t in self._model.parameters():
                if t.device.type == "cpu" and t.numel() >= 1024:
                    tensors.append(t)
            for t in self._model.buffers():
                if t.device.type == "cpu" and t.numel() >= 1024:
                    tensors.append(t)
            runner = self._fast_runner
            if runner is not None:
                for attr in ("_rot_flow", "_rot_mimi"):
                    rt = getattr(runner, attr, None)
                    if rt is not None and getattr(rt, "device", None) is not None and rt.device.type == "cpu" and rt.numel() >= 1024:
                        tensors.append(rt)
        except Exception:
            return 0
        finally:
            self._lock.release()

        if not tensors:
            return 0
        import torch

        touched = 0
        with torch.no_grad():
            for t in tensors:
                if not self._ready:
                    break
                try:
                    stride = max(1, 4096 // max(1, int(t.element_size())))
                    view = t.detach().reshape(-1)[::stride]
                    float(view.sum())
                    touched += int(view.numel())
                except Exception:
                    continue
        return touched
