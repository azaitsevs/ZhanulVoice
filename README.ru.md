<!-- Файл README.ru.md · Распакуй архив в корень репозитория azaitsevs/ZhanulVoice -->
<p align="center">
  <img src="./assets/hero-banner.png" alt="ZhanulVoice — 3D Synthwave Banner" width="100%" />
</p>

<p align="center">
  <a href="./README.md">English</a> &nbsp;·&nbsp; <strong>Русский</strong> &nbsp;·&nbsp; <a href="./README.zh-CN.md">简体中文</a>
</p>

<p align="center">
  <img src="./assets/icon.png" alt="ZhanulVoice icon" width="76" />
</p>

<h1 align="center">ZhanulVoice</h1>

<p align="center">
  <strong>Локальный ИИ-голос, клонирование, саундпад и трансляция звука окон прямо в виртуальный микрофон для игр, Steam и Discord — бесплатно для личного использования, без эха и облачных подписок.</strong>
</p>

<p align="center">
  <a href="https://github.com/azaitsevs/ZhanulVoice/releases/latest">
    <img src="https://img.shields.io/badge/%D0%A1%D0%BA%D0%B0%D1%87%D0%B0%D1%82%D1%8C-ZhanulVoice--Setup.exe-db2777?style=for-the-badge&logo=windows&logoColor=ffffff&labelColor=281748" alt="Download ZhanulVoice-Setup.exe" />
  </a>
  <img src="https://img.shields.io/badge/Windows-10%20%2F%2011%20x64-0284c7?style=for-the-badge&labelColor=281748" alt="Windows 10 / 11 x64" />
  <img src="https://img.shields.io/badge/Python-3.11%E2%80%933.13-7c3aed?style=for-the-badge&logo=python&logoColor=ffffff&labelColor=281748" alt="Python 3.11–3.13" />
  <img src="https://img.shields.io/badge/PySide6-Qt%206-9333ea?style=for-the-badge&logo=qt&logoColor=ffffff&labelColor=281748" alt="PySide6 Qt 6" />
  <a href="https://github.com/azaitsevs/ZhanulVoice/actions/workflows/build-release.yml">
    <img src="https://img.shields.io/github/actions/workflow/status/azaitsevs/ZhanulVoice/build-release.yml?branch=main&style=for-the-badge&label=CI%20Build&labelColor=281748" alt="Статус сборки GitHub Actions" />
  </a>
  <img src="https://img.shields.io/badge/License-All%20Rights%20Reserved-f59e0b?style=for-the-badge&labelColor=281748" alt="License All Rights Reserved" />
  <img src="https://img.shields.io/badge/UI-12%20Languages-10b981?style=for-the-badge&labelColor=281748" alt="UI 12 Languages" />
</p>

<p align="center">
  <img src="./assets/divider.svg" alt="" width="100%" />
</p>

<p align="center">
  <img src="./assets/ru/section-about.svg" alt="О проекте" width="100%" />
</p>

ZhanulVoice объединяет локальный синтез и клонирование голоса, 9-слотовый саундпад, фоновый бит и захват звука отдельных окон Windows в одном приложении. Всё работает локально на твоём ПК через виртуальный микрофон ZhanulMicro — без платных подписок, лимитов символов и эха собеседников.

