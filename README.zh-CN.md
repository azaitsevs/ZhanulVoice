<!-- 文件 README.zh-CN.md · 将压缩包解压到仓库根目录 azaitsevs/ZhanulVoice -->
<p align="center">
  <img src="./assets/hero-banner.png" alt="ZhanulVoice — 3D Synthwave Banner" width="100%" />
</p>

<p align="center">
  <a href="./README.md">English</a> &nbsp;·&nbsp; <a href="./README.ru.md">Русский</a> &nbsp;·&nbsp; <strong>简体中文</strong>
</p>

<p align="center">
  <img src="./assets/icon.png" alt="ZhanulVoice icon" width="76" />
</p>

<h1 align="center">ZhanulVoice</h1>

<p align="center">
  <strong>专为游戏、Steam 与 Discord 打造的本地 AI 语音合成、声音克隆、9 槽位音效板与无回声单窗口音频路由工具 — 个人免费使用，无需云端订阅。</strong>
</p>

<p align="center">
  <a href="https://github.com/azaitsevs/ZhanulVoice/releases/latest">
    <img src="https://img.shields.io/badge/%E4%B8%8B%E8%BD%BD-ZhanulVoice--Setup.exe-db2777?style=for-the-badge&logo=windows&logoColor=ffffff&labelColor=281748" alt="Download ZhanulVoice-Setup.exe" />
  </a>
  <img src="https://img.shields.io/badge/Windows-10%20%2F%2011%20x64-0284c7?style=for-the-badge&labelColor=281748" alt="Windows 10 / 11 x64" />
  <img src="https://img.shields.io/badge/Python-3.11%E2%80%933.13-7c3aed?style=for-the-badge&logo=python&logoColor=ffffff&labelColor=281748" alt="Python 3.11–3.13" />
  <img src="https://img.shields.io/badge/PySide6-Qt%206-9333ea?style=for-the-badge&logo=qt&logoColor=ffffff&labelColor=281748" alt="PySide6 Qt 6" />
  <a href="https://github.com/azaitsevs/ZhanulVoice/actions/workflows/build-release.yml">
    <img src="https://img.shields.io/github/actions/workflow/status/azaitsevs/ZhanulVoice/build-release.yml?branch=main&style=for-the-badge&label=CI%20Build&labelColor=281748" alt="GitHub Actions 构建状态" />
  </a>
  <img src="https://img.shields.io/badge/License-All%20Rights%20Reserved-f59e0b?style=for-the-badge&labelColor=281748" alt="License All Rights Reserved" />
  <img src="https://img.shields.io/badge/UI-12%20Languages-10b981?style=for-the-badge&labelColor=281748" alt="UI 12 Languages" />
</p>

<p align="center">
  <img src="./assets/divider.svg" alt="" width="100%" />
</p>

<p align="center">
  <img src="./assets/zh/section-about.svg" alt="项目简介" width="100%" />
</p>

ZhanulVoice 将本地 AI 语音合成、声音克隆、9 槽位音效板、循环背景节拍以及 Windows 单窗口音频捕获整合在一个桌面应用中。所有音频均在你的电脑本地处理并通过 ZhanulMicro 虚拟麦克风输出，告别云端订阅、字数限制与队友回声。

