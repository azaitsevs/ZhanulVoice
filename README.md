<!-- File README.md · Extract the archive into the root of azaitsevs/ZhanulVoice -->
<p align="center">
  <img src="./assets/hero-banner.png" alt="ZhanulVoice — 3D Synthwave Banner" width="100%" />
</p>

<p align="center">
  <strong>English</strong> &nbsp;·&nbsp; <a href="./README.ru.md">Русский</a> &nbsp;·&nbsp; <a href="./README.zh-CN.md">简体中文</a>
</p>

<p align="center">
  <img src="./assets/icon.png" alt="ZhanulVoice icon" width="76" />
</p>

<h1 align="center">ZhanulVoice</h1>

<p align="center">
  <strong>Local AI Voice, Instant Voice Cloning, In-Game Soundboard & Per-Window Audio Routing straight to a virtual microphone for Steam, Discord & games — free for personal use, zero echo, no cloud APIs.</strong>
</p>

<p align="center">
  <a href="https://github.com/azaitsevs/ZhanulVoice/releases/latest">
    <img src="https://img.shields.io/badge/Download-ZhanulVoice--Setup.exe-db2777?style=for-the-badge&logo=windows&logoColor=ffffff&labelColor=281748" alt="Download ZhanulVoice-Setup.exe" />
  </a>
  <img src="https://img.shields.io/badge/Windows-10%20%2F%2011%20x64-0284c7?style=for-the-badge&labelColor=281748" alt="Windows 10 / 11 x64" />
  <img src="https://img.shields.io/badge/Python-3.11%E2%80%933.13-7c3aed?style=for-the-badge&logo=python&logoColor=ffffff&labelColor=281748" alt="Python 3.11–3.13" />
  <img src="https://img.shields.io/badge/PySide6-Qt%206-9333ea?style=for-the-badge&logo=qt&logoColor=ffffff&labelColor=281748" alt="PySide6 Qt 6" />
  <a href="https://github.com/azaitsevs/ZhanulVoice/actions/workflows/build-release.yml">
    <img src="https://img.shields.io/github/actions/workflow/status/azaitsevs/ZhanulVoice/build-release.yml?branch=main&style=for-the-badge&label=CI%20Build&labelColor=281748" alt="GitHub Actions Build Status" />
  </a>
  <img src="https://img.shields.io/badge/License-All%20Rights%20Reserved-f59e0b?style=for-the-badge&labelColor=281748" alt="License All Rights Reserved" />
  <img src="https://img.shields.io/badge/UI-12%20Languages-10b981?style=for-the-badge&labelColor=281748" alt="UI 12 Languages" />
</p>

<p align="center">
  <img src="./assets/divider.svg" alt="" width="100%" />
</p>

<p align="center">
  <img src="./assets/section-about.svg" alt="Overview" width="100%" />
</p>

ZhanulVoice combines local AI speech synthesis & voice cloning, a 9-slot soundboard, background loop beat, and per-window Windows audio routing in a single app. Everything runs locally through the ZhanulMicro virtual microphone with zero cloud subscriptions, character limits, or Discord echo.