<table>
  <tr>
    <td width="50%" valign="top">
      <h4>Для кого это приложение</h4>
      <ul>
        <li>Геймеры в Steam, CS2, Dota 2, Valorant и VRChat — озвучка текста, клонированный голос и мемы прямо поверх игры без Alt+Tab.</li>
        <li>Пользователи Discord и стримеры — трансляция YouTube, Spotify или плеера в микрофон без захвата голосов друзей и без эха.</li>
        <li>Те, кто играет без микрофона или ночью — живая русская речь с точными ударениями RUAccent и быстрыми фразами в 1 клик.</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <h4>Почему это удобнее аналогов</h4>
      <ul>
        <li>100% локально и бесплатно для личного использования (Source-Available) — без токенов и облачных API.</li>
        <li>Умный CPU-планировщик (режим «Резерв» 3T без лагов + Windows MMCSS Pro Audio + автоподбор свободных/E-ядер) + автоудержание 100% громкости микрофона от AGC и автоустановка NVIDIA CUDA.</li>
        <li>Настраиваемый оверлей (по умолчанию ` / ё или любой свой бинд) через WS_EX_NOACTIVATE + двойной перехват WH_KEYBOARD_LL / RegisterHotKey и усиленный Z-order для DX12.</li>
        <li>WASAPI Process Loopback + Auto-Ducking + установка ZhanulMicro в 1 клик с сохранением наушников по умолчанию.</li>
      </ul>
    </td>
  </tr>
</table>

<p align="center">
  <img src="./assets/divider.svg" alt="" width="100%" />
</p>

<p align="center">
  <img src="./assets/ru/section-features.svg" alt="Возможности и интерфейс" width="100%" />
</p>

### `01` &nbsp; Главное окно, быстрые фразы и перехват Steam-чата

Пиши текст и жми Enter — голос мгновенно уходит в ZhanulMicro. 4-канальный микшер сводит TTS, саундпад, фон-бит и звук окна с живым дБ-метром.

- Сетка быстрых фраз в 1 клик + история текущей сессии в RAM (двойной клик повторяет фразу)
- Перехват чата Steam: очередь с паузой 0.3с или прерывание, пропуск /команд и URL, раскрытие сленга
- 1-клик установка виртуального кабеля VB-Audio с автопереименованием в ZhanulMicro и сохранением твоих наушников

<p align="center">
  <a href="./assets/screenshots/01_main_chat.png"><img src="./assets/screenshots/01_main_chat.png" alt="Главное окно: чат, быстрые фразы и Steam" width="820" /></a>
  <br />
  <sub><em>Ввод фразы по Enter, быстрые фразы в 1 клик, автоперехват чата Steam (пауза 0.3с, без /команд и URL) и история сессии в RAM.</em></sub>
</p>

---

### `02` &nbsp; Игровой оверлей (свой бинд / ` / Ctrl+Shift+Space) без потери фокуса

Компактная полоса открывается поверх оконных и borderless DX12-игр через WS_EX_NOACTIVATE — игра не сворачивается, не теряет фокус и не ставится на паузу.

