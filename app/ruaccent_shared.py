from __future__ import annotations

from collections import OrderedDict
import gc
import os
import threading
from pathlib import Path
from typing import Optional, Tuple

import numpy as np

from app.config import VOICE_MODELS_ROOT

_LOAD_LOCK = threading.RLock()
_INFER_LOCK = threading.Lock()
_CACHE_LOCK = threading.Lock()

_ACCENT = None
_STRESS_CACHE: "OrderedDict[Tuple[str, str], str]" = OrderedDict()
_STRESS_CACHE_MAX = 4096


class _TokenTypeIdsShim:
    """Compatibility shim adding zero token_type_ids when transformers omits them."""

    def __init__(self, wrapped_tok):
        self._wrapped_tok = wrapped_tok

    def __call__(self, *args, **kwargs):
        enc = self._wrapped_tok(*args, **kwargs)
        if "token_type_ids" not in enc:
            enc["token_type_ids"] = np.zeros_like(enc["input_ids"])
        return enc

    def __getattr__(self, name):
        return getattr(self._wrapped_tok, name)


def is_shared_ruaccent_loaded() -> bool:
    """Return True if the shared RUAccent singleton is currently loaded in RAM."""
    return _ACCENT is not None


def get_shared_ruaccent():
    """Return the process-wide shared RUAccent singleton (tiny_mode=True, CPU)."""
    global _ACCENT
    acc = _ACCENT
    if acc is not None:
        return acc

    with _LOAD_LOCK:
        if _ACCENT is not None:
            return _ACCENT

        import onnxruntime as ort
        import sys

        orig_ort_session = ort.InferenceSession

        def _polite_ort_session(path_or_bytes, sess_options=None, providers=None, **kwargs):
            opts = sess_options if sess_options is not None else ort.SessionOptions()
            opts.intra_op_num_threads = 2
            opts.inter_op_num_threads = 1
            opts.enable_cpu_mem_arena = False
            for cfg_key, cfg_val in (
                ("session.intra_op.allow_spinning", "0"),
                ("session.inter_op.allow_spinning", "0"),
            ):
                try:
                    opts.add_session_config_entry(cfg_key, cfg_val)
                except Exception:
                    pass
            return orig_ort_session(
                path_or_bytes, sess_options=opts, providers=providers, **kwargs
            )

        # Patch onnxruntime.InferenceSession BEFORE importing ruaccent submodules,
        # plus any already-imported ruaccent.* module that captured it by value.
        patched_mods = []
        ort.InferenceSession = _polite_ort_session
        for mod_name, mod_obj in list(sys.modules.items()):
            if mod_name.startswith("ruaccent.") and getattr(mod_obj, "InferenceSession", None) is orig_ort_session:
                mod_obj.InferenceSession = _polite_ort_session
                patched_mods.append(mod_obj)

        import ruaccent as ruaccent_pkg
        from ruaccent import RUAccent

        # Prefer pre-installed dev venv ruaccent dir if it already has nn/;
        # otherwise persist downloaded ruaccent models inside VoiceModels/ruaccent
        # so frozen .exe builds never try to write into ephemeral _MEIPASS.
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
                tiny_mode=True,
            )
        finally:
            ort.InferenceSession = orig_ort_session
            for mod_obj in patched_mods:
                mod_obj.InferenceSession = orig_ort_session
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

        for attr in ("accent_model", "omograph_model", "stress_usage_predictor"):
            m = getattr(acc, attr, None)
            sess = getattr(m, "session", None)
            tok = getattr(m, "tokenizer", None)
            if sess is not None and tok is not None and not isinstance(tok, _TokenTypeIdsShim):
                if "token_type_ids" in {i.name for i in sess.get_inputs()}:
                    m.tokenizer = _TokenTypeIdsShim(tok)

        _ACCENT = acc
        return _ACCENT


def process_russian_stress(text: str, skip_regex: str = r"[^\w\s]") -> str:
    """Thread-safe LRU-cached Russian stress placement via the shared RUAccent singleton."""
    if not text:
        return text

    key = (text, skip_regex)
    with _CACHE_LOCK:
        cached = _STRESS_CACHE.get(key)
        if cached is not None:
            _STRESS_CACHE.move_to_end(key)
            return cached

    acc = get_shared_ruaccent()
    with _INFER_LOCK:
        if skip_regex:
            result = acc.process_all(text, skip_regex=skip_regex)
        else:
            result = acc.process_all(text)

    with _CACHE_LOCK:
        _STRESS_CACHE[key] = result
        _STRESS_CACHE.move_to_end(key)
        while len(_STRESS_CACHE) > _STRESS_CACHE_MAX:
            _STRESS_CACHE.popitem(last=False)
    return result


def unload_shared_ruaccent() -> None:
    """Release the shared RUAccent singleton from RAM."""
    global _ACCENT
    with _LOAD_LOCK:
        _ACCENT = None
        gc.collect()