<table>
  <tr>
    <td width="50%" valign="top">
      <h4>Who It Is For</h4>
      <ul>
        <li>Gamers in Steam, CS2, Dota 2, Valorant & VRChat who want text-to-voice, cloned voices, and 1-key memes over the game without Alt+Tab.</li>
        <li>Discord users & streamers routing YouTube, Spotify, or player audio into their mic without capturing teammates or creating echo.</li>
        <li>Players without a microphone or gaming late at night who want natural speech and 1-click quick phrases.</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <h4>Why It Stands Out</h4>
      <ul>
        <li>100% local & free for personal use (Source-Available) — no tokens, cloud APIs, or subscriptions.</li>
        <li>Smart Game-Aware CPU scheduler (Reserved zero-lag 3T pool + Windows MMCSS Pro Audio + auto-picks free cores / Intel E-cores) + automatic AGC 100% mic volume lock &amp; in-app NVIDIA CUDA setup.</li>
        <li>Customizable no-focus overlay (default <code>`</code> or any key/combo) via WS_EX_NOACTIVATE + dual-layer WH_KEYBOARD_LL / RegisterHotKey &amp; DX12 Z-order hardening.</li>
        <li>WASAPI Process Loopback + Auto-Ducking + 1-click ZhanulMicro install preserving default headphones.</li>
      </ul>
    </td>
  </tr>
</table>

<p align="center">
  <img src="./assets/divider.svg" alt="" width="100%" />
</p>

<p align="center">
  <img src="./assets/section-features.svg" alt="Features &amp; Interface" width="100%" />
</p>

### `01` &nbsp; Main Window, Quick Phrases & Steam Chat TTS

Type any phrase and press Enter to speak straight into ZhanulMicro. The 4-channel mixer combines TTS, soundboard, background beat & window audio with a live dB meter.

- 1-click Quick Phrases grid + in-RAM session history (double-click to replay any line)
- Steam chat capture: 0.3s queued or interrupt mode, skip /commands & URLs, automatic slang expansion
- 1-click VB-Audio Virtual Cable setup renamed to ZhanulMicro while preserving your default headphones

<p align="center">
  <a href="./assets/screenshots/01_main_chat.png"><img src="./assets/screenshots/01_main_chat.png" alt="Main Window: Chat, Quick Phrases &amp; Steam" width="820" /></a>
  <br />
  <sub><em>Type & speak with Enter, 1-click quick phrases, Steam chat capture (0.3s queue, skip /commands & URLs) and in-RAM session history.</em></sub>
</p>

---

### `02` &nbsp; No-Focus In-Game Overlay (Custom Hotkey / ` / Ctrl+Shift+Space)

A compact floating bar opens over windowed and borderless DX12 games via WS_EX_NOACTIVATE — your game never minimizes, loses focus, or pauses.

- Rebind to any key or combo right inside settings (default ` (grave) or Ctrl+Shift+Space) with dual-layer WH_KEYBOARD_LL + RegisterHotKey capture
- Live neon waveform, voice switcher, active-window broadcast trigger & pinned 1–9 SFX buttons
- Speak with Enter, silence everything with 0 / Alt+0 & auto-hide immediately after triggering

<p align="center">
  <a href="./assets/screenshots/07_game_overlay.png"><img src="./assets/screenshots/07_game_overlay.png" alt="No-Focus In-Game Overlay (` / tilde)" width="760" /></a>
  <br />
  <sub><em>Floats over windowed & borderless games via WS_EX_NOACTIVATE with live neon waveform, window-to-mic routing, pinned 1–9 SFX & auto-hide.</em></sub>
</p>

---

### `03` &nbsp; Built-In 9-Slot Soundboard (1–9) + Panic Mute Alt+0

Replaces standalone soundboards: preloaded MP3, WAV, OGG, FLAC & M4A clips routed instantly to both virtual mic and headphones.

- Two playback modes: overlap multiple sounds at once or replace the currently playing clip
- Global panic-mute hotkey (default Alt+0) intercepted cleanly so the digit never leaks into the game
- Instant trigger from both the main window and the in-game overlay via keys 1–9

<p align="center">
  <a href="./assets/screenshots/02_soundboard.png"><img src="./assets/screenshots/02_soundboard.png" alt="9-Slot Soundboard (1–9) &amp; Panic Mute Alt+0" width="820" /></a>
  <br />
  <sub><em>Preloaded MP3/WAV/OGG/FLAC/M4A clips on keys 1–9, overlap toggle, and global Alt+0 silence hotkey intercepted cleanly before the game.</em></sub>
</p>

---

### `04` &nbsp; Voice Cloning Studio, Real-Time DSP & ZhanulMicro Routing

