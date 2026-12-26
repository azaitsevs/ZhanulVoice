from __future__ import annotations

import gc
import importlib.util
import json
import os
import re
import sys
import threading
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Dict, Iterator, List, Optional, Tuple

import numpy as np

from app.config import MODELS_DIR
from app.cpu_scheduler import get_cpu_scheduler

if TYPE_CHECKING:
    import onnxruntime as ort

_ORT_MODULE = None
_ORT_LOCK = threading.Lock()


def _get_ort():
    """Lazy-load onnxruntime (+ CUDA DLL paths) on first engine load so GUI starts in <0.7s!"""
    global _ORT_MODULE
    if _ORT_MODULE is None:
        with _ORT_LOCK:
            if _ORT_MODULE is None:
                _register_nvidia_dll_paths()
                import onnxruntime as _ort

                _ORT_MODULE = _ort
    return _ORT_MODULE


def _register_nvidia_dll_paths() -> None:
    """Expose torch/lib (highest precedence), nvidia/*/bin, and CUDA bin DLLs for Windows.

    Keeping `torch/lib` ahead of `nvidia/cudnn/bin` prevents WinError 127 when switching
    from ONNX Runtime GPU (Kokoro/Piper) to PyTorch CUDA (PocketTTS/Qwen3) in one session.
    """
    if os.name != "nt":
        return
    torch_libs: List[Path] = []
    nv_bins: List[Path] = []
    cuda_bins: List[Path] = []
    for sp in sys.path:
        tlib = Path(sp) / "torch" / "lib"
        if tlib.is_dir():
            torch_libs.append(tlib)
        nv_root = Path(sp) / "nvidia"
        if nv_root.is_dir():
            for bin_dir in sorted(nv_root.glob("*/bin")):
                if bin_dir.is_dir():
                    nv_bins.append(bin_dir)
    cuda_path = os.environ.get("CUDA_PATH")
    if cuda_path:
        cbin = Path(cuda_path) / "bin"
        if cbin.is_dir():
            cuda_bins.append(cbin)

    ordered = torch_libs + nv_bins + cuda_bins
    path_parts = os.environ.get("PATH", "").split(os.pathsep)
    new_prefix: List[str] = []
    seen = set()
    for d in ordered:
        s = str(d)
        if s in seen:
            continue
        seen.add(s)
        try:
            os.add_dll_directory(s)
        except Exception:
            pass
        if s not in path_parts:
            new_prefix.append(s)
    if new_prefix:
        os.environ["PATH"] = os.pathsep.join(new_prefix + path_parts)


REPO_ID = "zaakirio/kokoro-ru"
SAMPLE_RATE = 24000

VOICE_INFO: Dict[str, Dict[str, str]] = {
    "dima": {
        "label": "Дима (мужской)",
        "model_file": "onnx/model_dima.onnx",
        "voice_file": "voices/dima.bin",
    },
    "sveta": {
        "label": "Света (женский)",
        "model_file": "onnx/model.onnx",
        "voice_file": "voices/sveta.bin",
    },
    "masha": {
        "label": "Маша (женский)",
        "model_file": "onnx/model.onnx",
        "voice_file": "voices/masha.bin",
    },
    "sveta_masha": {
        "label": "Света + Маша (микс 50/50)",
        "model_file": "onnx/model.onnx",
        "blend": "sveta:0.5,masha:0.5",
    },
}

_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_EMOTE_CODE_RE = re.compile(r":[a-zA-Z0-9_+-]{2,32}:")
_SMILEY_RE = re.compile(r"(?:[:;=8][-o*']?[)D(\[\]pP/\\|]+)|(?:\){2,}|\({2,})")
_NUMBER_RE = re.compile(r"(?<![а-яА-ЯёЁa-zA-Z])(-?\d+(?:[.,]\d+)?)(%?)(?![а-яА-ЯёЁa-zA-Z])")
_LATIN_WORD_RE = re.compile(r"\b[a-zA-Z][a-zA-Z0-9]{0,31}\b")

