"""Official-source TTS model catalog & downloader into <AppDir>/VoiceModels.

All models are downloaded strictly from their official HuggingFace repositories.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from app.config import (
    MODELS_DIR,
    PIPER_MODELS_ROOT,
    POCKET_MODELS_ROOT,
    QWEN_06B_MODELS_ROOT,
    QWEN_MODELS_ROOT,
)
from app.i18n import tr


@dataclass(frozen=True)
class ModelSpec:
    engine_id: str
    speed_tier: str       # Fast | Medium | Slow
    short_name: str       # e.g. Kokoro-RU 82M
    device_tag: str       # CPU | GPU | CPU / GPU
    extra_tag: str        # e.g. "" or "clone" / "top_clone"
    repo_id: str          # Official HuggingFace repo ID
    official_url: str     # Official web page shown to user before download
    approx_size: str      # Human-readable download size
    target_dir: Path      # Local folder under VoiceModels/
    allow_patterns: Optional[tuple[str, ...]] = None


MODEL_CATALOG: tuple[ModelSpec, ...] = (
    ModelSpec(
        engine_id="kokoro_ru",
        speed_tier="Fast",
        short_name="Kokoro-RU 82M",
        device_tag="CPU / GPU",
        extra_tag="",
        repo_id="zaakirio/kokoro-ru",
        official_url="https://huggingface.co/zaakirio/kokoro-ru",
        approx_size="~650 MB",
        target_dir=MODELS_DIR,
        allow_patterns=(
            "onnx/*",
            "voices/*",
            "config.json",
            "kokoro-config.json",
            "tokenizer*",
            "ru_g2p.py",
            "espeak-data/**",
        ),
    ),
    ModelSpec(
        engine_id="piper_onnx",
        speed_tier="Fast",
        short_name="Piper ONNX · Irina/Dmitri",
        device_tag="CPU",
        extra_tag="",
        repo_id="rhasspy/piper-voices",
        official_url="https://huggingface.co/rhasspy/piper-voices",
        approx_size="~130 MB",
        target_dir=PIPER_MODELS_ROOT,
        allow_patterns=(
            "ru/ru_RU/irina/medium/ru_RU-irina-medium.onnx*",
            "ru/ru_RU/dmitri/medium/ru_RU-dmitri-medium.onnx*",
        ),
    ),
    ModelSpec(
        engine_id="pocket_tts",
        speed_tier="Medium",
        short_name="xVibePocketTTS",
        device_tag="CPU / GPU · RECOMMENDED",
        extra_tag="clone",
        repo_id="genvoice/xVibePocketTTS",
        official_url="https://huggingface.co/genvoice/xVibePocketTTS",
        approx_size="~480 MB",
        target_dir=POCKET_MODELS_ROOT,
    ),
    ModelSpec(
        engine_id="qwen3_tts_06b",
        speed_tier="Medium",
        short_name="Qwen3-TTS 0.6B",
        device_tag="CPU / GPU",
        extra_tag="clone",
        repo_id="Qwen/Qwen3-TTS-12Hz-0.6B-Base",
        official_url="https://huggingface.co/Qwen/Qwen3-TTS-12Hz-0.6B-Base",
        approx_size="~1.8 GB",
        target_dir=QWEN_06B_MODELS_ROOT,
    ),
    ModelSpec(
        engine_id="qwen3_tts",
        speed_tier="Slow",
        short_name="Qwen3-TTS 1.7B",
        device_tag="CPU / GPU",
        extra_tag="top_clone",
        repo_id="Qwen/Qwen3-TTS-12Hz-1.7B-Base",
        official_url="https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-Base",
        approx_size="~4.3 GB",
        target_dir=QWEN_MODELS_ROOT,
    ),
)

MODEL_BY_ID: dict[str, ModelSpec] = {m.engine_id: m for m in MODEL_CATALOG}


def is_model_installed(engine_id: str) -> bool:
    if engine_id == "kokoro_ru":
        has_onnx = (MODELS_DIR / "onnx" / "model.onnx").exists() or (
            MODELS_DIR / "onnx" / "model_dima.onnx"
        ).exists()
        return has_onnx and (MODELS_DIR / "ru_g2p.py").exists() and (MODELS_DIR / "espeak-data" / "ru_dict").exists()
    if engine_id == "piper_onnx":
        return PIPER_MODELS_ROOT.exists() and any(PIPER_MODELS_ROOT.glob("*.onnx"))
    if engine_id == "pocket_tts":
        return (POCKET_MODELS_ROOT / "model" / "model.safetensors").exists() and (
            POCKET_MODELS_ROOT / "model" / "tokenizer.model"
        ).exists()
    if engine_id == "qwen3_tts_06b":
        return (QWEN_06B_MODELS_ROOT / "model.safetensors").exists() and (
            QWEN_06B_MODELS_ROOT / "speech_tokenizer" / "model.safetensors"
        ).exists()
    if engine_id == "qwen3_tts":
        return (QWEN_MODELS_ROOT / "model.safetensors").exists() and (
            QWEN_MODELS_ROOT / "speech_tokenizer" / "model.safetensors"
        ).exists()
    return False


def format_model_label(spec: ModelSpec, installed: bool) -> str:
    """Format model dropdown label: Speed (Model Name [· Clone]) · CPU / GPU [· download]."""
    name = spec.short_name
    if spec.extra_tag == "clone":
        name = f"{name} · {tr('model_tag_clone')}"
    elif spec.extra_tag == "top_clone":
        name = f"{name} · {tr('model_tag_top_clone')}"
    base = f"{spec.speed_tier} ({name}) · {spec.device_tag}"
    if not installed:
        return f"{base} · {tr('model_dl_badge', size=spec.approx_size)}"
    return base


def download_official_model(
    engine_id: str,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> Path:
    """Download an official model into VoiceModels/<model> from HuggingFace."""
    spec = MODEL_BY_ID.get(engine_id)
    if spec is None:
        raise ValueError(f"Unknown model id: {engine_id}")

    from huggingface_hub import constants as hf_constants
    from huggingface_hub import hf_hub_download, snapshot_download

    spec.target_dir.mkdir(parents=True, exist_ok=True)
    if progress_cb:
        progress_cb(tr("model_dl_progress", name=spec.short_name, url=spec.official_url))

    # Temporarily enable online HuggingFace download ONLY during explicit user-approved download
    prev_hf = os.environ.pop("HF_HUB_OFFLINE", None)
    prev_tf = os.environ.pop("TRANSFORMERS_OFFLINE", None)
    prev_const = getattr(hf_constants, "HF_HUB_OFFLINE", False)
    hf_constants.HF_HUB_OFFLINE = False
    try:
        if engine_id == "piper_onnx":
            files = [
                ("ru/ru_RU/irina/medium/ru_RU-irina-medium.onnx", "ru_RU-irina-medium.onnx"),
                ("ru/ru_RU/irina/medium/ru_RU-irina-medium.onnx.json", "ru_RU-irina-medium.onnx.json"),
                ("ru/ru_RU/dmitri/medium/ru_RU-dmitri-medium.onnx", "ru_RU-dmitri-medium.onnx"),
                ("ru/ru_RU/dmitri/medium/ru_RU-dmitri-medium.onnx.json", "ru_RU-dmitri-medium.onnx.json"),
            ]
            for remote, local_name in files:
                if progress_cb:
                    progress_cb(tr("model_dl_file", name=local_name))
                src = hf_hub_download(
                    repo_id=spec.repo_id,
                    filename=remote,
                    local_dir=str(spec.target_dir),
                    local_files_only=False,
                )
                dst = spec.target_dir / local_name
                src_p = Path(src)
                if src_p.resolve() != dst.resolve() and not dst.exists():
                    import shutil
                    shutil.move(str(src_p), str(dst))
            # Remove empty nested directories left behind by hf_hub_download
            nested_ru = spec.target_dir / "ru"
            if nested_ru.is_dir():
                for d in sorted(nested_ru.rglob("*"), reverse=True):
                    if d.is_dir():
                        try:
                            d.rmdir()
                        except OSError:
                            pass
                try:
                    nested_ru.rmdir()
                except OSError:
                    pass
        else:
            kwargs = {
                "repo_id": spec.repo_id,
                "local_dir": str(spec.target_dir),
                "local_files_only": False,
            }
            if spec.allow_patterns:
                kwargs["allow_patterns"] = list(spec.allow_patterns)
            snapshot_download(**kwargs)
    finally:
        hf_constants.HF_HUB_OFFLINE = prev_const
        if prev_hf is not None:
            os.environ["HF_HUB_OFFLINE"] = prev_hf
        if prev_tf is not None:
            os.environ["TRANSFORMERS_OFFLINE"] = prev_tf

    if not is_model_installed(engine_id):
        raise RuntimeError(f"Model files missing after download from {spec.repo_id}")

    return spec.target_dir
