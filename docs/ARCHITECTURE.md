# ZhanulVoice Architecture

Technical reference for ZhanulVoice's modular desktop architecture, inference optimizations, real-time audio routing, and Windows build pipeline.

---

## 1. Repository Layout

```text
ZhanulVoice/
├── app/                          # Core Python application (22 modules)
│   ├── fonts/Inter-Variable.ttf  # Embedded Inter UI font (SIL OFL 1.1)
│   └── zhanulvoice.ico           # Multi-size Windows application icon
├── packaging/                    # Windows EXE & Inno Setup build pipeline
│   ├── build_release_exe.py      # Clean CPU venv + PyInstaller builder
│   ├── build_release_exe.bat     # One-click local build wrapper
│   └── installer.iss             # Inno Setup 6 installer script
├── scripts/
│   └── setup_kokoromicro.ps1     # VB-Audio Virtual Cable setup -> ZhanulMicro
├── icon/
│   └── icon.png                  # Master artwork for icon generation
├── docs/
│   ├── ARCHITECTURE.md           # This document
│   └── index.html                # Project showcase page (when synced)
├── .github/workflows/
│   └── build-release.yml         # Windows CI build + SHA-256 + provenance
├── setup_zhanulmicro.bat         # Root launcher for ZhanulMicro setup
├── start_zhanulvoice.bat         # Dev launcher for main window
├── start_cloner.bat              # Dev launcher for Voice Cloner studio
├── requirements.txt              # Python dependencies
├── LICENSE                       # All Rights Reserved (Source-Available)
└── README.md                     # Project overview
```

---

## 2. Module Map (`app/*.py`)

### UI, Shell, Theming & Localization

| Module | Lines | Key Classes / Role |
| :--- | ---: | :--- |
| `__init__.py` | 1 | Package metadata |
| `main.py` | 5820 | `KokoroMainWindow`, `KokoroChatOverlay`, `MicEqualizerWidget`, `ElidedButton`, `WorkerSignals` — main UI, soundboard, steam chat integration, tray icon, in-app CUDA/model banner, no-focus game overlay |
| `cloner_app.py` | 1121 | `VoiceClonerWindow`, `ClonerSignals` — standalone voice cloning studio for xVibePocketTTS and Qwen3-TTS |
| `ui_widgets.py` | 799 | `FramelessResizeFilter`, `ModernTitleBar`, `LiveAudioWaveWidget`, `ModelComboDelegate`, `ModelSelectorComboBox`, `SmoothPillButton` |
| `theme.py` | 1502 | `ThemeTokens` — 8 built-in themes (`midnight_blue`, `emerald_night`, `cyber_violet`, `warm_amber`, `ruby_obsidian`, `graphite`, `studio_paper`, `daylight`), custom accent generator, glass/wallpaper QSS |
| `wallpaper.py` | 231 | `WallpaperWidget` — cached HiDPI wallpaper renderer with cover/contain/center fit, blur, and dim scrim |
| `icons.py` | 532 | Vector UI glyphs, animated wave logo, multi-size Windows `.ico` writer, runtime combo/checkbox PNG cache |
| `i18n.py` | 1483 | 12-language localization catalog (`ru`, `en`, `zh`, `es`, `de`, `fr`, `pt`, `ja`, `ko`, `ar`, `cs`, `sk`), Windows UI language detection, positional-only `tr(_key, /, **kwargs)` |
| `config.py` | 124 | `AppConfig` — JSON persistence (`user_settings.json`), model root discovery (`models/` or `VoiceModels/`), overlay hotkey fields (`overlay_hotkey_vk`, `overlay_hotkey_mods`) |

### Speech Synthesis Engines & Runtime Setup

| Module | Lines | Key Classes / Role |
| :--- | ---: | :--- |
| `pocket_engine.py` | 818 | `PocketRuEngine` — xVibePocketTTS engine, cloned voice management, 1.5s `discover_voices()` TTL cache, `.state.safetensors` disk cache |
| `pocket_fast.py` | 951 | `FusedFlowNet`, `PocketFastRunner` — fused LSD FlowNet, precomputed RoPE, head-major KV cache `[2,1,H,T,D]`, adaptive batched Mimi `[1,2,4,6]`, CUDA Graph capture/replay, 2-Core Split gaming mode, 64-entry RAM phrase LRU cache |
| `tts_engine.py` | 964 | `KokoroRuEngine` — Kokoro-RU 82M ONNX engine with multi-voice mixing |
| `piper_engine.py` | 219 | `PiperOnnxEngine` — lightweight CPU-first Piper ONNX engine |
| `qwen_engine.py` | 271 | `Qwen3TtsEngine` — Qwen3-TTS 0.6B / 1.7B voice cloning engine |
| `ruaccent_shared.py` | 146 | `_TokenTypeIdsShim` — shared lazy RUAccent Russian stress resolver (polite CPU ORT: `intra=2`, `inter=1`, `allow_spinning=0`, `arena=False`) |
| `model_downloader.py` | 209 | `ModelSpec` — official HuggingFace catalog and downloader into `VoiceModels/` |
| `runtime_setup.py` | 341 | NVIDIA GPU detector and on-demand CUDA runtime downloader |

### Audio Pipeline, Loopback & DSP

| Module | Lines | Key Classes / Role |
| :--- | ---: | :--- |
| `audio_router.py` | 1219 | `AudioRouter`, `AudioDeviceInfo`, `_ContinuousResampler` — 4-channel WASAPI/PortAudio mixer (TTS, soundboard, background beat, app loopback), auto-ducking, mic isolation, FFT analyzer |
| `app_loopback.py` | 646 | `ProcessLoopbackCapturer`, `CapturableWindow` — native Windows 10/11 per-window WASAPI Process Loopback COM capture |
| `voice_fx.py` | 148 | Real-time vectorized fused speed+pitch+timbre DSP (`apply_voice_fx` & `StreamingVoiceFx`), normalization, and NaN/Inf sanitization |