Drop a 5–20s voice sample into ZhanulVoice Cloner and shape the output in real time — zero cloud APIs, tokens, or character quotas.

- Cloning studio: import WAV, MP3, OGG, FLAC & .safetensors with automatic silence trimming & normalization
- Real-time DSP: 0.6x–1.6x speed, -6..+6 semitone pitch, timbre, temperature & -12..+30 dB preamp
- Independent virtual mic & headphone monitor volume sliders plus instant Test Voice preview

<p align="center">
  <a href="./assets/screenshots/03_voice_audio.png"><img src="./assets/screenshots/03_voice_audio.png" alt="Voice DSP Controls &amp; ZhanulMicro Routing" width="820" /></a>
  <br />
  <sub><em>Live speed (0.6x–1.6x), pitch (-6..+6 st), timbre, temperature & gain (-12..+30 dB) sliders, voice cloning studio & headphone monitoring.</em></sub>
</p>

---

### `05` &nbsp; Background Beat & Per-Window Audio Routing with Zero Echo

WASAPI Process Loopback captures audio from a single chosen app (YouTube, Spotify, media player) straight into your mic with zero Discord voices or echo.

- Auto-Ducking smoothly lowers window music while your TTS voice plays, then restores volume
- Looping background beat player + With Beat toggle to attach music directly to your next phrase
- Monitor Mic button lets you verify the exact mix your teammates hear in Discord or games

<p align="center">
  <a href="./assets/screenshots/05_beat_window.png"><img src="./assets/screenshots/05_beat_window.png" alt="Background Beat &amp; Per-Window Audio (WASAPI)" width="820" /></a>
  <br />
  <sub><em>WASAPI Process Loopback streams only a chosen app (YouTube/Spotify) to your virtual mic with zero Discord echo, Auto-Ducking & live dB meter.</em></sub>
</p>

<p align="center">
  <img src="./assets/divider.svg" alt="" width="100%" />
</p>

<p align="center">
  <img src="./assets/section-quickstart.svg" alt="Quick Start" width="100%" />
</p>

<table>
  <tr>
    <td width="33%" valign="top">
      <h4><code>01</code> &nbsp; Install the App</h4>
      <p>Download ZhanulVoice-Setup.exe (~318 MB) from GitHub Releases and install. Opens immediately on CPU out of the box.</p>
    </td>
    <td width="33%" valign="top">
      <h4><code>02</code> &nbsp; Auto Model & CUDA Setup</h4>
      <p>The built-in downloader fetches your chosen model from HuggingFace into VoiceModels/ and auto-installs NVIDIA CUDA (with manual proxy/mirror fallback).</p>
    </td>
    <td width="33%" valign="top">
      <h4><code>03</code> &nbsp; Enable ZhanulMicro</h4>
      <p>Click Install ZhanulMicro (auto-installs and renames VB-Audio Virtual Cable while keeping your default headphones) and select ZhanulMicro in Steam or Discord.</p>
    </td>
  </tr>
</table>

<p align="center">
  <img src="./assets/divider.svg" alt="" width="100%" />
</p>

<p align="center">
  <img src="./assets/section-models.svg" alt="5 Local AI Models" width="100%" />
</p>

<p align="center">
  <a href="./assets/screenshots/04_models_selector.png"><img src="./assets/screenshots/04_models_selector.png" alt="5 Local AI Engines (CPU &amp; NVIDIA CUDA)" width="820" /></a>
  <br />
  <sub><em>Switch between xVibePocketTTS (RECOMMENDED), Kokoro-RU 82M, Piper ONNX, and Qwen3-TTS 0.6B / 1.7B in one dropdown with 1-click download.</em></sub>
</p>