# Common gaming / chat slang & abbreviations -> natural spoken Russian
_CHAT_SLANG: Dict[str, str] = {
    "спс": "спасибо",
    "пасиб": "спасибо",
    "пж": "пожалуйста",
    "пжлст": "пожалуйста",
    "плиз": "пожалуйста",
    "пож": "пожалуйста",
    "ок": "окей",
    "оке": "окей",
    "кст": "кстати",
    "чд": "что делаешь",
    "кд": "как дела",
    "имхо": "имхо",
    "афк": "а эф ка",
    "гг": "джи джи",
    "изи": "изи",
    "сорян": "сорян",
    "прив": "привет",
    "здарова": "здарова",
    "ща": "сейчас",
    "щас": "сейчас",
    "сек": "секунду",
    "мин": "минуту",
    "тг": "телеграм",
    "дс": "дискорд",
    "вк": "вэ ка",
    "лвл": "левел",
    "хп": "хэ пэ",
    "дмг": "дамаг",
    "кста": "кстати",
    "мб": "может быть",
    "нзч": "не за что",
    "бб": "пока",
    "лан": "ладно",
    "пон": "понятно",
    "норм": "нормально",
    "го": "погнали",
    "че": "чего",
    "чё": "чего",
    "сори": "извини",
    "ку": "привет",
    "ток": "только",
    "чет": "что-то",
    "чёт": "что-то",
    "хз": "не знаю",
    # English chat acronyms / gaming terms only (real English words go to IPA phonetic pronouncer!)
    "ok": "оке́й",
    "okay": "оке́й",
    "gg": "джи джи́",
    "gl": "джи э́ль",
    "hf": "эйч э́ф",
    "glhf": "джи эль эйч э́ф",
    "wp": "дабл ю пи́",
    "afk": "а эф ка́",
    "brb": "би ар би́",
    "thx": "сэ́нкс",
    "ty": "сэ́нк ю",
    "pls": "пли́з",
    "plz": "пли́з",
    "bro": "бро́",
    "lol": "ло́л",
    "lmao": "лма́о",
    "omg": "оу эм джи́",
    "wtf": "вэ тэ э́ф",
    "idk": "ай ди ке́й",
    "cs": "ка э́с",
    "csgo": "ка эс го́у",
    "cs2": "ка эс два́",
    "dota": "до́та",
    "pubg": "па́бг",
    "valorant": "валора́нт",
    "minecraft": "майнкра́фт",
    "kokoro": "ко́коро",
    "fps": "эф пэ э́с",
    "tts": "тэ тэ э́с",
    "ez": "и́зи",
    "gpu": "джи пи ю́",
    "cpu": "си пи ю́",
    "vpn": "ви пи э́н",
    "ssd": "эс эс ди́",
    "ai": "э́й ай",
    "ui": "ю а́й",
    "api": "э́й пи ай",
    "rosh": "роша́н",
    "ult": "ульта́",
    "gank": "га́нк",
    "ward": "ва́рд",
    "mic": "ма́йк",
}

_ACUTE = "\u0301"
_RU_VOWELS_SET = set("аеёиоуыэюя")
_EN_ESPEAK_LOCK = threading.Lock()
_EN_ESPEAK_BACKEND = None

# Ordered longest-first English IPA (en-us) -> natural Russian phonetic transcription with stress
_EN_IPA_RULES = [
    # Palatalized y + vowel
    ("juː", "ью"), ("jʊ", "ью"), ("ju", "ью"), ("jɑː", "я"), ("jæ", "я"),
    ("jɔː", "ё"), ("joʊ", "йоу"), ("jə", "е"), ("jɛ", "е"), ("jeɪ", "ей"),
    # Affricates
    ("tʃ", "ч"), ("dʒ", "дж"),
    # Diphthongs & r-colored / long vowels
    ("eɪ", "эй"), ("aɪ", "ай"), ("ɔɪ", "ой"), ("aʊ", "ау"), ("oʊ", "оу"),
    ("ɪə", "иа"), ("eə", "эа"), ("ʊə", "уа"),
    ("ɑːɹ", "ар"), ("ɔːɹ", "ор"), ("ɜːɹ", "ёр"),
    ("iː", "и"), ("uː", "у"), ("ɑː", "а"), ("ɔː", "о"), ("ɜː", "ёр"),
    ("ɚ", "эр"), ("ɝ", "ёр"), ("əɹ", "эр"),
    # Single vowels
    ("æ", "э"), ("ɛ", "э"), ("e", "э"), ("ɪ", "и"), ("i", "и"),
    ("ɒ", "о"), ("ɔ", "о"), ("ɑ", "а"), ("ʌ", "а"), ("ɐ", "а"),
    ("ʊ", "у"), ("u", "у"), ("ə", "э"), ("ᵻ", "и"),
    # Consonants
    ("ŋɡ", "нг"), ("ŋk", "нк"), ("ŋ", "нг"),
    ("ʃ", "ш"), ("ʒ", "ж"), ("θ", "с"), ("ð", "з"),
    ("ɹ", "р"), ("r", "р"), ("ɾ", "т"), ("ʔ", "т"),
    ("w", "в"), ("j", "й"), ("h", "х"),
    ("p", "п"), ("b", "б"), ("t", "т"), ("d", "д"),
    ("k", "к"), ("ɡ", "г"), ("g", "г"),
    ("f", "ф"), ("v", "в"), ("s", "с"), ("z", "з"),
    ("m", "м"), ("n", "н"), ("l", "л"), ("ɫ", "л"),
]


