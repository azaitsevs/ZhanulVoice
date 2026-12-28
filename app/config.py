from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List

APP_NAME = "ZhanulVoice"

# When launched by ZhanulVoice.exe smart bootstrapper (`ZHANULVOICE_APP_DIR`) or directly frozen,
# APP_DIR is the folder containing ZhanulVoice.exe, so VoiceModels/ and user_settings.json live
# right beside the .exe.
_env_app_dir = os.environ.get("ZHANULVOICE_APP_DIR", "").strip()
if _env_app_dir:
    BASE_DIR = Path(__file__).resolve().parent.parent
    APP_DIR = Path(_env_app_dir).resolve()
    VOICE_MODELS_ROOT = APP_DIR / "VoiceModels"
elif getattr(sys, "frozen", False):
    BASE_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    APP_DIR = Path(sys.executable).resolve().parent
    VOICE_MODELS_ROOT = APP_DIR / "VoiceModels"
else:
    BASE_DIR = Path(__file__).resolve().parent.parent
    APP_DIR = BASE_DIR
    if (APP_DIR / "VoiceModels").exists():
        VOICE_MODELS_ROOT = APP_DIR / "VoiceModels"
    elif (APP_DIR / "models").exists():
        VOICE_MODELS_ROOT = APP_DIR / "models"
    else:
        VOICE_MODELS_ROOT = APP_DIR / "VoiceModels"

MODELS_DIR = VOICE_MODELS_ROOT / "kokoro-ru"
PIPER_MODELS_ROOT = VOICE_MODELS_ROOT / "piper"
POCKET_MODELS_ROOT = VOICE_MODELS_ROOT / "pocket-tts"
QWEN_MODELS_ROOT = VOICE_MODELS_ROOT / "qwen3-tts"
QWEN_06B_MODELS_ROOT = VOICE_MODELS_ROOT / "qwen3-tts-0.6b"
CONFIG_PATH = APP_DIR / "user_settings.json"

def _default_phrases() -> List[str]:
    from app.i18n import get_default_phrases

    return get_default_phrases("ru")


@dataclass
class AppConfig:
    engine_id: str = "pocket_tts"  # pocket_tts | kokoro_ru | qwen3_tts_06b | qwen3_tts | piper_onnx
    compute_device: str = "gpu"  # gpu | cpu
    cpu_smart_mode: str = "auto"  # auto | reserve | eco | off
    voice: str = "male_deep"  # male_deep, female_silky, dima, sveta, or cloned voice name
    speed: float = 1.0
    pitch_semitones: float = 0.0  # -6.0 .. +6.0 semitones
    brightness: float = 0.0  # -5.0 .. +5.0 timbre EQ
    temperature: float = 0.50  # 0.10 .. 1.20 generation stability vs expressiveness
    voice_gain_db: float = 0.0  # -12.0 .. +30.0 dB extra voice preamp gain
    volume: float = 1.0
    mic_device: str = ""  # Empty = auto-detect KokoroMicro / CABLE Input
    monitor_enabled: bool = True
    monitor_device: str = ""  # Empty = default system output
    monitor_volume: float = 0.85
    auto_audio_routing: bool = True  # Continuously auto-select virtual mic + active headphones & reclaim Windows default mic
    steam_watcher_enabled: bool = True  # Auto-speak messages typed in Steam Chat
    tilde_overlay_enabled: bool = True  # Open chat overlay on custom hotkey (default ` / ё)
    overlay_hotkey_vk: int = 0xC0  # Win32 VK code for main overlay (default 0xC0 = ` / ё)
    overlay_hotkey_mods: str = ""  # Modifiers: "", "Ctrl", "Alt", "Shift", "Ctrl+Shift", etc.
    overlay_auto_hide: bool = True  # Hide overlay after pressing Enter
    interrupt_previous: bool = False  # False = finish 1st message + 0.3s pause -> 2nd message
    expand_slang: bool = False  # Expand abbreviations like щас->сейчас (OFF by default)
    ignore_slash_commands: bool = True  # Skip /me, /invite, etc.
    ignore_urls: bool = True  # Skip pure http(s):// links
    bg_audio_path: str = ""  # Optional attached audio/beat (WAV/MP3/OGG/FLAC)
    bg_volume: float = 0.40  # Background beat volume (0.05..1.5)
    bg_loop: bool = True  # Loop background beat continuously
    bg_ducking: bool = True  # Gently duck beat while Kokoro speaks
    loopback_volume: float = 1.0  # Per-window loopback volume into mic (0.10..2.0)
    loopback_ducking: bool = True  # Gently duck window audio while Kokoro speaks
    soundboard_volume: float = 1.0  # Soundboard SFX volume (0.10..3.0)
    soundboard_overlap: bool = False  # True = layer multiple SFX; False = new SFX replaces previous
    soundboard_slots: Dict[str, Dict[str, str]] = field(default_factory=dict)  # "1".."9" -> {path, name}
    stop_hotkey_mod: str = "Alt"  # "", "Alt", "Ctrl", "Shift", "`", or "A".."Z"
    stop_hotkey_digit: str = "0"  # "0".."9"
    quick_phrases: List[str] = field(default_factory=_default_phrases)

    # Custom UI Appearance & Themes
    theme_id: str = "cyber_violet"  # cyber_violet | midnight_blue | emerald_night | warm_amber | ruby_obsidian | graphite | daylight
    custom_accent: str = ""  # Optional "#RRGGBB" override; empty = theme default
    bg_image_path: str = ""  # Custom wallpaper path (PNG/JPG/WEBP/BMP)
    bg_image_fit: str = "cover"  # cover | contain | center
    bg_image_dim: int = 58  # 0..95 (%) scrim overlay over wallpaper for legibility
    bg_image_blur: int = 4  # 0..24 (px) gaussian blur on wallpaper
    bg_card_opacity: int = 84  # 40..100 (%) glass panel opacity when wallpaper is set
    bg_image_in_overlay: bool = False  # Also show wallpaper inside tilde overlay
    ui_font_size: int = 13  # 12 (compact) | 13 (normal) | 14 (large)
    ui_radius_scale: str = "normal"  # sharp | normal | rounded
    overlay_opacity: int = 100  # 65..100 (%) overlay window opacity (100 = crisp ClearType text)
    ui_language: str = ""  # Empty = auto-detect Windows UI language on first launch

    def __post_init__(self) -> None:
        try:
            vk = int(self.overlay_hotkey_vk)
        except Exception:
            vk = 0xC0
        self.overlay_hotkey_vk = vk if 1 <= vk <= 0xFE else 0xC0
        self.overlay_hotkey_mods = (
            self.overlay_hotkey_mods if isinstance(self.overlay_hotkey_mods, str) else ""
        )

    @classmethod
    def load(cls) -> "AppConfig":
        if CONFIG_PATH.exists():
            try:
                raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
                valid_keys = {f.name for f in cls.__dataclass_fields__.values()}
                filtered = {k: v for k, v in raw.items() if k in valid_keys}
                return cls(**filtered)
            except Exception:
                pass
        return cls()

    def save(self) -> None:
        data = json.dumps(asdict(self), ensure_ascii=False, indent=2)
        tmp_path = CONFIG_PATH.with_name(f"{CONFIG_PATH.name}.{os.getpid()}.tmp")
        tmp_path.write_text(data, encoding="utf-8")
        os.replace(tmp_path, CONFIG_PATH)