### OS Integration, Hotkeys & CPU Scheduling

| Module | Lines | Key Classes / Role |
| :--- | ---: | :--- |
| `cpu_scheduler.py` | 789 | `SmartCpuScheduler`, `CpuTopology`, `CpuAllocation` — live per-core EMA load monitoring, hybrid P/E-core awareness, game detection, dynamic thread affinity and priority management, protected real-time thread registry |
| `steam_watcher.py` | 1205 | `SteamChatWatcher`, `KBDLLHOOKSTRUCT` — Steam chat watcher, `WH_KEYBOARD_LL` low-level hook + kernel `RegisterHotKey` (`WM_HOTKEY`) fallback, custom overlay hotkey capture & formatting, soundboard `1–9` and panic-mute `0`/`Alt+0` interception |

---

## 3. Core Pipelines

### A. TTS & Audio Routing Pipeline

```text
Text / Steam Chat / Quick Phrase
  -> RUAccent stress (ruaccent_shared.py)
  -> Selected TTS Engine (xVibePocketTTS / Kokoro-RU / Piper / Qwen3-TTS)
  -> Real-time DSP (voice_fx.py: pitch, timbre, gain, limiter)
  -> 4-channel AudioRouter (TTS + Soundboard 1-9 + Beat + WASAPI Process Loopback)
  -> Auto-Ducking + FFT level/wave analyzer
  -> Dual Output: ZhanulMicro virtual microphone + optional headphone monitor
```

### B. Turbo `xVibePocketTTS` (`pocket_fast.py`)

- **Shared optimizations:**
  - `FusedFlowNet` with precomputed LSD time steps (`s=0, t=1`), native `nn.LayerNorm`, and merged `adaLN` GEMM.
  - Precomputed RoPE tables and head-major KV cache `[2, 1, H, T, D]`.
  - Adaptive batched Mimi decoding (`[1, 2, 4, 6]`).
  - 64-entry RAM phrase LRU cache for instant replays of repeated lines.
  - Cloned voice `.state.safetensors` disk cache and 1.5s voice discovery TTL cache.
- **GPU path (NVIDIA CUDA):**
  - CUDA Graph capture/replay (`MAX_CAP=1024`) using a single reusable module-level `_CUDA_CAPTURE_STREAM` and explicit `graph.reset()` on release to prevent cuBLASLt workspace VRAM leaks.
- **CPU path:**
  - Always runs under `torch.no_grad()` (never `torch.inference_mode()`, because KV cache updates happen in-place).
  - Keeps FP32 on x86 CPUs lacking AVX-512 BF16.
  - In **Gaming Mode**, applies a **2-Core Split**: `torch.set_num_threads(1)` with FlowLM and Mimi pinned to two cool cores selected by `SmartCpuScheduler` at `BELOW_NORMAL` priority.

### C. Smart Game-Aware CPU Scheduler (`cpu_scheduler.py`)

- Continuously samples per-core CPU utilization (EMA-smoothed) and detects active games.
- Avoids Core 0 and heavily loaded game threads; prefers Intel E-cores on hybrid CPUs or cool logical cores on symmetric CPUs.
- Under heavy all-core DX12 saturation (`sel_avg >= 40%` or `avg_load >= 45%`) or active game detection, widens compute affinity to the game-safe non-Core-0/1 pool (`work_pool_mask`) and uses `NORMAL` priority when saturated in `auto` mode (`BELOW_NORMAL` in `eco`), with a 350 ms EMA min-sample guard and `_in_inference` protection against mid-synthesis re-pinning.
- Maintains a **protected thread registry** (`register_protected_current_thread()`): audio callbacks and the global `WH_KEYBOARD_LL` hook thread are never demoted below normal priority.

### D. No-Focus In-Game Overlay (`steam_watcher.py` + `main.py`)

- Opens with `WS_EX_NOACTIVATE` so borderless/windowed games stay active and never pause.
- Supports custom user-bound single keys or modifier combos (`overlay_hotkey_vk`, `overlay_hotkey_mods`, default `` ` `` / `~`).
- Uses a dual-layer trigger:
  1. Elevated `WH_KEYBOARD_LL` hook thread (`THREAD_PRIORITY_HIGHEST`, protected from scheduler demotion) with automatic self-healing.
  2. Kernel-level `RegisterHotKey` (`WM_HOTKEY`) fallback for non-printable keys and modifier combinations.
- Raises overlay above stubborn DirectX 12 windows via `HWND_NOTOPMOST -> HWND_TOPMOST` Z-order cycling with post-show re-assertion timers (`45 ms`, `160 ms`, `500 ms`).

---

## 4. Build & Release Pipeline

- `packaging/build_release_exe.py` creates/reuses an isolated CPU-only build venv (`.build_cpu_venv`), builds `dist/ZhanulVoice/ZhanulVoice.exe` via PyInstaller (storing intermediate work files and `.spec` under `build/`), and packages `dist/ZhanulVoice-Setup.exe` with Inno Setup 6 (`packaging/installer.iss`).
- Heavy NVIDIA CUDA DLLs and neural model weights are excluded from the installer and fetched on demand inside the app from official sources.
- `.github/workflows/build-release.yml` runs the entire build on `windows-latest`, generates `SHA256SUMS.txt`, attaches GitHub Build Provenance attestation, uploads workflow artifacts, and publishes assets automatically to GitHub Releases on `v*` tags.