- Назначайте любую клавишу или комбинацию прямо в настройках (по умолчанию ` (ё) или Ctrl+Shift+Space) с двойным перехватом WH_KEYBOARD_LL + RegisterHotKey
- Живая неоновая аудиоволна, смена голоса, запуск трансляции активного окна и закреплённые звуки 1–9
- Ввод фразы по Enter, стоп всего звука 0 / Alt+0 и автоскрытие сразу после отправки

<p align="center">
  <a href="./assets/screenshots/07_game_overlay.png"><img src="./assets/screenshots/07_game_overlay.png" alt="Игровой оверлей на ` (ё) без потери фокуса" width="760" /></a>
  <br />
  <sub><em>Открывается поверх оконных и borderless-игр (WS_EX_NOACTIVATE): живая аудиоволна, выбор окна в микрофон, закреплённые звуки 1–9 и автоскрытие.</em></sub>
</p>

---

### `03` &nbsp; Встроенный саундпад (слоты 1–9) + экстренный стоп Alt+0

Полноценная замена отдельному саундпаду: предзагруженные MP3, WAV, OGG, FLAC и M4A с мгновенным выводом в микрофон и наушники.

- Два режима воспроизведения: наложение нескольких звуков одновременно или замена предыдущего трека
- Глобальный хоткей экстренного глушения всего сигнала (по умолчанию Alt+0) — клавиша не проваливается в игру
- Запуск как из главного окна, так и прямо из игрового оверлея клавишами 1–9

<p align="center">
  <a href="./assets/screenshots/02_soundboard.png"><img src="./assets/screenshots/02_soundboard.png" alt="Саундпад (слоты 1–9) и экстренный стоп Alt+0" width="820" /></a>
  <br />
  <sub><em>Мгновенный запуск MP3/WAV/OGG/FLAC/M4A клавишами 1–9, режим наложения звуков и глобальное глушение микрофона Alt+0 без проваливания клавиши в игру.</em></sub>
</p>

---

### `04` &nbsp; Клонирование голоса, живой DSP и маршрутизация ZhanulMicro

Загрузи 5–20 секунд голоса в ZhanulVoice Cloner и тонко настрой звучание в реальном времени — без облачных API, токенов и лимитов символов.

- Студия клонирования: импорт WAV, MP3, OGG, FLAC и .safetensors с автообрезкой тишины и нормализацией
- Живой DSP-блок: скорость 0.6x–1.6x, тон -6..+6 полутонов, тембр, температура и усиление -12..+30 дБ
- Независимые ползунки громкости микрофона и мониторинга в наушниках + кнопка «Test Voice»

<p align="center">
  <a href="./assets/screenshots/03_voice_audio.png"><img src="./assets/screenshots/03_voice_audio.png" alt="Голос, DSP в реальном времени и ZhanulMicro" width="820" /></a>
  <br />
  <sub><em>Ползунки скорости (0.6x–1.6x), тона (-6..+6 ст), тембра, температуры и усиления (-12..+30 дБ), студия клонирования и мониторинг в наушники.</em></sub>
</p>

---

### `05` &nbsp; Фоновый бит и трансляция звука любого окна без эха (WASAPI)

WASAPI Process Loopback захватывает звук только одного выбранного окна (YouTube, Spotify, плеер) и отправляет его в микрофон без голосов Discord.

- Auto-Ducking: когда ты говоришь через TTS, музыка из окна мягко притихает и плавно возвращается обратно
- Режим фонового бита (Loop) + кнопка «С битом» для автоматического сопровождения следующей фразы
- Кнопка «Слушать микро» позволяет сразу услышать точный микс, который получают тиммейты

<p align="center">
  <a href="./assets/screenshots/05_beat_window.png"><img src="./assets/screenshots/05_beat_window.png" alt="Фоновый бит и трансляция любого окна без эха" width="820" /></a>
  <br />
  <sub><em>WASAPI Process Loopback отправляет звук только выбранного окна (YouTube/Spotify) в микрофон без голосов Discord, с Auto-Ducking и дБ-метром.</em></sub>
</p>

<p align="center">
  <img src="./assets/divider.svg" alt="" width="100%" />
</p>

<p align="center">
  <img src="./assets/ru/section-quickstart.svg" alt="Быстрый старт" width="100%" />
</p>

<table>
  <tr>
    <td width="33%" valign="top">
      <h4><code>01</code> &nbsp; Установи приложение</h4>
      <p>Скачай ZhanulVoice-Setup.exe (~318 МБ) из GitHub Releases и запусти установщик. Приложение открывается сразу на CPU без лишних зависимостей.</p>
    </td>
    <td width="33%" valign="top">
      <h4><code>02</code> &nbsp; Автозагрузка модели и GPU</h4>
      <p>Встроенный загрузчик сам скачает выбранную нейросеть с HuggingFace в VoiceModels/, а при наличии NVIDIA — ускорение CUDA (при блокировках есть ручная инструкция).</p>
    </td>
    <td width="33%" valign="top">
      <h4><code>03</code> &nbsp; Включи ZhanulMicro</h4>
      <p>Нажми «Установить ZhanulMicro» (VB-Audio Virtual Cable ставится, переименовывается сам и сохраняет твои наушники по умолчанию) и выбери ZhanulMicro в Steam или Discord.</p>
    </td>
  </tr>
</table>

<p align="center">
  <img src="./assets/divider.svg" alt="" width="100%" />
</p>

<p align="center">
  <img src="./assets/ru/section-models.svg" alt="5 локальных нейросетей" width="100%" />
</p>

<p align="center">
  <a href="./assets/screenshots/04_models_selector.png"><img src="./assets/screenshots/04_models_selector.png" alt="5 локальных нейросетей (CPU и GPU CUDA)" width="820" /></a>
  <br />
  <sub><em>Переключение между xVibePocketTTS (RECOMMENDED), Kokoro-RU 82M, Piper ONNX и Qwen3-TTS 0.6B / 1.7B прямо в одном списке с загрузкой в 1 клик.</em></sub>
</p>

| Модель | Скорость | Железо | Размер | Особенности | Источник |
| :--- | :---: | :---: | :---: | :--- | :--- |
| **xVibePocketTTS** ⭐ *(RECOMMENDED)* | Fast | `CPU / GPU` | ~480 МБ | Живой русский голос + CUDA Graph (~20 мс старт) + 2-Core Split для игр + клонирование по 5–20 с речи | `genvoice/xVibePocketTTS` |
| **Kokoro-RU 82M** | Fast | `CPU / GPU` | ~650 МБ | Быстрый синтез речи (Дима, Света, Маша + микс 50/50) + точные ударения RUAccent | `zaakirio/kokoro-ru` |
| **Piper ONNX** | Fast | `CPU` | ~130 МБ | Сверхлёгкий мгновенный синтез на любом слабом CPU (Irina / Dmitri + любые .onnx) | `rhasspy/piper-voices` |
| **Qwen3-TTS 0.6B** | Medium | `CPU / GPU` | ~1.8 ГБ | Компактная нейросеть клонирования голоса нового поколения | `Qwen/Qwen3-TTS-12Hz-0.6B-Base` |
| **Qwen3-TTS 1.7B** | Slow | `CPU / GPU` | ~4.3 ГБ | Максимальное студийное качество клонирования голоса (включая ICL с расшифровкой) | `Qwen/Qwen3-TTS-12Hz-1.7B-Base` |

- **DSP в реальном времени:** скорость 0.6x–1.6x, высота тона -6..+6 полутонов, тембр (мягче ↔ ярче), температура (чётче ↔ живее), предусиление -12..+30 дБ.

- **Клонирование голоса:** ZhanulVoice Cloner + быстрое добавление клона из WAV, MP3, OGG, FLAC и .safetensors с автообрезкой тишины и нормализацией громкости.

<p align="center">
  <img src="./assets/divider.svg" alt="" width="100%" />
</p>

<p align="center">
  <img src="./assets/ru/section-setup.svg" alt="Темы, языки и сборка" width="100%" />
</p>

<p align="center">
  <a href="./assets/screenshots/06_appearance_themes.png"><img src="./assets/screenshots/06_appearance_themes.png" alt="8 тем оформления, свой цвет и обои со стеклом" width="820" /></a>
  <br />
  <sub><em>Cyber Violet, Neon Wave, Emerald Night, Warm Amber, Ruby Obsidian, Graphite Minimal, Studio Paper и Daylight + свои обои с настройкой dim, blur и прозрачности.</em></sub>
</p>

- **8 тем оформления:** `Cyber Violet` · `Neon Wave` · `Emerald Night` · `Warm Amber` · `Ruby Obsidian` · `Graphite Minimal` · `Studio Paper` · `Daylight` + свой акцент, обои, blur, dim и glass-панели.
- **12 языков интерфейса:** Русский · English · 中文 · Español · Deutsch · Français · Português · 日本語 · 한국어 · العربية · Čeština · Slovenčina.
- **Горячие клавиши:** Настраиваемая клавиша оверлея (по умолчанию ` / ё или Ctrl+Shift+Space) · 1–9 — слоты саундпада · 0 / Alt+0 — экстренный стоп всего звука.

<details>
  <summary><strong>Запуск и сборка установщика из исходников (прозрачность и проверка)</strong></summary>
  <br />

  <p>Хотите убедиться в чистоте сборки сами? Можно запустить ZhanulVoice напрямую из исходников Python, собрать собственный <code>ZhanulVoice-Setup.exe</code> локально одной командой или проверить/запустить чистую облачную сборку с криптографической аттестацией (Build Provenance) и <code>SHA256SUMS.txt</code> в <a href="https://github.com/azaitsevs/ZhanulVoice/actions/workflows/build-release.yml"><strong>GitHub Actions</strong></a>.</p>

```bash
# 1. Запуск напрямую из исходников
git clone https://github.com/azaitsevs/ZhanulVoice.git
cd ZhanulVoice
pip install -r requirements.txt
python -m app.main

# 2. Или самостоятельная сборка ZhanulVoice-Setup.exe локально
packaging\build_release_exe.bat
```

  <p>Стек: <code>Python 3.11–3.13</code> · <code>PySide6 (Qt 6 + Inter)</code> · <code>WASAPI Process Loopback</code> · <code>PortAudio (sounddevice)</code> · <code>pycaw</code> · <code>ONNX Runtime</code> · <code>PyTorch (CPU / CUDA)</code> · <code>RUAccent</code> · <code>eSpeak-NG</code> · <code>Win32 CPU Affinity</code></p>
</details>

<p align="center">
  <img src="./assets/divider.svg" alt="" width="100%" />
</p>

<p align="center">
  <img src="./assets/ru/section-license.svg" alt="Лицензия" width="100%" />
</p>

> **Copyright (c) 2026 azaitsevs. All Rights Reserved.**
>
> ZhanulVoice распространяется по лицензии All Rights Reserved (Source-Available): исходный код открыт для просмотра и проверки безопасности, а официальные релизы бесплатны для личного некоммерческого использования.

<table>
  <tr>
    <td width="50%" valign="top">
      <h4>✅ Разрешено</h4>
      <ul>
        <li>Бесплатное личное некоммерческое использование официальных релизов ZhanulVoice.</li>
        <li>Просмотр исходного кода репозитория для проверки безопасности и локального аудита.</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <h4>⛔ Запрещено без письменного разрешения</h4>
      <ul>
        <li>Копирование, распространение, перепродажа и публикация сборок от своего имени без письменного разрешения автора.</li>
        <li>Создание форков-клонов и любое коммерческое использование без письменного разрешения azaitsevs.</li>
      </ul>
    </td>
  </tr>
</table>

<details>
  <summary><strong>Сторонние компоненты и лицензии</strong></summary>
  <br />
  <ul>
    <li>PySide6 (Qt 6) — лицензия LGPL-3.0.</li>
    <li>Шрифт Inter — лицензия SIL OFL 1.1.</li>
    <li>Внешние ИИ-модели (xVibePocketTTS, Kokoro-RU, Piper ONNX, Qwen3-TTS) — загружаются отдельно по лицензиям их авторов.</li>
    <li>VB-Audio Virtual Cable (ZhanulMicro) — сторонний аудиодрайвер (распространяется по условиям VB-Audio).</li>
  </ul>
</details>

<p align="center">
  <img src="./assets/divider.svg" alt="" width="100%" />
</p>

<p align="center">
  <img src="./assets/ru/section-faq.svg" alt="FAQ" width="100%" />
</p>

<details>
  <summary><strong>Работает ли без видеокарты NVIDIA?</strong></summary>
  <br />
  <p>Да! Приложение работает на CPU из коробки со встроенным планировщиком <strong>Умный CPU</strong>: он в реальном времени следит за загрузкой ядер, автоматически переносит синтез речи на свободные ядра (или E-ядра Intel) в обход Ядра 0 и игры, отключает холостой spin-wait ONNX и сохраняет высокий приоритет звука. Если в ПК есть NVIDIA, ZhanulVoice сама предложит докачать CUDA прямо внутри окна.</p>
</details>

<details>
  <summary><strong>Что делать при сетевых/региональных блокировках при установке GPU?</strong></summary>
  <br />
  <p>Внутри приложения есть встроенное окно «Ручная установка GPU» с прямыми ссылками, флагами для VPN/прокси, зеркалами PyPI и офлайн-инструкцией для .whl файлов.</p>
</details>

<details>
  <summary><strong>Безопасно ли для античитов (CS2, Valorant, Dota 2)?</strong></summary>
  <br />
  <p>ZhanulVoice не инжектится в процессы игр и не читает память игры — используется только стандартный вывод звука Windows (WASAPI / виртуальный микрофон) и окно оверлея WS_EX_NOACTIVATE.</p>
</details>

<details>
  <summary><strong>Какие условия лицензии (All Rights Reserved / Source-Available)?</strong></summary>
  <br />
  <p>Официальные релизы бесплатны для личного некоммерческого использования, а исходный код открыт для проверки безопасности. Копирование, распространение, перепродажа, форки-клоны и коммерческое использование без письменного разрешения @azaitsevs запрещены.</p>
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