<table>
  <tr>
    <td width="50%" valign="top">
      <h4>适用人群</h4>
      <ul>
        <li>Steam、CS2、Dota 2、Valorant 与 VRChat 玩家 — 无需切屏 Alt+Tab，即可在游戏中用 AI 语音、克隆音色和快捷键音效交流。</li>
        <li>Discord 用户与主播 — 将 YouTube、Spotify 或音乐播放器声音推流到麦克风，同时彻底隔离队友语音与回声。</li>
        <li>无麦玩家或深夜开黑用户 — 通过自然 AI 语音与一键快捷短语畅快沟通。</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <h4>核心优势</h4>
      <ul>
        <li>100% 本地运行且个人免费使用（源码可见），无需云端 API 或订阅费用。</li>
        <li>智能游戏感知 CPU 调度（预留零卡顿 3 线程核心池 + Windows MMCSS Pro Audio + 自动识别空闲核心 / Intel E 核）+ 自动锁定 100% 虚拟麦克风音量防 AGC 压低及内置 NVIDIA CUDA 安装向导。</li>
        <li>基于 WS_EX_NOACTIVATE 的自定义快捷键浮层（默认 <code>`</code>）+ WH_KEYBOARD_LL / RegisterHotKey 双重捕获与 DX12 置顶强化，游戏不最小化、不暂停。</li>
        <li>WASAPI 进程回环 + 自动闪避 Auto-Ducking + 一键安装 ZhanulMicro 且保留原默认耳机。</li>
      </ul>
    </td>
  </tr>
</table>

<p align="center">
  <img src="./assets/divider.svg" alt="" width="100%" />
</p>

<p align="center">
  <img src="./assets/zh/section-features.svg" alt="核心功能与界面" width="100%" />
</p>

### `01` &nbsp; 主界面、一键快捷短语与 Steam 聊天自动朗读

输入文本按 Enter 即可直接通过 ZhanulMicro 虚拟麦克风发声。内置 4 通道混音器可同时混合 AI 语音、音效板、背景节拍与窗口音频。

- 一键快捷短语网格 + 仅存于内存的会话历史（双击即可重播）
- Steam 聊天捕获：支持 0.3 秒队列或打断模式，自动过滤 /命令与网址
- 一键安装 VB-Audio 虚拟声卡并自动重命名为 ZhanulMicro，保持原默认耳机不变

<p align="center">
  <a href="./assets/screenshots/01_main_chat.png"><img src="./assets/screenshots/01_main_chat.png" alt="主窗口：快捷短语、Steam 聊天与会话历史" width="820" /></a>
  <br />
  <sub><em>按 Enter 即时朗读，一键触发常用短语，自动捕获 Steam 聊天（0.3 秒队列、跳过 /命令与链接），并在内存中保存本次会话记录。</em></sub>
</p>

---

### `02` &nbsp; 无焦点游戏内浮层（自定义快捷键 / ` / Ctrl+Shift+Space）

基于 Windows WS_EX_NOACTIVATE 打造的紧凑悬浮条，可在窗口化与无边框 DX12 游戏上方直接呼出，游戏不最小化、不暂停、不丢焦点。

- 可在设置内绑定任意按键或组合键（默认 ` 或 Ctrl+Shift+Space），采用 WH_KEYBOARD_LL + RegisterHotKey 双重捕获
- 集成实时霓虹声波、音色切换、单窗口音频推流开关与置顶 1–9 音效按钮
- 按 Enter 发声、按 0 / Alt+0 立即静音，发送后支持自动隐藏

<p align="center">
  <a href="./assets/screenshots/07_game_overlay.png"><img src="./assets/screenshots/07_game_overlay.png" alt="无焦点游戏内浮层（` 键呼出）" width="760" /></a>
  <br />
  <sub><em>基于 WS_EX_NOACTIVATE 悬浮在窗口/无边框游戏上方不抢焦点：实时霓虹声波、窗口音频推流、1–9 快捷音效与自动隐藏。</em></sub>
</p>

---

### `03` &nbsp; 内置 9 槽位音效板（1–9）+ Alt+0 一键紧急静音

无需再额外安装 Soundpad：预加载 MP3、WAV、OGG、FLAC 与 M4A 音频，一键同步输出到虚拟麦克风与耳机监听。

- 支持两种播放模式：多音效叠加播放或切换打断上一条音效
- 全局紧急静音热键（默认 Alt+0）在系统层拦截，绝不透传到游戏里
- 支持在主窗口或游戏浮层中直接按 1–9 触发

<p align="center">
  <a href="./assets/screenshots/02_soundboard.png"><img src="./assets/screenshots/02_soundboard.png" alt="9 槽位音效板（1–9）与 Alt+0 紧急静音" width="820" /></a>
  <br />
  <sub><em>预加载 MP3/WAV/OGG/FLAC/M4A 音频并用数字键 1–9 即时触发，支持音效叠加与全局 Alt+0 一键静音且不会误触游戏按键。</em></sub>