def _get_en_espeak():
    global _EN_ESPEAK_BACKEND
    if _EN_ESPEAK_BACKEND is None:
        import espeakng_loader
        from phonemizer.backend import EspeakBackend
        from phonemizer.backend.espeak.wrapper import EspeakWrapper

        EspeakWrapper.set_library(espeakng_loader.get_library_path())
        kokoro_espeak = MODELS_DIR / "espeak-data"
        if kokoro_espeak.is_dir():
            EspeakWrapper.set_data_path(str(kokoro_espeak))
        else:
            EspeakWrapper.set_data_path(espeakng_loader.get_data_path())
        _EN_ESPEAK_BACKEND = EspeakBackend(
            "en-us", preserve_punctuation=False, with_stress=True
        )
    return _EN_ESPEAK_BACKEND


def _ipa_to_russian_phonetic(ipa: str) -> str:
    s = ipa.strip().replace("ˌ", "")
    # Move primary stress mark before 'j' when it sits between 'j' and vowel (e.g. bjˈuː -> bˈjuː)
    s = re.sub(r"jˈ(?=[uʊɑæɔoəɛe])", "ˈj", s)
    out: List[str] = []
    i = 0
    pending_stress = False
    while i < len(s):
        ch = s[i]
        if ch == "ˈ":
            pending_stress = True
            i += 1
            continue
        if ch in ("ː", "̩", "̯", " "):
            i += 1
            continue
        matched = False
        for src, dst in _EN_IPA_RULES:
            if s.startswith(src, i):
                piece = dst
                if piece == "ью" and (not out or out[-1][-1] in _RU_VOWELS_SET):
                    piece = "ю"
                if pending_stress:
                    for idx, c in enumerate(piece):
                        if c in _RU_VOWELS_SET:
                            if c != "ё":
                                piece = piece[: idx + 1] + _ACUTE + piece[idx + 1 :]
                            pending_stress = False
                            break
                out.append(piece)
                i += len(src)
                matched = True
                break
        if not matched:
            i += 1
    res = "".join(out)
    return res.replace("йу", "ю").replace("йа", "я").replace("йэ", "е")


@lru_cache(maxsize=2048)
def _english_word_to_russian(word_low: str) -> str:
    try:
        with _EN_ESPEAK_LOCK:
            eb = _get_en_espeak()
            ipa_list = eb.phonemize([word_low])
        if ipa_list and ipa_list[0].strip():
            ru = _ipa_to_russian_phonetic(ipa_list[0])
            if ru:
                return ru
    except Exception:
        pass
    out = word_low
    for src, dst in _LATIN_DIGRAPHS:
        out = out.replace(src, dst)
    return "".join(_LATIN_SINGLE.get(ch, ch) for ch in out)

_LATIN_DIGRAPHS = [
    ("shch", "щ"),
    ("sch", "ш"),
    ("ch", "ч"),
    ("sh", "ш"),
    ("zh", "ж"),
    ("kh", "х"),
    ("ts", "ц"),
    ("th", "з"),
    ("ph", "ф"),
    ("qu", "кв"),
    ("ck", "к"),
    ("oo", "у"),
    ("ee", "и"),
    ("ea", "и"),
    ("ai", "ей"),
    ("ay", "ей"),
    ("ey", "ей"),
    ("oi", "ой"),
    ("oy", "ой"),
    ("ou", "ау"),
    ("ow", "оу"),
    ("ya", "я"),
    ("yo", "ё"),
    ("yu", "ю"),
    ("ye", "е"),
]