| Model | Speed | Hardware | Size | Highlights | Source |
| :--- | :---: | :---: | :---: | :--- | :--- |
| **xVibePocketTTS** ⭐ *(RECOMMENDED)* | Fast | `CPU / GPU` | ~480 MB | Natural Russian speech + CUDA Graph (~20 ms TTFA) + 2-Core Split gaming mode + 5–20s voice cloning | `genvoice/xVibePocketTTS` |
| **Kokoro-RU 82M** | Fast | `CPU / GPU` | ~650 MB | Fast Russian TTS (Dima, Sveta, Masha + 50/50 mix) + accurate RUAccent stress | `zaakirio/kokoro-ru` |
| **Piper ONNX** | Fast | `CPU` | ~130 MB | Ultra-lightweight instant TTS on any CPU (Irina / Dmitri + custom .onnx) | `rhasspy/piper-voices` |
| **Qwen3-TTS 0.6B** | Medium | `CPU / GPU` | ~1.8 GB | Compact next-generation voice cloning model | `Qwen/Qwen3-TTS-12Hz-0.6B-Base` |
| **Qwen3-TTS 1.7B** | Slow | `CPU / GPU` | ~4.3 GB | Maximum studio-grade voice cloning quality (including ICL with transcript) | `Qwen/Qwen3-TTS-12Hz-1.7B-Base` |

- **Real-Time DSP:** speed 0.6x–1.6x, pitch -6..+6 semitones, timbre (soft ↔ bright), temperature (clear ↔ lively), and -12..+30 dB preamp.

- **Voice Cloning:** ZhanulVoice Cloner + fast clone import from WAV, MP3, OGG, FLAC & .safetensors with auto silence trim & loudness normalization.

<p align="center">
  <img src="./assets/divider.svg" alt="" width="100%" />
</p>

<p align="center">
  <img src="./assets/section-setup.svg" alt="Themes, Languages &amp; Dev" width="100%" />
</p>

<p align="center">
  <a href="./assets/screenshots/06_appearance_themes.png"><img src="./assets/screenshots/06_appearance_themes.png" alt="8 Themes, Custom Accent &amp; Frosted Wallpaper" width="820" /></a>
  <br />
  <sub><em>Cyber Violet, Neon Wave, Emerald Night, Warm Amber, Ruby Obsidian, Graphite Minimal, Studio Paper & Daylight + custom wallpaper with dim, blur & panel opacity.</em></sub>
</p>