</p>

---

### `04` &nbsp; 声音克隆工作室、实时 DSP 与 ZhanulMicro 音频路由

只需 5–20 秒音频样本即可在本地完成声音克隆，并实时微调语音质感 — 完全离线，零 API 费用与字数限制。

- 克隆工作室：支持 WAV、MP3、OGG、FLAC 与 .safetensors，自动裁剪静音并归一化音量
- 实时 DSP 参数：0.6x–1.6x 语速、-6..+6 半语音高、音色明暗、温度与 -12..+30 dB 增益
- 独立的虚拟麦克风与耳机监听音量滑块，一键试听效果

<p align="center">
  <a href="./assets/screenshots/03_voice_audio.png"><img src="./assets/screenshots/03_voice_audio.png" alt="声音克隆、实时 DSP 调节与 ZhanulMicro 虚拟麦" width="820" /></a>
  <br />
  <sub><em>实时调节语速（0.6x–1.6x）、音高（-6..+6 半音）、音色、温度与增益（-12..+30 dB），内置声音克隆工作室与耳机监听。</em></sub>
</p>

---

### `05` &nbsp; 背景节拍与单窗口音频无回声推流（WASAPI）

利用 Windows WASAPI 进程回环技术，仅抓取指定窗口（YouTube、Spotify 或播放器）的声音送入麦克风，绝不串入 Discord 队友语音。

- Auto-Ducking 自动闪避：AI 语音播报时自动压低背景音乐音量，说完后平滑恢复
- 循环背景节拍播放器 + “伴随节拍”模式，下一句语音自动叠加节拍
- 一键监听麦克风输出，实时确认队友在 Discord 或游戏中听到的真实效果

<p align="center">
  <a href="./assets/screenshots/05_beat_window.png"><img src="./assets/screenshots/05_beat_window.png" alt="背景节拍与单窗口音频抓取（WASAPI 无回声）" width="820" /></a>
  <br />
  <sub><em>通过 WASAPI 进程回环仅抓取指定窗口（YouTube/Spotify）声音推流到麦克风，完全隔离 Discord 队友语音并支持自动闪避（Auto-Ducking）。</em></sub>
</p>

<p align="center">
  <img src="./assets/divider.svg" alt="" width="100%" />
</p>

<p align="center">
  <img src="./assets/zh/section-quickstart.svg" alt="快速开始" width="100%" />
</p>

<table>
  <tr>
    <td width="33%" valign="top">
      <h4><code>01</code> &nbsp; 安装应用</h4>
      <p>从 GitHub Releases 下载 ZhanulVoice-Setup.exe（约 318 MB）并运行安装程序，无需额外环境即可直接以 CPU 模式启动。</p>
    </td>
    <td width="33%" valign="top">
      <h4><code>02</code> &nbsp; 一键下载模型与 CUDA</h4>
      <p>内置下载器会自动从 HuggingFace 将所选模型下载到 VoiceModels/，检测到 NVIDIA 显卡时自动配置 CUDA 加速（支持代理与镜像手动方案）。</p>
    </td>
    <td width="33%" valign="top">
      <h4><code>03</code> &nbsp; 启用 ZhanulMicro 虚拟麦</h4>
      <p>点击「安装 ZhanulMicro」（自动安装并重命名 VB-Audio 虚拟声卡且不改动默认耳机），随后在 Steam 或 Discord 中将麦克风选为 ZhanulMicro。</p>
    </td>
  </tr>
</table>

<p align="center">
  <img src="./assets/divider.svg" alt="" width="100%" />
</p>

<p align="center">
  <img src="./assets/zh/section-models.svg" alt="5 款本地 AI 语音模型" width="100%" />
</p>

<p align="center">
  <a href="./assets/screenshots/04_models_selector.png"><img src="./assets/screenshots/04_models_selector.png" alt="5 款本地 AI 语音引擎（支持 CPU 与 NVIDIA CUDA）" width="820" /></a>
  <br />
  <sub><em>在一个下拉列表中无缝切换 xVibePocketTTS（推荐）、Kokoro-RU 82M、Piper ONNX 与 Qwen3-TTS 0.6B / 1.7B，一键下载到本地。</em></sub>