_LATIN_SINGLE = {
    "a": "а",
    "b": "б",
    "c": "к",
    "d": "д",
    "e": "е",
    "f": "ф",
    "g": "г",
    "h": "х",
    "i": "и",
    "j": "дж",
    "k": "к",
    "l": "л",
    "m": "м",
    "n": "н",
    "o": "о",
    "p": "п",
    "q": "к",
    "r": "р",
    "s": "с",
    "t": "т",
    "u": "у",
    "v": "в",
    "w": "в",
    "x": "кс",
    "y": "и",
    "z": "з",
}


def _transliterate_latin(word: str) -> str:
    low = word.lower()
    if low in _CHAT_SLANG:
        return _CHAT_SLANG[low]
    # Split trailing digits so e.g. "dota2" -> "до́та 2"
    m = re.match(r"^([a-z]+)(\d+)$", low)
    if m:
        return f"{_transliterate_latin(m.group(1))} {m.group(2)}"
    return _english_word_to_russian(low)


def _replace_number(match: re.Match) -> str:
    num_str = match.group(1).replace(",", ".")
    percent = match.group(2)
    try:
        if "." in num_str:
            val = float(num_str)
        else:
            val = int(num_str)
        from num2words import num2words

        spoken = num2words(val, lang="ru")
        if percent:
            spoken += " процентов"
        return spoken
    except Exception:
        return match.group(0)


def preprocess_text(
    text: str,
    ignore_urls: bool = True,
    expand_slang: bool = False,
    keep_latin: bool = False,
) -> str:
    """Normalize chat text into clean speakable Russian (or bilingual when keep_latin=True)."""
    if not text:
        return ""
    s = text.strip()
    if ignore_urls:
        s = _URL_RE.sub("", s)
    s = _EMOTE_CODE_RE.sub("", s)
    s = _SMILEY_RE.sub("", s)
    if not keep_latin:
        s = _LATIN_WORD_RE.sub(lambda m: _transliterate_latin(m.group(0)), s)
    s = _NUMBER_RE.sub(_replace_number, s)

    # Optional Russian slang expansion (OFF by default — short words are instead
    # space-padded in the neural engines so "щас"/"чё" stay untouched and sound crisp!)
    if expand_slang:
        def _expand_ru(m: re.Match) -> str:
            w = m.group(0)
            return _CHAT_SLANG.get(w.lower(), w)

        s = re.sub(r"\b[а-яА-ЯёЁ]+\b", _expand_ru, s)

    # Keep only Russian/Latin letters, digits, basic punctuation and stress marks (no artificial word chopping)
    s = re.sub(r"[^\w\s.,!?;:\-–—()'\"+́]", " ", s)
    s = s.replace("_", " ")

    # Collapse repeated punctuation & whitespace
    s = re.sub(r"([!?.,])\1+", r"\1", s)
    s = re.sub(r"\s+", " ", s).strip()

    # Must contain at least one letter to speak
    if not re.search(r"[а-яА-ЯёЁa-zA-Z]", s):
        return ""
    # Ensure clean terminal punctuation on short phrases so neural EOS stops cleanly without weird endings
    if len(s) <= 24 and s[-1] not in ".!?…":
        s = s + "."
    return s


def _split_chunks(text: str, max_chars: int = 180) -> List[str]:
    """Keep normal phrases intact; split ONLY long text into sentence-level chunks.

    Short/normal messages (<= max_chars) are NEVER chopped at punctuation so
    phrases like 'Привет! Как дела?' stay one natural unbroken utterance.
    Longer texts (> max_chars) are split at sentence boundaries and packed up
    to max_chars (or split at commas/spaces for mega-long single sentences).
    """
    clean = text.strip()
    if not clean:
        return []
    if len(clean) <= max_chars:
        return [clean]

    parts = re.split(r"(?<=[.!?\n;…])\s+", clean)
    chunks: List[str] = []
    cur = ""

    def _flush() -> None:
        nonlocal cur
        if cur:
            chunks.append(cur)
            cur = ""

    for part in parts:
        part = part.strip()
        if not part:
            continue
        if len(part) <= max_chars:
            if cur and len(cur) + 1 + len(part) <= max_chars:
                cur = f"{cur} {part}"
            else:
                _flush()
                cur = part
            continue

        # Sentence itself exceeds max_chars: flush previous, then split at commas/spaces
        _flush()
        subparts = re.split(r"(?<=,)\s+", part)
        buf = ""
        for sp in subparts:
            if len(buf) + len(sp) + 1 <= max_chars:
                buf = f"{buf} {sp}".strip()
            else:
                if buf:
                    chunks.append(buf)
                if len(sp) <= max_chars:
                    buf = sp
                else:
                    words = sp.split()
                    buf = ""
                    for w in words:
                        if len(buf) + len(w) + 1 <= max_chars:
                            buf = f"{buf} {w}".strip()
                        else:
                            if buf:
                                chunks.append(buf)
                            buf = w
        if buf:
            chunks.append(buf)

    _flush()
    return chunks