- **8 Built-In Themes:** `Cyber Violet` · `Neon Wave` · `Emerald Night` · `Warm Amber` · `Ruby Obsidian` · `Graphite Minimal` · `Studio Paper` · `Daylight` + custom accent color, wallpaper, blur, dim & glass panels.
- **12 UI Languages:** Русский · English · 中文 · Español · Deutsch · Français · Português · 日本語 · 한국어 · العربية · Čeština · Slovenčina.
- **Hotkeys:** Customizable overlay bind (default ` / Ctrl+Shift+Space) — no-focus overlay · 1–9 — soundboard slots · 0 / Alt+0 — global panic mute.

<details>
  <summary><strong>Run or Build Installer from Source (Transparent & Verifiable)</strong></summary>
  <br />

  <p>Want to verify every binary yourself? You can run ZhanulVoice directly from Python source, build <code>ZhanulVoice-Setup.exe</code> locally in one command, or inspect/trigger a clean cloud build with cryptographic provenance &amp; SHA-256 checksum on <a href="https://github.com/azaitsevs/ZhanulVoice/actions/workflows/build-release.yml"><strong>GitHub Actions</strong></a>.</p>

```bash
# 1. Run directly from source
git clone https://github.com/azaitsevs/ZhanulVoice.git
cd ZhanulVoice
pip install -r requirements.txt
python -m app.main

# 2. Or build your own standalone ZhanulVoice-Setup.exe locally
packaging\build_release_exe.bat
```

  <p>Stack: <code>Python 3.11–3.13</code> · <code>PySide6 (Qt 6 + Inter)</code> · <code>WASAPI Process Loopback</code> · <code>PortAudio (sounddevice)</code> · <code>pycaw</code> · <code>ONNX Runtime</code> · <code>PyTorch (CPU / CUDA)</code> · <code>RUAccent</code> · <code>eSpeak-NG</code> · <code>Win32 CPU Affinity</code></p>
</details>

<p align="center">
  <img src="./assets/divider.svg" alt="" width="100%" />
</p>

<p align="center">
  <img src="./assets/section-license.svg" alt="License" width="100%" />
</p>

> **Copyright (c) 2026 azaitsevs. All Rights Reserved.**
>
> ZhanulVoice is distributed under an All Rights Reserved (Source-Available) license: source code is publicly readable for security inspection, and official releases are free for personal non-commercial use.

<table>
  <tr>
    <td width="50%" valign="top">
      <h4>✅ Permitted</h4>
      <ul>
        <li>Free personal, non-commercial use of official ZhanulVoice releases.</li>
        <li>Viewing and inspecting the source code for security verification and transparency.</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <h4>⛔ Prohibited Without Written Permission</h4>
      <ul>
        <li>Copying, redistributing, reselling, or republishing builds without written permission from the author.</li>
        <li>Creating clone forks or any commercial use without prior written permission from azaitsevs.</li>
      </ul>
    </td>
  </tr>
</table>

<details>
  <summary><strong>Third-Party Components</strong></summary>
  <br />
  <ul>
    <li>PySide6 (Qt 6) — licensed under LGPL-3.0.</li>
    <li>Inter font — licensed under SIL OFL 1.1.</li>
    <li>External AI models (xVibePocketTTS, Kokoro-RU, Piper ONNX, Qwen3-TTS) — downloaded separately under their respective authors’ licenses.</li>
    <li>VB-Audio Virtual Cable (ZhanulMicro) — third-party audio driver subject to VB-Audio terms.</li>
  </ul>
</details>

<p align="center">
  <img src="./assets/divider.svg" alt="" width="100%" />
</p>

<p align="center">
  <img src="./assets/section-faq.svg" alt="FAQ" width="100%" />
</p>

<details>
  <summary><strong>Does it work without an NVIDIA GPU?</strong></summary>
  <br />
  <p>Yes! It runs on CPU out of the box with a built-in <strong>Smart CPU</strong> scheduler that continuously monitors per-core load, automatically moves TTS synthesis onto free cores (or Intel E-cores) away from Core 0 and your game, disables ONNX busy-spin, and keeps audio output high priority. If you have an NVIDIA GPU, ZhanulVoice automatically downloads CUDA inside the app.</p>
</details>

<details>
  <summary><strong>What if network restrictions block PyTorch CUDA downloads?</strong></summary>
  <br />
  <p>The app includes a built-in Manual GPU Setup helper with direct links, VPN/proxy flags, PyPI mirrors, and offline .whl installation steps.</p>
</details>

<details>
  <summary><strong>Is it safe with game anti-cheats (CS2, Valorant, Dota 2)?</strong></summary>
  <br />
  <p>ZhanulVoice never injects into game processes or reads game memory — it uses only standard Windows audio APIs (WASAPI / virtual microphone) and a WS_EX_NOACTIVATE overlay window.</p>
</details>

<details>
  <summary><strong>What are the license terms (All Rights Reserved / Source-Available)?</strong></summary>
  <br />
  <p>Official releases are free for personal non-commercial use and source code is visible for security auditing. Copying, redistribution, resale, clone forks, and commercial use require written permission from @azaitsevs.</p>
</details>

<p align="center">
  <br />
  <a href="https://github.com/azaitsevs/ZhanulVoice">
    <img src="./assets/footer-horizon.png" alt="ZhanulVoice 3D synthwave footer" width="100%" />
  </a>
</p>

<p align="center">
  <sub>All Rights Reserved (Source-Available) · Built by <a href="https://github.com/azaitsevs">@azaitsevs</a></sub>
</p>