</p>

| 模型 | 速度 | 硬件 | 体积 | 特点 | 来源 |
| :--- | :---: | :---: | :---: | :--- | :--- |
| **xVibePocketTTS** ⭐ *(RECOMMENDED)* | Fast | `CPU / GPU` | ~480 MB | 自然人声 + CUDA Graph（~20 ms 首音）+ 游戏双核隔离模式 + 5–20 秒快速声音克隆 | `genvoice/xVibePocketTTS` |
| **Kokoro-RU 82M** | Fast | `CPU / GPU` | ~650 MB | 高速俄语语音合成（内置多音色及 50/50 混合）+ RUAccent 精准重音 | `zaakirio/kokoro-ru` |
| **Piper ONNX** | Fast | `CPU` | ~130 MB | 超轻量级极速合成，任意低配 CPU 流畅运行（支持自定义 .onnx 模型） | `rhasspy/piper-voices` |
| **Qwen3-TTS 0.6B** | Medium | `CPU / GPU` | ~1.8 GB | 新一代轻量级多语言声音克隆大模型 | `Qwen/Qwen3-TTS-12Hz-0.6B-Base` |
| **Qwen3-TTS 1.7B** | Slow | `CPU / GPU` | ~4.3 GB | 最高工作室级声音克隆质量（支持带参考文本的 ICL 上下文克隆） | `Qwen/Qwen3-TTS-12Hz-1.7B-Base` |

- **实时 DSP 调节：** 语速 0.6x–1.6x、音高 -6..+6 半音、音色（柔和 ↔ 明亮）、温度（清晰 ↔ 生动）以及 -12..+30 dB 前置增益。

- **声音克隆：** ZhanulVoice Cloner 支持从 WAV、MP3、OGG、FLAC 与 .safetensors 快速导入声音样本，自动裁剪静音并归一化响度。

<p align="center">
  <img src="./assets/divider.svg" alt="" width="100%" />
</p>

<p align="center">
  <img src="./assets/zh/section-setup.svg" alt="主题、语言与源码运行" width="100%" />
</p>

<p align="center">
  <a href="./assets/screenshots/06_appearance_themes.png"><img src="./assets/screenshots/06_appearance_themes.png" alt="8 套主题、自定义强调色与毛玻璃壁纸" width="820" /></a>
  <br />
  <sub><em>内置 Cyber Violet、Neon Wave、Emerald Night、Studio Paper 等 8 套主题，支持自定义强调色、壁纸背景以及暗化、模糊和毛玻璃透明度调节。</em></sub>
</p>

- **8 套内置主题：** `Cyber Violet` · `Neon Wave` · `Emerald Night` · `Warm Amber` · `Ruby Obsidian` · `Graphite Minimal` · `Studio Paper` · `Daylight` + 支持自定义强调色、壁纸背景、模糊、暗化与毛玻璃面板。
- **12 种界面语言：** Русский · English · 中文 · Español · Deutsch · Français · Português · 日本語 · 한국어 · العربية · Čeština · Slovenčina.
- **快捷键：** 自定义游戏浮层按键（默认 ` / Ctrl+Shift+Space）· 1–9 — 音效板槽位 · 0 / Alt+0 — 全局紧急静音。

<details>
  <summary><strong>从源码运行与自主构建安装程序（公开可验证）</strong></summary>
  <br />

  <p>想亲自验证安装包安全性？你可以直接从 Python 源码运行、在本地一键构建 <code>ZhanulVoice-Setup.exe</code>，或在 <a href="https://github.com/azaitsevs/ZhanulVoice/actions/workflows/build-release.yml"><strong>GitHub Actions</strong></a> 中查看并手动触发云端干净构建（附带 Build Provenance 证明与 <code>SHA256SUMS.txt</code> 校验文件）。</p>

```bash
# 1. 直接从源码运行
git clone https://github.com/azaitsevs/ZhanulVoice.git
cd ZhanulVoice
pip install -r requirements.txt
python -m app.main