class KokoroRuEngine:
    """Thread-safe Russian Kokoro-82M ONNX TTS Engine with CUDA GPU & LRU cache."""

    def __init__(self, models_dir: Path = MODELS_DIR):
        self.models_dir = Path(models_dir)
        self._lock = threading.RLock()
        self._g2p = None
        self._vocab: Dict[str, int] = {}
        self._sessions: Dict[str, ort.InferenceSession] = {}
        self._styles: Dict[str, np.ndarray] = {}
        self._cache: "OrderedDict[Tuple[str, str, int], np.ndarray]" = OrderedDict()
        self._cache_max = 64
        self._ready = False
        self._preferred_device: str = "gpu"
        self.active_provider: str = "CPU"

    def set_device(self, device: str) -> None:
        dev = "cpu" if str(device).lower() == "cpu" else "gpu"
        with self._lock:
            if dev == self._preferred_device:
                return
            self._preferred_device = dev
            self._sessions.clear()
            self.active_provider = "CPU" if dev == "cpu" else "GPU CUDA"

    def unload(self) -> None:
        """Free Kokoro ONNX sessions and phrase cache from RAM / VRAM."""
        with self._lock:
            self._sessions.clear()
            self._cache.clear()
            self._g2p = None
            self._ready = False
            gc.collect()

    @property
    def is_ready(self) -> bool:
        return self._ready

    def ensure_models_downloaded(
        self, progress_cb: Optional[Callable[[str], None]] = None
    ) -> None:
        self.models_dir.mkdir(parents=True, exist_ok=True)
        required_files = [
            "ru_g2p.py",
            "config.json",
            "kokoro-config.json",
            "espeak-data/ru_dict",
            "onnx/model.onnx",
            "onnx/model_dima.onnx",
            "voices/dima.bin",
            "voices/sveta.bin",
            "voices/masha.bin",
        ]
        missing = [f for f in required_files if not (self.models_dir / f).exists()]
        # Keep any HF cache strictly inside the tts/models folder and disable telemetry
        os.environ.setdefault("HF_HOME", str(self.models_dir / ".hf_cache"))
        os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
        if missing:
            if progress_cb:
                progress_cb("Загрузка моделей Kokoro-RU с HuggingFace (~650 МБ)...")
            from huggingface_hub import snapshot_download

            snapshot_download(
                repo_id=REPO_ID,
                local_dir=str(self.models_dir),
                allow_patterns=[
                    "ru_g2p.py",
                    "config.json",
                    "kokoro-config.json",
                    "espeak-data/**",
                    "onnx/model.onnx",
                    "onnx/model_dima.onnx",
                    "voices/*.bin",
                ],
            )
        else:
            # All models are present locally — enforce 100% offline local mode
            os.environ["HF_HUB_OFFLINE"] = "1"
            os.environ["TRANSFORMERS_OFFLINE"] = "1"

    def load(
        self,
        progress_cb: Optional[Callable[[str], None]] = None,
        initial_voice: str = "dima",
    ) -> None:
        with self._lock:
            if self._ready:
                return
            self.ensure_models_downloaded(progress_cb=progress_cb)

            if progress_cb:
                progress_cb("Инициализация русского словаря ударений (RUAccent + eSpeak)...")

            # Point phonemizer to bundled espeak-ng.dll from espeakng-loader
            import espeakng_loader
            from phonemizer.backend.espeak.wrapper import EspeakWrapper

            EspeakWrapper.set_library(espeakng_loader.get_library_path())

            # Dynamically import ru_g2p.py from models_dir so _PROJECT points to models_dir
            ru_g2p_path = self.models_dir / "ru_g2p.py"
            spec = importlib.util.spec_from_file_location("kokoro_ru_g2p", str(ru_g2p_path))
            if spec is None or spec.loader is None:
                raise RuntimeError(f"Не удалось загрузить {ru_g2p_path}")
            mod = importlib.util.module_from_spec(spec)
            sys.modules["kokoro_ru_g2p"] = mod
            spec.loader.exec_module(mod)

            import ruaccent as ruaccent_pkg
            from app.ruaccent_shared import get_shared_ruaccent, process_russian_stress

            shared_acc = get_shared_ruaccent()

            class _NoopRUAccent:
                def load(self, *args, **kwargs):
                    return None

            # Reuse the process-wide shared RUAccent singleton without modifying ru_g2p.py
            orig_ruaccent_cls = ruaccent_pkg.RUAccent
            orig_patch_fn = getattr(mod, "_patch_token_type_ids", None)
            ruaccent_pkg.RUAccent = _NoopRUAccent
            if orig_patch_fn is not None:
                mod._patch_token_type_ids = lambda _acc: None
            try:
                self._g2p = mod.RuG2P(
                    espeak_data=self.models_dir / "espeak-data",
                    vocab_path=self.models_dir / "kokoro-config.json",
                )
            finally:
                ruaccent_pkg.RUAccent = orig_ruaccent_cls
                if orig_patch_fn is not None:
                    mod._patch_token_type_ids = orig_patch_fn

            self._g2p._accent = shared_acc
            _plus_to_acute = mod._plus_to_acute
            self._g2p.accentuate = lambda text: _plus_to_acute(
                process_russian_stress(text, skip_regex="")
            )
            # Compat shim: misaki 0.7.x EspeakG2P returns str, while ru_g2p expects (ps, tokens)
            _orig_espeak = self._g2p._espeak

            def _compat_espeak(text: str):
                res = _orig_espeak(text)
                return res if isinstance(res, tuple) else (res, None)

            self._g2p._espeak = _compat_espeak

            cfg_path = self.models_dir / "config.json"
            if not cfg_path.exists():
                cfg_path = self.models_dir / "kokoro-config.json"
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            self._vocab = {c: int(i) for c, i in cfg["vocab"].items()}

            if progress_cb:
                progress_cb("Загрузка нейросети Kokoro ONNX...")

            # Load all built-in + custom .bin style packs and blended mixes
            self.discover_voices()
            self._load_all_styles()

            voices_map = self.discover_voices()
            init_v = initial_voice if initial_voice in voices_map else "dima"
            self._get_session(voices_map[init_v]["model_file"])
            self._ready = True

            # Warmup inference so the very first user phrase has zero cold-start lag
            try:
                if progress_cb:
                    progress_cb(f"Прогрев нейросети ({self.active_provider})...")
                self._synth_single_chunk("Привет!", init_v, 1.0)
            except Exception:
                pass

            if progress_cb:
                progress_cb(f"Kokoro-RU готов ({self.active_provider})!")

    def discover_voices(self) -> Dict[str, Dict[str, str]]:
        """Return built-in Kokoro-RU voices plus any extra `.bin` packs dropped in voices/."""
        from app.i18n import tr

        label_keys = {
            "dima": "voice_dima",
            "sveta": "voice_sveta",
            "masha": "voice_masha",
            "sveta_masha": "voice_sveta_masha",
        }
        voices = {}
        for k, v in VOICE_INFO.items():
            entry = dict(v)
            if k in label_keys:
                entry["label"] = tr(label_keys[k])
            voices[k] = entry
        voices_dir = self.models_dir / "voices"
        if voices_dir.is_dir():
            extra_tag = tr("voice_tag_extra")
            for bin_path in sorted(voices_dir.glob("*.bin")):
                stem = bin_path.stem
                if stem not in voices:
                    voices[stem] = {
                        "label": f"{stem} ({extra_tag})",
                        "model_file": "onnx/model.onnx",
                        "voice_file": f"voices/{bin_path.name}",
                    }
        return voices

    def _load_all_styles(self) -> None:
        voices = self.discover_voices()
        # First load file-backed voicepacks
        for voice_key, meta in voices.items():
            if "voice_file" in meta:
                vpath = self.models_dir / meta["voice_file"]
                if vpath.exists():
                    arr = np.fromfile(str(vpath), dtype=np.float32)
                    if arr.size == 510 * 256:
                        self._styles[voice_key] = arr.reshape(510, 256)
        # Then compute blended voice mixes (e.g. sveta:0.5,masha:0.5)
        for voice_key, meta in voices.items():
            if "blend" in meta:
                acc = np.zeros((510, 256), dtype=np.float32)
                total_w = 0.0
                for part in meta["blend"].split(","):
                    name, w_str = part.split(":")
                    w = float(w_str)
                    if name in self._styles:
                        acc += self._styles[name] * w
                        total_w += w
                if total_w > 0:
                    self._styles[voice_key] = acc / total_w

    def _get_session(self, rel_model_file: str) -> "ort.InferenceSession":
        if rel_model_file not in self._sessions:
            # Keep only ONE active primary ONNX session in RAM at a time to avoid holding 620+ MB.
            if self._sessions:
                self._sessions.clear()
                gc.collect()
            ort = _get_ort()
            opts = ort.SessionOptions()
            get_cpu_scheduler().configure_ort_session_options(opts)
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            model_path = self.models_dir / rel_model_file

            available = ort.get_available_providers()
            sess: Optional[ort.InferenceSession] = None
            if self._preferred_device == "gpu" and "CUDAExecutionProvider" in available:
                try:
                    cuda_opts = {
                        "arena_extend_strategy": "kSameAsRequested",
                        "cudnn_conv_algo_search": "HEURISTIC",
                    }
                    sess = ort.InferenceSession(
                        str(model_path),
                        sess_options=opts,
                        providers=[
                            ("CUDAExecutionProvider", cuda_opts),
                            "CPUExecutionProvider",
                        ],
                    )
                    if "CUDAExecutionProvider" in sess.get_providers():
                        self.active_provider = "GPU CUDA"
                except Exception as exc:
                    print(f"[KokoroRuEngine] CUDA init fallback to CPU: {exc}")
                    sess = None

            if sess is None:
                sess = ort.InferenceSession(
                    str(model_path),
                    sess_options=opts,
                    providers=["CPUExecutionProvider"],
                )
                self.active_provider = "CPU"

            self._sessions[rel_model_file] = sess
        return self._sessions[rel_model_file]

    def _normalize_audio(self, combined: np.ndarray) -> np.ndarray:
        if combined.size == 0:
            return combined.astype(np.float32)
        rms = float(np.sqrt(np.mean(combined ** 2)))
        if rms > 1e-4:
            gain = min(0.14 / rms, 4.0)
            combined = combined * gain
        peak = float(np.max(np.abs(combined)))
        if peak > 0.95:
            combined = combined * (0.95 / peak)
        return combined.astype(np.float32)

    def _safe_g2p(self, chunk: str) -> str:
        """Run RUAccent + eSpeak G2P with automatic eSpeak-only fallback on ONNX errors."""
        try:
            ipa, _oov = self._g2p(chunk)
            if ipa and ipa.strip():
                return ipa
        except Exception as exc:
            print(f"[KokoroRuEngine] RUAccent fallback for {chunk[:40]!r}: {exc}")
        try:
            ipa, _oov = self._g2p._from_marked(self._g2p._brackets(chunk))
            return ipa or ""
        except Exception:
            return ""

    def _run_onnx(
        self, sess: ort.InferenceSession, ids: List[int], style_pack: np.ndarray, speed_val: float
    ) -> np.ndarray:
        if len(ids) > 508:
            ids = ids[:508]
        style_idx = max(0, min(len(ids) - 1, 509))
        input_ids = np.array([[0, *ids, 0]], dtype=np.int64)
        style = np.ascontiguousarray(style_pack[style_idx][None, :], dtype=np.float32)
        speed_arr = np.array([speed_val], dtype=np.float32)

        outputs = sess.run(
            None,
            {
                "input_ids": input_ids,
                "style": style,
                "speed": speed_arr,
            },
        )
        wav = np.asarray(outputs[0], dtype=np.float32).squeeze()
        if wav.ndim != 1 or wav.size == 0:
            return np.zeros(0, dtype=np.float32)
        return self._normalize_audio(wav)

    def _get_cpu_fallback_session(self, rel_model_file: str) -> "ort.InferenceSession":
        key = f"cpu_fallback::{rel_model_file}"
        if key not in self._sessions:
            ort = _get_ort()
            opts = ort.SessionOptions()
            get_cpu_scheduler().configure_ort_session_options(opts)
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            self._sessions[key] = ort.InferenceSession(
                str(self.models_dir / rel_model_file),
                sess_options=opts,
                providers=["CPUExecutionProvider"],
            )
        return self._sessions[key]

    def reset_cpu_sessions(self) -> None:
        """Clear cached CPU ONNX sessions so new Smart CPU thread settings take effect immediately."""
        with self._lock:
            if self._preferred_device == "cpu" or self.active_provider == "CPU":
                self._sessions.clear()

    def _synth_single_chunk(self, chunk: str, voice: str, speed_val: float) -> np.ndarray:
        voices = self.discover_voices()
        if voice not in voices:
            voice = "dima"
        if voice not in self._styles:
            self._load_all_styles()
        meta = voices[voice]
        model_file = meta["model_file"]
        sess = self._get_session(model_file)
        style_pack = self._styles[voice]

        ipa = self._safe_g2p(chunk)
        ids = [self._vocab[c] for c in ipa if c in self._vocab]
        if not ids:
            return np.zeros(0, dtype=np.float32)

        # Try primary session (GPU or CPU); on rare ONNX INVALID_ARGUMENT, retry padded or on CPU
        try:
            return self._run_onnx(sess, ids, style_pack, speed_val)
        except Exception as exc1:
            print(f"[KokoroRuEngine] ONNX retry for {chunk[:40]!r} (len={len(ids)}): {exc1}")
            # Retry 1: add trailing period / slight pause to stabilize ultra-short inputs
            ipa2 = self._safe_g2p(chunk.rstrip(".!?") + ".")
            ids2 = [self._vocab[c] for c in ipa2 if c in self._vocab] or ids
            try:
                return self._run_onnx(sess, ids2, style_pack, speed_val)
            except Exception:
                # Retry 2: fall back to CPUExecutionProvider for this utterance
                cpu_sess = self._get_cpu_fallback_session(model_file)
                return self._run_onnx(cpu_sess, ids2, style_pack, speed_val)

    def synthesize_stream(
        self,
        text: str,
        voice: str = "dima",
        speed: float = 1.0,
        ignore_urls: bool = True,
        expand_slang: bool = False,
        temperature: float = 0.45,
    ) -> Iterator[Tuple[np.ndarray, int]]:
        """Yield normalized 24 kHz audio sentence-by-sentence for minimal time-to-first-sound."""
        if not self._ready:
            self.load()

        clean = preprocess_text(
            text, ignore_urls=ignore_urls, expand_slang=expand_slang
        )
        if not clean:
            return

        voices = self.discover_voices()
        if voice not in voices:
            voice = "dima"
        speed_val = float(np.clip(speed, 0.5, 2.0))
        cache_key = (clean, voice, int(round(speed_val * 100)))

        with self._lock:
            cached = self._cache.get(cache_key)
            if cached is not None:
                self._cache.move_to_end(cache_key)
                yield cached, SAMPLE_RATE
                return

        chunks = _split_chunks(clean)
        produced: List[np.ndarray] = []
        for chunk in chunks:
            with self._lock:
                wav = self._synth_single_chunk(chunk, voice, speed_val)
            if wav.size > 0:
                produced.append(wav)
                yield wav, SAMPLE_RATE

        # Cache short/single-sentence phrases in RAM for 0ms repeat playback
        if len(produced) == 1 and len(clean) <= 120:
            with self._lock:
                self._cache[cache_key] = produced[0]
                while len(self._cache) > self._cache_max:
                    self._cache.popitem(last=False)

    def prewarm_phrases(
        self,
        phrases: List[str],
        voice: str = "dima",
        speed: float = 1.0,
        expand_slang: bool = False,
    ) -> None:
        """Pre-synthesize quick phrases into RAM cache so 1-click replies have 0ms latency."""
        for p in phrases:
            if not self._ready:
                return
            try:
                for _ in self.synthesize_stream(
                    p, voice=voice, speed=speed, expand_slang=expand_slang
                ):
                    pass
            except Exception:
                pass

    def synthesize(
        self,
        text: str,
        voice: str = "dima",
        speed: float = 1.0,
        ignore_urls: bool = True,
        expand_slang: bool = False,
    ) -> Tuple[np.ndarray, int]:
        """Convert Russian text into float32 mono waveform at 24000 Hz."""
        parts = [
            wav
            for wav, _ in self.synthesize_stream(
                text, voice, speed, ignore_urls, expand_slang
            )
        ]
        if not parts:
            return np.zeros(0, dtype=np.float32), SAMPLE_RATE
        if len(parts) == 1:
            return parts[0], SAMPLE_RATE
        pause = np.zeros(int(SAMPLE_RATE * 0.06), dtype=np.float32)
        interleaved: List[np.ndarray] = []
        for idx, part in enumerate(parts):
            interleaved.append(part)
            if idx < len(parts) - 1:
                interleaved.append(pause)
        return np.concatenate(interleaved).astype(np.float32), SAMPLE_RATE
