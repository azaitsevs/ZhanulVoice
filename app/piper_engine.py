from __future__ import annotations

import gc
import json
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Dict, Iterator, List, Optional, Tuple

import numpy as np

from app.config import PIPER_MODELS_ROOT
from app.cpu_scheduler import get_cpu_scheduler
from app.tts_engine import _get_ort, _split_chunks, preprocess_text
from app.voice_fx import normalize_voice_level

if TYPE_CHECKING:
    import onnxruntime as ort

PIPER_MODELS_DIR = PIPER_MODELS_ROOT


class PiperOnnxEngine:
    """Drop-in Piper ONNX TTS engine.

    Place any Piper `.onnx` + `.onnx.json` model pair into `tts/models/piper/`
    (e.g. ru_RU-irina-medium.onnx, ru_RU-dmitri-medium.onnx, en_US-lessac-medium.onnx)
    and it will appear automatically in KokoroVoice!
    """

    engine_id = "piper_onnx"
    display_name = "Piper ONNX (пользовательские модели)"

    def __init__(self, models_dir: Path = PIPER_MODELS_DIR):
        self.models_dir = Path(models_dir)
        self.models_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._sessions: Dict[str, ort.InferenceSession] = {}
        self._configs: Dict[str, dict] = {}
        self._espeak_backends: Dict[str, object] = {}
        self._preferred_device: str = "gpu"
        self.active_provider: str = "CPU"
        self._ready = True

    def set_device(self, device: str) -> None:
        dev = "cpu" if str(device).lower() == "cpu" else "gpu"
        with self._lock:
            if dev == self._preferred_device:
                return
            self._preferred_device = dev
            self._sessions.clear()
            self.active_provider = "CPU" if dev == "cpu" else "GPU CUDA"

    def reset_cpu_sessions(self) -> None:
        """Clear cached CPU ONNX sessions so updated Smart CPU thread counts apply immediately."""
        with self._lock:
            if self._preferred_device == "cpu" or self.active_provider == "CPU":
                self._sessions.clear()

    def unload(self) -> None:
        """Free cached Piper ONNX sessions and model configs from RAM / VRAM."""
        with self._lock:
            self._sessions.clear()
            self._configs.clear()
            gc.collect()

    @property
    def is_ready(self) -> bool:
        return self._ready

    def discover_voices(self) -> Dict[str, Dict[str, str]]:
        """Scan `models/piper/` for `.onnx` files with matching `.onnx.json` configs."""
        self.models_dir.mkdir(parents=True, exist_ok=True)
        voices: Dict[str, Dict[str, str]] = {}
        for onnx_path in sorted(self.models_dir.glob("*.onnx")):
            cfg_path = Path(str(onnx_path) + ".json")
            if not cfg_path.exists():
                cfg_path = onnx_path.with_suffix(".json")
            if not cfg_path.exists():
                continue
            key = onnx_path.stem
            label = key
            try:
                cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
                lang = cfg.get("espeak", {}).get("voice", "")
                if lang:
                    label = f"{key} ({lang})"
            except Exception:
                pass
            voices[key] = {
                "label": label,
                "onnx_path": str(onnx_path),
                "cfg_path": str(cfg_path),
            }
        return voices

    def _get_espeak(self, lang: str):
        if lang not in self._espeak_backends:
            import espeakng_loader
            from phonemizer.backend import EspeakBackend
            from phonemizer.backend.espeak.wrapper import EspeakWrapper

            EspeakWrapper.set_library(espeakng_loader.get_library_path())
            EspeakWrapper.set_data_path(espeakng_loader.get_data_path())
            self._espeak_backends[lang] = EspeakBackend(
                language=lang,
                preserve_punctuation=True,
                with_stress=True,
            )
        return self._espeak_backends[lang]

    def _load_voice(self, voice_key: str) -> Tuple[str, ort.InferenceSession, dict]:
        voices = self.discover_voices()
        if voice_key not in voices:
            if not voices:
                raise RuntimeError(
                    "В папке VoiceModels/piper нет моделей (.onnx + .onnx.json)."
                )
            voice_key = next(iter(voices))

        if voice_key not in self._sessions:
            ort = _get_ort()
            meta = voices[voice_key]
            cfg = json.loads(Path(meta["cfg_path"]).read_text(encoding="utf-8"))
            opts = ort.SessionOptions()
            get_cpu_scheduler().configure_ort_session_options(opts)
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

            avail = ort.get_available_providers()
            providers = (
                ["CUDAExecutionProvider", "CPUExecutionProvider"]
                if (self._preferred_device == "gpu" and "CUDAExecutionProvider" in avail)
                else ["CPUExecutionProvider"]
            )
            sess = ort.InferenceSession(meta["onnx_path"], sess_options=opts, providers=providers)
            self.active_provider = (
                "GPU CUDA" if "CUDAExecutionProvider" in sess.get_providers() else "CPU"
            )
            self._sessions[voice_key] = sess
            self._configs[voice_key] = cfg

        return voice_key, self._sessions[voice_key], self._configs[voice_key]

    def _text_to_ids(self, text: str, cfg: dict) -> List[int]:
        lang = cfg.get("espeak", {}).get("voice", "ru")
        backend = self._get_espeak(lang)
        phonemes_list = backend.phonemize([text])
        phonemes = phonemes_list[0].strip() if phonemes_list else ""

        id_map: Dict[str, List[int]] = cfg.get("phoneme_id_map", {})
        ids: List[int] = []
        ids.extend(id_map.get("^", [1]))
        pad_id = id_map.get("_", [0])
        for ch in phonemes:
            if ch in id_map:
                ids.extend(id_map[ch])
                ids.extend(pad_id)
        ids.extend(id_map.get("$", [2]))
        return ids

    def synthesize_stream(
        self,
        text: str,
        voice: str = "",
        speed: float = 1.0,
        ignore_urls: bool = True,
        expand_slang: bool = False,
        temperature: float = 0.45,
    ) -> Iterator[Tuple[np.ndarray, int]]:
        clean = preprocess_text(text, ignore_urls=ignore_urls, expand_slang=expand_slang)
        if not clean:
            return

        speed_val = float(np.clip(speed, 0.5, 2.0))
        temp_scale = float(np.clip(temperature / 0.50, 0.40, 1.50))
        chunks = _split_chunks(clean)

        for chunk in chunks:
            with self._lock:
                resolved_key, sess, cfg = self._load_voice(voice)
                sr = int(cfg.get("audio", {}).get("sample_rate", 22050))
                inf = cfg.get("inference", {})
                noise_scale = float(inf.get("noise_scale", 0.667)) * temp_scale
                base_length_scale = float(inf.get("length_scale", 1.0))
                noise_w = float(inf.get("noise_w", 0.8)) * temp_scale

                ids = self._text_to_ids(chunk, cfg)
                if len(ids) <= 2:
                    continue

                inputs = {
                    "input": np.array([ids], dtype=np.int64),
                    "input_lengths": np.array([len(ids)], dtype=np.int64),
                    "scales": np.array(
                        [noise_scale, base_length_scale / speed_val, noise_w],
                        dtype=np.float32,
                    ),
                }
                # Multi-speaker Piper models also take optional sid
                input_names = {i.name for i in sess.get_inputs()}
                if "sid" in input_names:
                    inputs["sid"] = np.array([0], dtype=np.int64)

                try:
                    wav = np.asarray(sess.run(None, inputs)[0], dtype=np.float32).squeeze()
                except Exception as exc:
                    print(f"[PiperOnnxEngine] Retry on CPU for {chunk[:30]!r}: {exc}")
                    cpu_key = f"{resolved_key}__cpu"
                    if cpu_key not in self._sessions:
                        ort = _get_ort()
                        fb_opts = ort.SessionOptions()
                        get_cpu_scheduler().configure_ort_session_options(fb_opts)
                        self._sessions[cpu_key] = ort.InferenceSession(
                            self.discover_voices()[resolved_key]["onnx_path"],
                            sess_options=fb_opts,
                            providers=["CPUExecutionProvider"],
                        )
                    wav = np.asarray(self._sessions[cpu_key].run(None, inputs)[0], dtype=np.float32).squeeze()
                if wav.ndim == 1 and wav.size > 0:
                    yield normalize_voice_level(wav), sr