# 2. 或在本地自主构建 ZhanulVoice-Setup.exe
packaging\build_release_exe.bat
```

  <p>技术栈： <code>Python 3.11–3.13</code> · <code>PySide6 (Qt 6 + Inter)</code> · <code>WASAPI Process Loopback</code> · <code>PortAudio (sounddevice)</code> · <code>pycaw</code> · <code>ONNX Runtime</code> · <code>PyTorch (CPU / CUDA)</code> · <code>RUAccent</code> · <code>eSpeak-NG</code> · <code>Win32 CPU Affinity</code></p>
</details>

<p align="center">
  <img src="./assets/divider.svg" alt="" width="100%" />
</p>

<p align="center">
  <img src="./assets/zh/section-license.svg" alt="许可协议" width="100%" />
</p>

> **Copyright (c) 2026 azaitsevs. All Rights Reserved.**
>
> ZhanulVoice 采用 All Rights Reserved（源码可见 / Source-Available）许可协议：源代码公开可供安全审查，官方发行版可供个人免费非商业使用。

<table>
  <tr>
    <td width="50%" valign="top">
      <h4>✅ 允许</h4>
      <ul>
        <li>个人可免费、非商业性地使用 ZhanulVoice 官方发行版。</li>
        <li>可查看并审查仓库源代码以验证安全性与透明度。</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <h4>⛔ 未经书面许可禁止</h4>
      <ul>
        <li>未经作者书面许可，禁止复制、再分发、转售或重新发布构建版本。</li>
        <li>未经 azaitsevs 书面许可，禁止创建克隆分支（clone forks）或用于任何商业用途。</li>
      </ul>
    </td>
  </tr>
</table>

<details>
  <summary><strong>第三方组件与许可声明</strong></summary>
  <br />
  <ul>
    <li>PySide6 (Qt 6) — 采用 LGPL-3.0 协议。</li>
    <li>Inter 字体 — 采用 SIL OFL 1.1 协议。</li>
    <li>外部 AI 模型（xVibePocketTTS、Kokoro-RU、Piper ONNX、Qwen3-TTS）— 单独下载并遵循各自原作者的许可协议。</li>
    <li>VB-Audio Virtual Cable (ZhanulMicro) — 第三方虚拟声卡驱动，遵循 VB-Audio 条款。</li>
  </ul>
</details>

<p align="center">
  <img src="./assets/divider.svg" alt="" width="100%" />
</p>

<p align="center">
  <img src="./assets/zh/section-faq.svg" alt="常见问题 (FAQ)" width="100%" />
</p>

<details>
  <summary><strong>没有 NVIDIA 显卡也能运行吗？</strong></summary>
  <br />
  <p>可以！程序开箱即支持纯 CPU 运行，并内置<strong>智能 CPU 调度器</strong>：实时监控各核心负载，自动将语音合成迁移至空闲核心（或 Intel 混合架构 E 核），避开核心 0 和游戏线程，同时保持音频输出高优先级。如果电脑装有 NVIDIA 显卡，ZhanulVoice 会直接在窗口内提示自动安装 CUDA 加速。</p>
</details>

<details>
  <summary><strong>如果网络限制导致 PyTorch CUDA 无法自动下载怎么办？</strong></summary>
  <br />
  <p>程序内置「手动安装 GPU」向导，提供直链、VPN/代理参数、PyPI 镜像源以及离线 .whl 包安装说明。</p>
</details>

<details>
  <summary><strong>对游戏反作弊系统（CS2、Valorant、Dota 2）安全吗？</strong></summary>
  <br />
  <p>ZhanulVoice 绝不注入游戏进程，也不读取游戏内存 — 仅使用 Windows 标准音频接口（WASAPI / 虚拟麦克风）与常规 WS_EX_NOACTIVATE 悬浮窗。</p>
</details>

<details>
  <summary><strong>许可协议（All Rights Reserved / 源码可见）有哪些规定？</strong></summary>
  <br />
  <p>官方发行版可供个人免费非商业使用，源码公开便于安全审查；未经 @azaitsevs 书面许可，禁止复制、再分发、转售、创建克隆分支或用于商业用途。</p>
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
