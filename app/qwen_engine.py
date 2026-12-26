from __future__ import annotations

from collections import OrderedDict
import gc
import re
import threading
import time
from pathlib import Path
from typing import Callable, Dict, Iterator, Optional, Tuple

import numpy as np
import soundfile as sf

from app.config import QWEN_06B_MODELS_ROOT, QWEN_MODELS_ROOT
from app.cpu_scheduler import get_cpu_scheduler
from app.pocket_engine import POCKET_CLONED_DIR
from app.tts_engine import _split_chunks, preprocess_text
from app.voice_fx import _phase_vocoder_stretch, normalize_voice_level

QWEN_MODELS_DIR = QWEN_MODELS_ROOT
QWEN_06B_MODELS_DIR = QWEN_06B_MODELS_ROOT
QWEN_VOICES_DIR = QWEN_MODELS_DIR / "voices"

SAMPLE_RATE = 24000
_CYRILLIC_RE = re.compile(r"[а-яА-ЯёЁ]")


class Qwen3TtsEngine:
    """100% offline Qwen3-TTS-12Hz-1.7B-Base voice cloning engine (GPU CUDA / CPU).

    Shares cloned voice samples with xVibePocketTTS (`models/pocket-tts/cloned_voices/`)
    and also scans `models/qwen3-tts/voices/`.
    If a matching `<name>.txt` transcript exists beside `<name>.wav`, automatically
    enables full ICL voice cloning (`x_vector_only_mode=False`); otherwise uses
    fast `x_vector_only_mode=True` with zero transcript required.
    """

    engine_id = "qwen3_tts"
    display_name = "Qwen3-TTS 1.7B (Топ-клон голоса, GPU CUDA)"

    def __init__(
        self,
        models_dir: Path = QWEN_MODELS_DIR,
        engine_id: str = "qwen3_tts",
        display_name: str = "Qwen3-TTS 1.7B",
    ):
        self.models_dir = Path(models_dir)
        self.engine_id = engine_id
        self.display_name = display_name
        self.voices_dir = QWEN_VOICES_DIR
        self.voices_dir.mkdir(parents=True, exist_ok=True)
        POCKET_CLONED_DIR.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._model = None
        self._prompt_cache: "OrderedDict[str, object]" = OrderedDict()
        self._voices_cache: Tuple[float, Dict[str, Dict[str, str]]] = (0.0, {})
        self._ready = False
        self._preferred_device: str = "gpu"
        self.active_provider: str = "GPU CUDA"

    @property
    def is_ready(self) -> bool:
        return self._ready and self._model is not None

    def is_installed(self) -> bool:
        return (self.models_dir / "model.safetensors").exists() and (
            self.models_dir / "speech_tokenizer" / "model.safetensors"
        ).exists()

    def set_device(self, device: str) -> None:
        dev = "cpu" if str(device).lower() == "cpu" else "gpu"
        with self._lock:
            if dev == self._preferred_device:
                return
            self._preferred_device = dev
            if self._model is not None:
                # Reload cleanly with matching dtype (bf16 on CUDA, fp32 on CPU)
                self.unload()
                self.load()
            else:
                self.active_provider = "CPU" if dev == "cpu" else "GPU CUDA"

    def clear_voice_cache(self) -> None:
        with self._lock:
            self._prompt_cache.clear()
            self._voices_cache = (0.0, {})

    def unload(self) -> None:
        """Free ~4.3 GB GPU VRAM immediately when switching back to lighter engines."""
        with self._lock:
            self._prompt_cache.clear()
            self._voices_cache = (0.0, {})
            if self._model is not None:
                try:
                    del self._model
                except Exception:
                    pass
                self._model = None
            self._ready = False
            gc.collect()
            try:
                import torch

                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception:
                pass

    def discover_voices(self) -> Dict[str, Dict[str, str]]:
        from app.i18n import tr

        POCKET_CLONED_DIR.mkdir(parents=True, exist_ok=True)
        self.voices_dir.mkdir(parents=True, exist_ok=True)
        voices: Dict[str, Dict[str, str]] = {}
        allowed_exts = {".wav", ".mp3", ".ogg", ".flac"}
        qwen_tag = tr("voice_tag_qwen_clone")

        # Primary: shared cloned voices folder used by ZhanulVoice Cloner
        for folder in (POCKET_CLONED_DIR, self.voices_dir):
            entries = sorted(
                (p for p in folder.iterdir() if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in allowed_exts),
                key=lambda x: x.name.lower(),
            )
            for p in entries:
                key = f"clone:{p.stem}"
                if key in voices:
                    continue
                txt_path = p.with_suffix(".txt")
                has_txt = False
                try:
                    has_txt = txt_path.is_file() and txt_path.stat().st_size > 0
                except OSError:
                    has_txt = False
                tag = "Qwen3 ICL" if has_txt else qwen_tag
                voices[key] = {
                    "label": f"{p.stem} ({tag})",
                    "path": str(p),
                    "txt_path": str(txt_path) if has_txt else "",
                }
        return voices

    def _get_voices_fast(self) -> Dict[str, Dict[str, str]]:
        now = time.monotonic()
        ts, cached = self._voices_cache
        if cached and (now - ts) < 1.5:
            return cached
        voices = self.discover_voices()
        self._voices_cache = (now, voices)
        return voices

    def load(self, progress_cb: Optional[Callable[[str], None]] = None) -> None:
        with self._lock:
            if self.is_ready:
                return
            if not self.is_installed():
                raise FileNotFoundError(
                    f"Веса Qwen3-TTS не найдены в {self.models_dir}"
                )

            import torch
            from qwen_tts import Qwen3TTSModel

            use_cuda = self._preferred_device == "gpu" and torch.cuda.is_available()
            if not use_cuda:
                sched = get_cpu_scheduler()
                if sched.is_active:
                    alloc = sched.get_allocation(refresh=True)
                    sched.set_torch_threads_override(alloc.num_threads)
            device_map = "cuda:0" if use_cuda else "cpu"
            # On AVX2 CPUs without native BF16 (mkldnn_bf16=False), bf16 was measured
            # 29.5x slower on prompt and >6x slower on generation vs fp32; keep fp32 on CPU.
            dtype = torch.bfloat16 if use_cuda else torch.float32
            mode_lbl = "GPU CUDA (bf16)" if use_cuda else "CPU (fp32)"

            if progress_cb:
                progress_cb(f"Загрузка {self.display_name} ({mode_lbl})...")

            if use_cuda:
                gc.collect()
                torch.cuda.empty_cache()

            self._model = Qwen3TTSModel.from_pretrained(
                str(self.models_dir),
                device_map=device_map,
                dtype=dtype,
                attn_implementation="sdpa",
            )
            self._prompt_cache.clear()
            self.active_provider = "GPU CUDA" if use_cuda else "CPU"
            self._ready = True
            if progress_cb:
                progress_cb(f"{self.display_name} готов ({self.active_provider})!")

    def _get_clone_prompt(self, voice_key: str):
        voices = self._get_voices_fast()
        if not voices:
            raise RuntimeError(
                "Для Qwen3-TTS 1.7B Base нужен хотя бы один образец голоса (.wav).\n"
                "Добавьте клон через «+ Клон голоса» или KokoroVoice Cloner!"
            )
        if voice_key not in voices:
            voices = self.discover_voices()
            self._voices_cache = (time.monotonic(), voices)
        if voice_key not in voices:
            voice_key = next(iter(voices))

        meta = voices[voice_key]
        path = Path(meta["path"])
        txt_path = Path(meta["txt_path"]) if meta.get("txt_path") else None

        wav_mtime = path.stat().st_mtime_ns
        txt_mtime = txt_path.stat().st_mtime_ns if (txt_path and txt_path.exists()) else 0
        cache_key = f"{voice_key}:{wav_mtime}:{txt_mtime}:{self.active_provider}"

        if cache_key in self._prompt_cache:
            self._prompt_cache.move_to_end(cache_key)
            return self._prompt_cache[cache_key]
        # Bounded LRU prompt cache (max 8 entries) to prevent CUDA VRAM growth
        for old_k in [k for k in self._prompt_cache if k.startswith(f"{voice_key}:")]:
            self._prompt_cache.pop(old_k, None)
        while len(self._prompt_cache) >= 8:
            self._prompt_cache.popitem(last=False)
        # Load audio cleanly as (mono_float32, sr) tuple so qwen_tts never needs ffmpeg/sox
        data, sr = sf.read(str(path), dtype="float32", always_2d=True)
        mono = np.mean(data, axis=1).astype(np.float32)
        max_samples = int(sr * 20.0)
        if mono.size > max_samples:
            mono = mono[:max_samples]

        ref_text = None
        x_vec_only = True
        if txt_path and txt_path.exists():
            txt_content = txt_path.read_text(encoding="utf-8", errors="ignore").strip()
            if txt_content:
                ref_text = txt_content
                x_vec_only = False

        prompt = self._model.create_voice_clone_prompt(
            ref_audio=(mono, int(sr)),
            ref_text=ref_text,
            x_vector_only_mode=x_vec_only,
        )
        self._prompt_cache[cache_key] = prompt
        return self._prompt_cache[cache_key]

    def synthesize_stream(
        self,
        text: str,
        voice: str = "",
        speed: float = 1.0,
        ignore_urls: bool = True,
        expand_slang: bool = False,
        temperature: float = 0.45,
    ) -> Iterator[Tuple[np.ndarray, int]]:
        if not self.is_ready:
            self.load()

        clean = preprocess_text(
            text, ignore_urls=ignore_urls, expand_slang=expand_slang, keep_latin=True
        )
        if not clean:
            return

        speed_val = float(np.clip(speed, 0.6, 1.6))
        temp_val = float(np.clip(temperature, 0.05, 1.4))
        do_sample = temp_val >= 0.08
        top_p = 0.85 if temp_val <= 0.60 else 0.95
        segments = _split_chunks(clean, max_chars=240)

        import torch

        with self._lock:
            prompt = self._get_clone_prompt(voice)
            for seg in segments:
                if seg and seg[-1] not in ".!?…":
                    seg = seg + "."
                # Space-pad very short phrases (< 4 words / <= 14 chars) so neural TTS doesn't mumble them
                if len(seg.split()) < 4 or len(seg) <= 14:
                    seg = "    " + seg
                lang = "Russian" if _CYRILLIC_RE.search(seg) else "Auto"
                max_toks = max(90, min(700, int(len(seg) * 3.2) + 50))
                with torch.inference_mode():
                    wavs, sr = self._model.generate_voice_clone(
                        text=seg,
                        language=lang,
                        voice_clone_prompt=prompt,
                        do_sample=do_sample,
                        temperature=max(0.08, temp_val),
                        subtalker_temperature=max(0.15, temp_val),
                        top_p=top_p,
                        repetition_penalty=1.10,
                        max_new_tokens=max_toks,
                    )
                if not wavs:
                    continue
                arr = np.asarray(wavs[0], dtype=np.float32).squeeze()
                if arr.ndim != 1 or arr.size == 0:
                    continue
                if abs(speed_val - 1.0) >= 0.04:
                    arr = _phase_vocoder_stretch(arr, rate=speed_val)
                yield normalize_voice_level(arr), int(sr)
