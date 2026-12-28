from __future__ import annotations

import builtins
import ctypes
import os
import queue
import subprocess
import sys
import threading
import time
from collections import OrderedDict
from datetime import datetime
from pathlib import Path
from typing import Optional, Tuple

# Set polite non-spinning OpenMP & beartype-free PocketTTS BEFORE torch/onnxruntime load.
# Prevents 200ms Intel OpenMP busy-spin stalls when gaming alongside CPU TTS.
os.environ.setdefault("OMP_WAIT_POLICY", "PASSIVE")
os.environ.setdefault("KMP_BLOCKTIME", "0")
os.environ.setdefault("GOMP_SPINCOUNT", "0")
os.environ.setdefault("POCKET_TTS_NO_BEARTYPE", "1")

_ORIG_IMPORT = builtins.__import__

import numpy as np
from PySide6.QtCore import QEvent, QObject, QRectF, QSize, Qt, QTimer, Signal, Slot
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QFontMetrics,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QStackedWidget,
    QSystemTrayIcon,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

# Bypass PySide6's slow shibokensupport.__feature_import__ hook (which runs inspect.getsource()
# on every module imported by torch/onnxruntime/ruaccent and freezes the Qt GUI thread!)
builtins.__import__ = _ORIG_IMPORT

from app.app_loopback import get_root_pid_for_hwnd, list_capturable_windows
from app.audio_router import (
    AudioRouter,
    detect_virtual_mic_status,
    ensure_virtual_mic_default_capture,
    get_windows_default_capture_names,
    list_output_devices,
)
from app.config import APP_DIR, APP_NAME, BASE_DIR, VOICE_MODELS_ROOT, AppConfig
from app.cpu_scheduler import get_cpu_scheduler
from app.i18n import (
    get_default_phrases,
    get_language,
    is_default_phrases_list,
    set_language,
    tr,
)
from app.icons import (
    ICON_PATH,
    ensure_combo_arrow_png,
    make_qicon,
    make_ui_icon,
    make_wave_logo_icon,
    save_windows_ico,
)
from app.model_downloader import (
    MODEL_BY_ID,
    MODEL_CATALOG,
    download_official_model,
    format_model_label,
    is_model_installed,
)
from app.piper_engine import PIPER_MODELS_DIR, PiperOnnxEngine
from app.pocket_engine import POCKET_CLONED_DIR, PocketRuEngine
from app.qwen_engine import QWEN_06B_MODELS_DIR, Qwen3TtsEngine
from app.runtime_setup import (
    CUDA_RUNTIME_DIR,
    detect_nvidia_gpu,
    inspect_cuda_status,
    install_cuda_runtime,
    register_external_cuda_runtime,
)
from app.steam_watcher import (
    SteamChatWatcher,
    VK_OEM_3,
    force_foreground_window,
    format_hotkey_label,
    raise_overlay_topmost,
    show_overlay_no_activate,
)
from app.theme import (
    THEME_PRESETS,
    TOKENS,
    ThemeTokens,
    build_main_stylesheet,
    build_overlay_stylesheet,
    get_active_tokens,
    resolve_theme_tokens,
    set_active_tokens,
    status_dot_style,
    status_text_style,
)
from app.tts_engine import KokoroRuEngine
from app.ui_widgets import (
    FramelessResizeFilter,
    LiveAudioWaveWidget,
    ModelSelectorComboBox,
    ModernTitleBar,
    SmoothPillButton,
    apply_smooth_app_font,
    apply_win11_window_chrome,
    enable_crisp_windows_fontengine,
    install_scroll_wheel_guard,
    style_dialog_chrome,
)
from app.voice_fx import StreamingVoiceFx, apply_voice_fx
from app.wallpaper import WallpaperWidget, render_wallpaper_pixmap

SINGLE_INSTANCE_KEY = "ZhanulVoice_SingleInstance_v1"
SINGLE_INSTANCE_MUTEX_NAME = "Local\\ZhanulVoice_SingleInstance_Mutex_v1"
_SINGLE_INSTANCE_MUTEX_HANDLE = None


class ElidedButton(QPushButton):
    """QPushButton that gracefully elides long Russian labels on resize/DPI changes."""

    def __init__(self, full_text: str, parent: Optional[QWidget] = None):
        super().__init__(full_text, parent)
        self._full_text = full_text

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply_elide()

    def _apply_elide(self) -> None:
        avail = max(24, self.width() - 18)
        fm = QFontMetrics(self.font())
        elided = fm.elidedText(self._full_text, Qt.TextElideMode.ElideRight, avail)
        if elided != self.text():
            super().setText(elided)


class MicEqualizerWidget(QWidget):
    """Real-time multi-band FFT spectrum visualizer for KokoroMicro output."""

    def __init__(
        self,
        num_bars: int = 20,
        compact: bool = False,
        compact_width: int = 58,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._num_bars = max(4, int(num_bars))
        self._compact = bool(compact)
        self._levels: list[float] = [0.0] * self._num_bars
        self._peaks: list[float] = [] if self._compact else [0.0] * self._num_bars
        self._peak_db: float = -60.0
        self._active: bool = False
        self._dirty: bool = True

        if self._compact:
            self.setFixedSize(int(compact_width), 18)
            self.setToolTip("Уровень сигнала в ZhanulMicro")
        else:
            self.setMinimumHeight(36)
            self.setMinimumWidth(180)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            self.setToolTip("Спектр и уровень сигнала, который прямо сейчас уходит в ZhanulMicro")

    def update_spectrum(self, bands: tuple[float, ...], peak_db: float, active: bool) -> None:
        if not bands:
            target = [0.0] * self._num_bars
        elif len(bands) == self._num_bars:
            target = list(bands)
        else:
            # Take band peak when downsampling into compact 6/10-bar meters so signal stays lively
            target = []
            ratio = len(bands) / float(self._num_bars)
            for i in range(self._num_bars):
                a = int(i * ratio)
                b = max(a + 1, int((i + 1) * ratio))
                chunk = bands[a:b]
                target.append(max(chunk) if chunk else 0.0)

        changed = active != self._active or abs(peak_db - self._peak_db) > 0.4
        self._active = active
        self._peak_db = peak_db if active else -60.0

        for i in range(self._num_bars):
            tv = target[i]
            cur = self._levels[i]
            if tv >= cur:
                nv = cur + (tv - cur) * 0.65
            else:
                nv = cur * 0.78
            if nv < 0.005:
                nv = 0.0
            if abs(nv - cur) > 0.003:
                changed = True
            self._levels[i] = nv

            if not self._compact:
                pk = self._peaks[i]
                if nv >= pk:
                    npk = nv
                else:
                    npk = max(0.0, pk - 0.028)
                if abs(npk - pk) > 0.003:
                    changed = True
                self._peaks[i] = npk

        if changed or self._dirty:
            self._dirty = False
            self.update()

    def paintEvent(self, event) -> None:
        if not self.isVisible():
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())

        t = get_active_tokens()
        if self._compact:
            pad_x, pad_y = 2.0, 2.0
            db_reserve = 0.0
        else:
            # Inset pill background matching active theme input surface
            bg_rect = QRectF(0.5, 0.5, w - 1.0, h - 1.0)
            p.setBrush(QColor(t.bg_input))
            p.setPen(QPen(QColor(t.border_subtle), 1.0))
            p.drawRoundedRect(bg_rect, 8.0, 8.0)
            pad_x, pad_y = 10.0, 6.0
            db_reserve = 56.0

        area_w = max(10.0, w - pad_x * 2.0 - db_reserve)
        area_h = max(6.0, h - pad_y * 2.0)
        gap = 2.0 if self._compact else 3.0
        bar_w = max(2.0, (area_w - gap * (self._num_bars - 1)) / float(self._num_bars))
        radius = 1.0 if self._compact else 2.0

        grad = QLinearGradient(0.0, pad_y + area_h, 0.0, pad_y)
        if self._compact:
            grad.setColorAt(0.0, QColor(t.wave_mid))
            grad.setColorAt(0.60, QColor(t.wave_end))
            grad.setColorAt(1.0, QColor("#E0F2FE" if not t.is_light else t.accent))
        else:
            grad.setColorAt(0.0, QColor(t.accent))
            grad.setColorAt(0.58, QColor(t.focus_ring))
            grad.setColorAt(0.84, QColor(t.ok))
            grad.setColorAt(1.0, QColor(t.warn))

        track_color = QColor(t.border_subtle)
        cap_color = QColor(t.text_primary)
        hot_cap_color = QColor(t.warn)

        for i in range(self._num_bars):
            x = pad_x + i * (bar_w + gap)
            # Subtle inactive bar rail
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(track_color)
            p.drawRoundedRect(QRectF(x, pad_y, bar_w, area_h), radius, radius)

            lvl = self._levels[i]
            if lvl > 0.01:
                bh = max(2.0, lvl * area_h)
                by = pad_y + (area_h - bh)
                p.setBrush(grad)
                p.drawRoundedRect(QRectF(x, by, bar_w, bh), radius, radius)

            if not self._compact:
                pk = self._peaks[i]
                if pk > 0.04:
                    py = pad_y + area_h - max(2.0, pk * area_h)
                    p.setBrush(hot_cap_color if pk > 0.85 else cap_color)
                    p.drawRoundedRect(QRectF(x, max(pad_y, py - 1.5), bar_w, 2.0), 1.0, 1.0)

        if not self._compact:
            db_rect = QRectF(w - db_reserve - 4.0, 0.0, db_reserve - 2.0, h)
            font = p.font()
            font.setPointSize(9)
            font.setBold(self._active)
            p.setFont(font)
            if self._active and self._peak_db > -55.0:
                txt = f"{self._peak_db:.0f} {tr('unit_db')}"
                col = t.warn if self._peak_db > -3.0 else t.ok
            else:
                txt = tr("meter_silence")
                col = t.text_muted
            p.setPen(QColor(col))
            p.drawText(db_rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, txt)

        p.end()


class WorkerSignals(QObject):
    engine_status = Signal(str, bool)  # message, is_ready
    steam_message = Signal(str, str)  # text, window_title
    steam_buffer = Signal(str, str)  # buffer, window_title
    quick_hotkey = Signal(int)  # previous foreground hwnd
    overlay_key = Signal(str, str)  # action, payload from WH_KEYBOARD_LL
    overlay_hotkey_captured = Signal(int, str)  # vk, normalized mods from key binder
    stop_all_hotkey = Signal()  # global stop-all-mic-audio combo triggered
    speech_state = Signal(bool, str)  # is_speaking, label
    log_entry = Signal(str)
    sfx_preloaded = Signal(str, float)  # slot_key, duration_sec
    loopback_error = Signal(str)  # per-window loopback error / closed window notice
    model_download_done = Signal(str, bool, str)  # engine_id, ok, message
    model_missing_prompt = Signal(str)  # engine_id missing on first launch / speak
    runtime_banner_update = Signal(bool, int, str, str, str)  # visible, pct (-1=busy), text, kind(busy|ok|warn), action(none|cancel_cuda|restart|hide)
    audio_devices_refreshed = Signal()  # PortAudio refreshed safely in mixer thread
    win_capture_ready = Signal(str, str)  # console_cap, comm_cap from background COM query
    loopback_windows_ready = Signal(list, int)  # [(label, root_pid)], prefer_pid
    bg_audio_loaded = Signal(str, str, float)  # path, name, duration_sec (or dur < 0 on fail)


STOP_HOTKEY_MOD_ITEMS = [
    ("Выкл", ""),
    ("Alt", "Alt"),
    ("Ctrl", "Ctrl"),
    ("` (ё)", "`"),
    ("A (Ф)", "A"), ("B (И)", "B"), ("C (С)", "C"), ("D (В)", "D"),
    ("E (У)", "E"), ("F (А)", "F"), ("G (П)", "G"), ("H (Р)", "H"),
    ("I (Ш)", "I"), ("J (О)", "J"), ("K (Л)", "K"), ("L (Д)", "L"),
    ("M (Ь)", "M"), ("N (Т)", "N"), ("O (Щ)", "O"), ("P (З)", "P"),
    ("Q (Й)", "Q"), ("R (К)", "R"), ("S (Ы)", "S"), ("T (Е)", "T"),
    ("U (Г)", "U"), ("V (М)", "V"), ("W (Ц)", "W"), ("X (Ч)", "X"),
    ("Y (Н)", "Y"), ("Z (Я)", "Z"),
]


class KokoroChatOverlay(QDialog):
    """Floating always-on-top NO-ACTIVATE chat & soundboard overlay triggered via ` (ё).

    Shows WITHOUT stealing Windows focus so fullscreen/borderless games (e.g. Minecraft)
    never open their pause menu; all keystrokes are captured cleanly via WH_KEYBOARD_LL.
    """

    speak_requested = Signal(str)
    stop_requested = Signal()
    bg_toggle_requested = Signal()
    arm_bg_toggled = Signal(bool)
    voice_changed = Signal(str)
    monitor_toggled = Signal(bool)
    auto_hide_toggled = Signal(bool)
    sound_slot_requested = Signal(str)
    sound_stop_requested = Signal()
    capture_changed = Signal(bool)
    loopback_toggle_requested = Signal(int, str)  # target root_pid, label
    loopback_refresh_requested = Signal()
    listen_mic_toggled = Signal(bool)
    opened_over_hwnd = Signal(int)
    visibility_changed = Signal(bool)

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        tokens: Optional[ThemeTokens] = None,
        arrow_png_path: str = "",
    ):
        super().__init__(parent)
        t = tokens or TOKENS
        self._drag_pos = None
        self._positioned = False
        self._capture_active = False
        self._tilde_stop_digit = ""
        self._populated_sfx_slots: set[str] = set()
        self._text_input_mode: bool = False
        self._sfx_buttons: dict[str, QPushButton] = {}
        self._autohide_timer = QTimer(self)
        self._autohide_timer.setSingleShot(True)
        self._autohide_timer.timeout.connect(self._hide_after_sfx)
        self._topmost_timer = QTimer(self)
        self._topmost_timer.setInterval(500)
        self._topmost_timer.timeout.connect(self._pulse_topmost)

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setWindowOpacity(1.0)
        self.setFixedWidth(744)
        self._ov_wp_path: str = ""
        self._ov_wp_img: QImage = QImage()
        self._ov_wp_fit: str = "cover"
        self._ov_wp_dim: int = 58
        self._ov_wp_blur: int = 4
        self._ov_wp_base: str = t.bg_surface if t.is_light else t.bg_subtle
        self._ov_wp_radius: int = t.radius_xl
        self._ov_wp_cache: Optional[QPixmap] = None
        self._ov_wp_key: Optional[tuple] = None
        self._ov_bg_playing: bool = False
        self._ov_lb_running: bool = False
        self._ov_mic_preview: bool = False
        self._last_ov_qss: str = ""
        self._last_ov_icon_sig: str = f"{t.text_primary}|{t.text_secondary}|{t.danger}|{t.ok}|{t.wave_start}|{t.wave_mid}|{t.wave_end}|{t.is_light}"

        arrow_png = arrow_png_path or ensure_combo_arrow_png("#475569" if t.is_light else "#94A3B8")
        self._last_ov_qss = build_overlay_stylesheet(t, arrow_png_path=arrow_png)
        self.setStyleSheet(self._last_ov_qss)

        self._ic_play = make_ui_icon("play_outline", t.text_primary, t.text_disabled)
        self._ic_play_white = make_ui_icon("play_outline", t.accent if t.is_light else "#60A5FA", t.text_disabled)
        self._ic_stop_red = make_ui_icon("stop", t.danger, t.text_disabled)
        self._ic_refresh = make_ui_icon("refresh", t.text_secondary, t.text_disabled)
        self._ic_close = make_ui_icon("close", t.text_secondary, t.text_disabled)
        self._ic_hp = make_ui_icon("headphones", t.text_secondary, t.text_disabled)
        self._ic_hp_ok = make_ui_icon("headphones", t.ok, t.text_disabled)
        self._ic_music = make_ui_icon("music", t.text_secondary, t.text_disabled)
        self._ic_user = make_ui_icon("user", t.text_secondary, t.text_disabled)
        self._ic_sparkle = make_ui_icon("sparkle", "#FFFFFF", t.text_disabled)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        # --- Row 1: Neon Wave Logo + Title + Subtitle + Voice Pill + Beat + Stop + Close ---
        hdr_row = QHBoxLayout()
        hdr_row.setSpacing(8)

        self.logo_lbl = QLabel()
        self.logo_lbl.setFixedSize(22, 22)
        self.logo_lbl.setPixmap(
            make_wave_logo_icon(TOKENS.wave_start, TOKENS.wave_mid, TOKENS.wave_end).pixmap(22, 22)
        )
        hdr_row.addWidget(self.logo_lbl)

        self.brand_lbl = QLabel("ZhanulMicro")
        self.brand_lbl.setObjectName("ovAppTitle")
        hdr_row.addWidget(self.brand_lbl)

        self.title_lbl = QLabel("1-9 звук · 0 сброс")
        self.title_lbl.setObjectName("ovSubtitle")
        hdr_row.addWidget(self.title_lbl, 1)

        self.voice_combo = QComboBox()
        self.voice_combo.setFixedHeight(32)
        self.voice_combo.setIconSize(QSize(14, 14))
        self.voice_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.voice_combo.setMinimumWidth(212)
        self.voice_combo.setMaximumWidth(232)
        self.voice_combo.currentIndexChanged.connect(
            lambda: self.voice_changed.emit(str(self.voice_combo.currentData() or "dima"))
        )
        hdr_row.addWidget(self.voice_combo)

        self.btn_bg_toggle = QPushButton("Бит")
        self.btn_bg_toggle.setIcon(self._ic_play)
        self.btn_bg_toggle.setIconSize(QSize(14, 14))
        self.btn_bg_toggle.setFixedHeight(32)
        self.btn_bg_toggle.setToolTip("Запустить или остановить прикреплённый фон/бит")
        self.btn_bg_toggle.clicked.connect(self.bg_toggle_requested.emit)
        hdr_row.addWidget(self.btn_bg_toggle)

        self.btn_stop = QPushButton("Стоп")
        self.btn_stop.setObjectName("ovStop")
        self.btn_stop.setIcon(self._ic_stop_red)
        self.btn_stop.setIconSize(QSize(12, 12))
        self.btn_stop.setFixedHeight(32)
        self.btn_stop.clicked.connect(self.stop_requested.emit)
        hdr_row.addWidget(self.btn_stop)

        self.btn_close = QPushButton("")
        self.btn_close.setObjectName("ovIconBtn")
        self.btn_close.setIcon(self._ic_close)
        self.btn_close.setIconSize(QSize(13, 13))
        self.btn_close.setFixedSize(32, 32)
        self.btn_close.setAccessibleName("Закрыть оверлей")
        self.btn_close.setToolTip("Закрыть оверлей (Esc)")
        self.btn_close.clicked.connect(self.dismiss)
        hdr_row.addWidget(self.btn_close)
        layout.addLayout(hdr_row)

        # --- Row 2: Live Audio-Reactive Neon Wave Stage (Screenshot 1 Hero) ---
        self.wave_widget = LiveAudioWaveWidget(height=78)
        layout.addWidget(self.wave_widget)

        # --- Row 3: Per-Window Broadcast bar + 6-bar Neon Equalizer ---
        lb_row = QHBoxLayout()
        lb_row.setContentsMargins(0, 0, 0, 0)
        lb_row.setSpacing(6)

        self.lb_lbl = QLabel(tr("ov_window_lbl"))
        lb_row.addWidget(self.lb_lbl)

        self.lb_combo = QComboBox()
        self.lb_combo.setFixedHeight(32)
        self.lb_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.lb_combo.setMinimumContentsLength(10)
        lb_row.addWidget(self.lb_combo, 1)

        self.btn_lb_refresh = QPushButton("")
        self.btn_lb_refresh.setObjectName("ovIconBtn")
        self.btn_lb_refresh.setIcon(self._ic_refresh)
        self.btn_lb_refresh.setIconSize(QSize(14, 14))
        self.btn_lb_refresh.setFixedSize(32, 32)
        self.btn_lb_refresh.setAccessibleName("Обновить список окон")
        self.btn_lb_refresh.setToolTip("Обновить список открытых окон")
        self.btn_lb_refresh.clicked.connect(self.loopback_refresh_requested.emit)
        lb_row.addWidget(self.btn_lb_refresh)

        self.btn_lb_toggle = QPushButton(tr("ov_window_btn"))
        self.btn_lb_toggle.setObjectName("ovLbStart")
        self.btn_lb_toggle.setIcon(self._ic_play_white)
        self.btn_lb_toggle.setIconSize(QSize(14, 14))
        self.btn_lb_toggle.setFixedHeight(32)
        self.btn_lb_toggle.setToolTip("Запустить или остановить трансляцию звука выбранного окна в ZhanulMicro")
        self.btn_lb_toggle.clicked.connect(self._on_ov_lb_clicked)
        lb_row.addWidget(self.btn_lb_toggle)

        self.btn_ov_listen = QPushButton("Слушать")
        self.btn_ov_listen.setCheckable(True)
        self.btn_ov_listen.setIcon(self._ic_hp)
        self.btn_ov_listen.setIconSize(QSize(14, 14))
        self.btn_ov_listen.setFixedHeight(32)
        self.btn_ov_listen.setToolTip("Прослушать итоговый выход ZhanulMicro в наушниках")
        self.btn_ov_listen.toggled.connect(self.listen_mic_toggled.emit)
        lb_row.addWidget(self.btn_ov_listen)

        self.ov_eq_widget = MicEqualizerWidget(num_bars=6, compact=True, compact_width=38)
        lb_row.addWidget(self.ov_eq_widget)

        layout.addLayout(lb_row)

        # --- Row 4: Compact HUD Soundboard bar (populated slots only, anti-aliased smooth pills) ---
        self.sfx_bar_widget = QWidget()
        self.sfx_bar_grid = QGridLayout(self.sfx_bar_widget)
        self.sfx_bar_grid.setContentsMargins(0, 2, 0, 2)
        self.sfx_bar_grid.setHorizontalSpacing(8)
        self.sfx_bar_grid.setVerticalSpacing(6)
        for col in range(3):
            self.sfx_bar_grid.setColumnStretch(col, 1)
        for idx in range(9):
            key = str(idx + 1)
            btn = SmoothPillButton(f"[{key}] —")
            btn.setObjectName("ovSfxPillEmpty")
            btn.setFixedHeight(32)
            btn.setMinimumWidth(0)
            btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.clicked.connect(lambda checked=False, k=key: self.sound_slot_requested.emit(k))
            btn.setVisible(False)
            self._sfx_buttons[key] = btn
        layout.addWidget(self.sfx_bar_widget)

        # --- Row 5: Input + Music Note + Signature Neon Gradient "✦ Сказать" ---
        in_row = QHBoxLayout()
        in_row.setSpacing(8)
        self.input_edit = QLineEdit()
        self.input_edit.setPlaceholderText("Текст → Enter, или клавиши 1–9 для звука (0 — стоп)…")
        self.input_edit.setFixedHeight(40)
        self.input_edit.returnPressed.connect(self._submit)
        self.input_edit.installEventFilter(self)
        in_row.addWidget(self.input_edit, 1)

        self.btn_arm_bg = QPushButton("")
        self.btn_arm_bg.setObjectName("ovIconBtn")
        self.btn_arm_bg.setIcon(self._ic_music)
        self.btn_arm_bg.setIconSize(QSize(16, 16))
        self.btn_arm_bg.setCheckable(True)
        self.btn_arm_bg.setFixedSize(40, 40)
        self.btn_arm_bg.setAccessibleName("Запустить с битом")
        self.btn_arm_bg.setToolTip("Запустить прикреплённый бит вместе с этим сообщением")
        self.btn_arm_bg.toggled.connect(self.arm_bg_toggled.emit)
        in_row.addWidget(self.btn_arm_bg)

        self.btn_send = QPushButton("Сказать")
        self.btn_send.setObjectName("ovSend")
        self.btn_send.setIcon(self._ic_sparkle)
        self.btn_send.setIconSize(QSize(15, 15))
        self.btn_send.setFixedHeight(40)
        self.btn_send.clicked.connect(self._submit)
        in_row.addWidget(self.btn_send)
        layout.addLayout(in_row)

        # --- Row 6: Checkboxes | Divider | Green Status Dot + Label ---
        opt_row = QHBoxLayout()
        opt_row.setContentsMargins(4, 2, 4, 2)
        opt_row.setSpacing(14)
        self.chk_monitor = QCheckBox("Слышать себя")
        self.chk_monitor.toggled.connect(self.monitor_toggled.emit)
        opt_row.addWidget(self.chk_monitor)

        self.chk_autohide = QCheckBox("Скрывать после Enter / звука")
        self.chk_autohide.toggled.connect(self.auto_hide_toggled.emit)
        opt_row.addWidget(self.chk_autohide)

        vdiv = QFrame()
        vdiv.setObjectName("ovVDivider")
        vdiv.setFixedHeight(14)
        opt_row.addWidget(vdiv)

        opt_row.addStretch(1)
        self.status_lbl = QLabel(tr("ov_ready"))
        self.status_lbl.setMaximumWidth(360)
        self.status_lbl.setStyleSheet(status_text_style("ok"))
        opt_row.addWidget(self.status_lbl)
        layout.addLayout(opt_row)
        self._wheel_guard = install_scroll_wheel_guard(self)

    def apply_theme(
        self,
        t: ThemeTokens,
        arrow_png_path: str = "",
        *,
        wallpaper_path: str = "",
        wallpaper_image: Optional[QImage] = None,
        fit_mode: str = "cover",
        dim_pct: int = 58,
        blur_px: int = 4,
        card_opacity: int = 84,
        overlay_opacity: int = 100,
        show_wallpaper: bool = False,
    ) -> None:
        self.setWindowOpacity(max(0.65, min(1.0, float(overlay_opacity) / 100.0)))

        wp = (wallpaper_path or "").strip() if show_wallpaper else ""
        if wp != self._ov_wp_path:
            self._ov_wp_path = wp
            if wallpaper_image is not None and not wallpaper_image.isNull() and wp:
                self._ov_wp_img = wallpaper_image
            elif wp and Path(wp).is_file():
                img = QImage(wp)
                if not img.isNull() and (img.width() > 1600 or img.height() > 1600):
                    img = img.scaled(
                        1600,
                        1600,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                self._ov_wp_img = img
            else:
                self._ov_wp_img = QImage()
        elif wp and self._ov_wp_img.isNull() and wallpaper_image is not None and not wallpaper_image.isNull():
            self._ov_wp_img = wallpaper_image

        self._ov_wp_fit = fit_mode
        self._ov_wp_dim = dim_pct
        self._ov_wp_blur = blur_px
        self._ov_wp_base = t.bg_surface if t.is_light else t.bg_subtle
        self._ov_wp_radius = t.radius_xl
        self._ov_wp_cache = None
        self._ov_wp_key = None

        has_wp = not self._ov_wp_img.isNull()
        new_qss = build_overlay_stylesheet(
            t,
            arrow_png_path=arrow_png_path,
            has_wallpaper=has_wp,
            card_opacity=card_opacity,
        )
        if new_qss != self._last_ov_qss:
            self._last_ov_qss = new_qss
            self.setStyleSheet(new_qss)

        icon_sig = f"{t.text_primary}|{t.text_secondary}|{t.danger}|{t.ok}|{t.wave_start}|{t.wave_mid}|{t.wave_end}|{t.is_light}"
        if icon_sig != self._last_ov_icon_sig:
            self._last_ov_icon_sig = icon_sig
            self.logo_lbl.setPixmap(
                make_wave_logo_icon(t.wave_start, t.wave_mid, t.wave_end).pixmap(22, 22)
            )
            self._ic_play = make_ui_icon("play_outline", t.text_primary, t.text_disabled)
            self._ic_play_white = make_ui_icon("play_outline", t.accent if t.is_light else "#60A5FA", t.text_disabled)
            self._ic_stop_red = make_ui_icon("stop", t.danger, t.text_disabled)
            self._ic_refresh = make_ui_icon("refresh", t.text_secondary, t.text_disabled)
            self._ic_close = make_ui_icon("close", t.text_secondary, t.text_disabled)
            self._ic_hp = make_ui_icon("headphones", t.text_secondary, t.text_disabled)
            self._ic_hp_ok = make_ui_icon("headphones", t.ok, t.text_disabled)
            self._ic_music = make_ui_icon("music", t.text_secondary, t.text_disabled)
            self._ic_user = make_ui_icon("user", t.text_secondary, t.text_disabled)
            self._ic_sparkle = make_ui_icon("sparkle", "#FFFFFF", t.text_disabled)

            self.btn_stop.setIcon(self._ic_stop_red)
            self.btn_close.setIcon(self._ic_close)
            self.btn_lb_refresh.setIcon(self._ic_refresh)
            self.btn_arm_bg.setIcon(self._ic_music)
            self.btn_send.setIcon(self._ic_sparkle)
            self.btn_bg_toggle.setIcon(self._ic_stop_red if self._ov_bg_playing else self._ic_play)
            self.btn_lb_toggle.setIcon(self._ic_stop_red if self._ov_lb_running else self._ic_play_white)
            self.btn_ov_listen.setIcon(self._ic_hp_ok if self._ov_mic_preview else self._ic_hp)
            for i in range(self.voice_combo.count()):
                self.voice_combo.setItemIcon(i, self._ic_user)
            self.status_lbl.setStyleSheet(status_text_style("ok", t))

        self.wave_widget.update()
        self.ov_eq_widget.update()
        self.update()

    def set_wallpaper_params(self, dim_pct: int, blur_px: int) -> None:
        """Fast dim/blur update without re-evaluating QSS or rebuilding icons."""
        self._ov_wp_dim = int(dim_pct)
        self._ov_wp_blur = int(blur_px)
        self._ov_wp_cache = None
        self._ov_wp_key = None
        if self.isVisible():
            self.update()

    def paintEvent(self, event) -> None:
        if not self._ov_wp_img.isNull():
            w = self.width()
            h = self.height()
            if w > 0 and h > 0:
                dpr = float(self.devicePixelRatioF() or 1.0)
                key = (w, h, round(dpr, 2), self._ov_wp_path, self._ov_wp_fit, self._ov_wp_dim, self._ov_wp_blur, self._ov_wp_base)
                if self._ov_wp_cache is None or self._ov_wp_key != key:
                    self._ov_wp_cache = render_wallpaper_pixmap(
                        self._ov_wp_img,
                        QSize(w, h),
                        fit_mode=self._ov_wp_fit,
                        dim_pct=self._ov_wp_dim,
                        blur_px=self._ov_wp_blur,
                        base_color=self._ov_wp_base,
                        scrim_color=self._ov_wp_base,
                        dpr=dpr,
                    )
                    self._ov_wp_key = key
                p = QPainter(self)
                p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                clip = QPainterPath()
                clip.addRoundedRect(QRectF(1.5, 1.5, w - 3.0, h - 3.0), self._ov_wp_radius, self._ov_wp_radius)
                p.setClipPath(clip)
                p.drawPixmap(0, 0, self._ov_wp_cache)
                p.end()
        super().paintEvent(event)

    def _on_ov_lb_clicked(self) -> None:
        pid = int(self.lb_combo.currentData() or 0)
        label = self.lb_combo.currentText().lstrip("● ").strip()
        self.loopback_toggle_requested.emit(pid, label)

    def sync_loopback_windows(
        self,
        items: list[tuple[str, int]],
        selected_pid: int = 0,
    ) -> None:
        prev_pid = selected_pid or int(self.lb_combo.currentData() or 0)
        self.lb_combo.blockSignals(True)
        self.lb_combo.clear()
        if not items:
            self.lb_combo.addItem(tr("ov_no_windows"), 0)
        else:
            for lbl, pid in items:
                self.lb_combo.addItem(lbl, pid)
            if prev_pid:
                idx = self.lb_combo.findData(prev_pid)
                if idx >= 0:
                    self.lb_combo.setCurrentIndex(idx)
        self.lb_combo.blockSignals(False)

    def sync_loopback_state(
        self,
        running: bool,
        active_pid: int = 0,
        active_label: str = "",
        mic_preview: bool = False,
    ) -> None:
        if running and active_pid:
            idx = self.lb_combo.findData(active_pid)
            if idx >= 0:
                self.lb_combo.blockSignals(True)
                self.lb_combo.setCurrentIndex(idx)
                self.lb_combo.blockSignals(False)
        self._ov_lb_running = running
        self._ov_mic_preview = mic_preview
        self.btn_lb_toggle.setText(tr("ov_window_stop") if running else tr("ov_window_btn"))
        self.btn_lb_toggle.setIcon(self._ic_stop_red if running else self._ic_play_white)
        self.btn_lb_toggle.setObjectName("ovLbStop" if running else "ovLbStart")
        self.btn_lb_toggle.style().unpolish(self.btn_lb_toggle)
        self.btn_lb_toggle.style().polish(self.btn_lb_toggle)

        self.btn_ov_listen.blockSignals(True)
        self.btn_ov_listen.setChecked(mic_preview)
        self.btn_ov_listen.setText(tr("ov_listening") if mic_preview else tr("ov_listen"))
        self.btn_ov_listen.setIcon(self._ic_hp_ok if mic_preview else self._ic_hp)
        self.btn_ov_listen.blockSignals(False)

    def apply_language(self, stop_mod: str = "Alt", stop_dig: str = "0") -> None:
        self.sync_stop_hotkey(stop_mod, stop_dig)
        self.btn_bg_toggle.setText(tr("btn_stop_beat") if self._ov_bg_playing else tr("btn_beat"))
        self.btn_stop.setText(tr("btn_stop"))
        self.lb_lbl.setText(tr("ov_window_lbl"))
        self.btn_lb_toggle.setText(tr("ov_window_stop") if self._ov_lb_running else tr("ov_window_btn"))
        self.btn_ov_listen.setText(tr("ov_listening") if self._ov_mic_preview else tr("ov_listen"))
        self.input_edit.setPlaceholderText(tr("ov_input_placeholder"))
        self.btn_send.setText(tr("btn_speak"))
        self.chk_monitor.setText(tr("ov_chk_monitor"))
        self.chk_autohide.setText(tr("ov_chk_autohide"))
        self.status_lbl.setText(f"● {tr('status_ready')}")

    def sync_stop_hotkey(self, mod_key: str, digit: str) -> None:
        mod = (mod_key or "").strip()
        dig = (digit or "0").strip()
        self._tilde_stop_digit = dig if mod == "`" and dig in "0123456789" else ""
        hk = f"{mod}+{dig}" if (mod and dig in "0123456789") else "—"
        self.title_lbl.setText(tr("ov_subtitle", hotkey=hk))

    def sync_soundboard(self, slots: dict[str, dict[str, str]]) -> None:
        # Remove existing grid items without deleting buttons so flash/click refs remain valid
        while self.sfx_bar_grid.count():
            self.sfx_bar_grid.takeAt(0)

        populated_keys: list[str] = []
        for key in [str(i) for i in range(1, 10)]:
            btn = self._sfx_buttons.get(key)
            if btn is None:
                continue
            info = slots.get(key)
            path = (info or {}).get("path", "")
            if path and Path(path).exists():
                populated_keys.append(key)
                name = (info or {}).get("name") or Path(path).stem
                short = name if len(name) <= 22 else name[:21] + "…"
                btn.setText(f"[{key}] {short}")
                if btn.objectName() != "ovSfxPill":
                    btn.setObjectName("ovSfxPill")
                btn.setToolTip(f"Клавиша {key}: {name}")
                btn.setVisible(True)
            else:
                btn.setVisible(False)
            btn.update()

        self._populated_sfx_slots = set(populated_keys)
        for pos, key in enumerate(populated_keys):
            btn = self._sfx_buttons[key]
            self.sfx_bar_grid.addWidget(btn, pos // 3, pos % 3)

        self.sfx_bar_widget.setVisible(bool(populated_keys))
        self.adjustSize()

    def set_active_sound_slots(self, active_keys: set[str]) -> None:
        """Keep currently playing soundboard pills highlighted until playback actually stops."""
        for key, btn in self._sfx_buttons.items():
            if not btn.isVisible():
                continue
            target = "ovSfxPillFlash" if key in active_keys else "ovSfxPill"
            if btn.objectName() != target:
                btn.setObjectName(target)
                btn.update()

    def flash_sound_slot(self, slot_key: str, auto_dismiss: bool = False) -> None:
        btn = self._sfx_buttons.get(slot_key)
        if btn is not None and btn.isVisible():
            if btn.objectName() != "ovSfxPillFlash":
                btn.setObjectName("ovSfxPillFlash")
            btn.update()
        if auto_dismiss and self.chk_autohide.isChecked():
            # Immediately release keyboard back to game, then hide visual flash briefly after
            self._capture_active = False
            self.capture_changed.emit(False)
            self._autohide_timer.start(220)

    def _hide_after_sfx(self) -> None:
        if not self._capture_active:
            self.hide()

    def sync_voices(self, voices: dict[str, dict[str, str]], current_voice: str) -> None:
        self.voice_combo.blockSignals(True)
        self.voice_combo.clear()
        for key, meta in voices.items():
            short_lbl = meta.get("label", key).split(" (")[0]
            self.voice_combo.addItem(self._ic_user, short_lbl, key)
        idx = self.voice_combo.findData(current_voice)
        if idx >= 0:
            self.voice_combo.setCurrentIndex(idx)
        self.voice_combo.blockSignals(False)

    def sync_state(
        self,
        voice: str,
        monitor_enabled: bool,
        auto_hide: bool,
        bg_playing: bool = False,
        arm_bg: bool = False,
    ) -> None:
        self.voice_combo.blockSignals(True)
        idx = self.voice_combo.findData(voice)
        if idx >= 0:
            self.voice_combo.setCurrentIndex(idx)
        self.voice_combo.blockSignals(False)

        self.chk_monitor.blockSignals(True)
        self.chk_monitor.setChecked(monitor_enabled)
        self.chk_monitor.blockSignals(False)

        self.chk_autohide.blockSignals(True)
        self.chk_autohide.setChecked(auto_hide)
        self.chk_autohide.blockSignals(False)

        self.btn_arm_bg.blockSignals(True)
        self.btn_arm_bg.setChecked(arm_bg)
        self.btn_arm_bg.blockSignals(False)

        self._ov_bg_playing = bg_playing
        self.btn_bg_toggle.setText(tr("btn_stop_beat") if bg_playing else tr("btn_beat"))
        self.btn_bg_toggle.setIcon(self._ic_stop_red if bg_playing else self._ic_play)

    def add_chat_line(self, display_text: str) -> None:
        self.wave_widget.set_caption(display_text)

    def set_status(self, speaking: bool, label: str) -> None:
        clean = label if len(label) <= 38 else label[:37] + "…"
        self.status_lbl.setText(clean)
        self.status_lbl.setToolTip(label)
        self.status_lbl.setStyleSheet(status_text_style("speaking" if speaking else "ok"))

    def _reassert_topmost(self) -> None:
        if self.isVisible():
            show_overlay_no_activate(int(self.winId()), cycle_topmost=True)

    def _pulse_topmost(self) -> None:
        if self.isVisible():
            raise_overlay_topmost(int(self.winId()))
        else:
            self._topmost_timer.stop()

    def _set_text_input_mode(self, active: bool) -> None:
        active = bool(active)
        if self._text_input_mode == active:
            return
        self._text_input_mode = active
        self.input_edit.setProperty("textMode", active)
        self.input_edit.style().unpolish(self.input_edit)
        self.input_edit.style().polish(self.input_edit)
        self.input_edit.update()

    def eventFilter(self, obj, event) -> bool:
        if obj is self.input_edit and event.type() == QEvent.Type.MouseButtonPress:
            self._set_text_input_mode(True)
        return super().eventFilter(obj, event)

    def popup_centered(self, prev_hwnd: int = 0) -> None:
        self._autohide_timer.stop()
        self.adjustSize()
        if not self._positioned:
            screen = QApplication.primaryScreen()
            if screen:
                geo = screen.availableGeometry()
                x = geo.x() + (geo.width() - self.width()) // 2
                y = geo.y() + int(geo.height() * 0.56)
                self.move(x, y)
            self._positioned = True
        self.input_edit.clear()
        self._set_text_input_mode(False)
        self._capture_active = True
        self.capture_changed.emit(True)
        self.opened_over_hwnd.emit(int(prev_hwnd or 0))
        # Show strictly WITHOUT activating so fullscreen/borderless games never lose focus or pause!
        self.show()
        self.raise_()
        show_overlay_no_activate(int(self.winId()), cycle_topmost=True)
        QTimer.singleShot(45, self._reassert_topmost)
        QTimer.singleShot(160, self._reassert_topmost)
        self._topmost_timer.start(500)
        self.set_status(False, tr("ov_status_capture"))

    def dismiss(self) -> None:
        self._autohide_timer.stop()
        self._topmost_timer.stop()
        self._set_text_input_mode(False)
        self._capture_active = False
        self.capture_changed.emit(False)
        self.hide()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.visibility_changed.emit(True)

    def hideEvent(self, event) -> None:
        self._topmost_timer.stop()
        self._set_text_input_mode(False)
        if self._capture_active:
            self._capture_active = False
            self.capture_changed.emit(False)
        super().hideEvent(event)
        self.visibility_changed.emit(False)

    @Slot(str, str)
    def handle_hook_key(self, action: str, payload: str) -> None:
        if not self.isVisible() and not self._capture_active:
            return
        if action == "dismiss":
            self.dismiss()
            return
        if action == "submit":
            self._submit()
            return
        if action == "tilde":
            if not self.input_edit.text():
                self.dismiss()
            elif payload and payload.isprintable():
                self._set_text_input_mode(True)
                self.input_edit.insert(payload)
            return
        if action == "numpad_digit":
            self._set_text_input_mode(True)
            self.input_edit.insert(payload)
            return
        if action == "digit":
            if not self.input_edit.text() and not self._text_input_mode:
                if self._tilde_stop_digit and payload == self._tilde_stop_digit:
                    self.sound_stop_requested.emit()
                    self.set_status(False, tr("ov_mic_muted"))
                    if self.chk_autohide.isChecked():
                        self.dismiss()
                    return
                if payload in self._populated_sfx_slots:
                    self.sound_slot_requested.emit(payload)
                    return
            self._set_text_input_mode(True)
            self.input_edit.insert(payload)
            return
        if action == "char":
            self._set_text_input_mode(True)
            self.input_edit.insert(payload)
            return
        if action == "backspace":
            self.input_edit.backspace()
            return
        if action == "delete":
            self.input_edit.del_()
            return
        if action == "ctrl_backspace":
            if self.input_edit.hasSelectedText():
                self.input_edit.del_()
            else:
                pos = self.input_edit.cursorPosition()
                txt = self.input_edit.text()
                left = txt[:pos].rstrip()
                idx = left.rfind(" ")
                new_left = left[: idx + 1] if idx >= 0 else ""
                self.input_edit.setText(new_left + txt[pos:])
                self.input_edit.setCursorPosition(len(new_left))
            return
        if action == "left":
            self.input_edit.cursorBackward(payload == "shift")
            return
        if action == "right":
            self.input_edit.cursorForward(payload == "shift")
            return
        if action == "home":
            self.input_edit.home(payload == "shift")
            return
        if action == "end":
            self.input_edit.end(payload == "shift")
            return
        if action == "select_all":
            self.input_edit.selectAll()
            return
        if action == "paste":
            cb = QApplication.clipboard()
            pasted = (cb.text() if cb else "").replace("\r\n", " ").replace("\n", " ")
            if pasted:
                self._set_text_input_mode(True)
                self.input_edit.insert(pasted)
            return
        if action == "copy":
            sel = self.input_edit.selectedText()
            if sel:
                cb = QApplication.clipboard()
                if cb:
                    cb.setText(sel)
            return
        if action == "cut":
            sel = self.input_edit.selectedText()
            if sel:
                cb = QApplication.clipboard()
                if cb:
                    cb.setText(sel)
                self.input_edit.del_()
            return

    def _submit(self) -> None:
        text = self.input_edit.text().strip()
        self.input_edit.clear()
        if text:
            self.speak_requested.emit(text)
        if self.chk_autohide.isChecked():
            self.dismiss()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.dismiss()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self._drag_pos = None


class KokoroMainWindow(QMainWindow):
    def __init__(
        self,
        config: Optional[AppConfig] = None,
        tokens: Optional[ThemeTokens] = None,
    ):
        super().__init__()
        self.config = config if config is not None else AppConfig.load()
        self.cpu_scheduler = get_cpu_scheduler()
        self.cpu_scheduler.register_protected_current_thread()
        self.cpu_scheduler.configure(
            compute_device=self.config.compute_device,
            mode=self.config.cpu_smart_mode,
        )
        if config is None or not self.config.ui_language:
            detected = set_language(self.config.ui_language)
            if not self.config.ui_language:
                self.config.ui_language = detected
                if is_default_phrases_list(self.config.quick_phrases):
                    self.config.quick_phrases = get_default_phrases(detected)
                self.config.save()
        self.kokoro_engine = KokoroRuEngine()
        self.piper_engine = PiperOnnxEngine()
        self.pocket_engine = PocketRuEngine()
        self.qwen_06b_engine = Qwen3TtsEngine(
            models_dir=QWEN_06B_MODELS_DIR,
            engine_id="qwen3_tts_06b",
            display_name="Qwen3-TTS 0.6B",
        )
        self.qwen_engine = Qwen3TtsEngine()
        for eng in (
            self.kokoro_engine,
            self.piper_engine,
            self.pocket_engine,
            self.qwen_06b_engine,
            self.qwen_engine,
        ):
            eng.set_device(self.config.compute_device)
        self.engine = self._active_engine()
        self.router = AudioRouter()
        self.signals = WorkerSignals()

        self._speech_queue: "queue.Queue[Optional[tuple[int, str, str]]]" = queue.Queue()
        self._playback_queue: "queue.Queue[Optional[tuple[int, str, str, queue.Queue]]]" = queue.Queue()
        self._active_chunk_q: Optional["queue.Queue"] = None
        self._fx_phrase_cache: "OrderedDict[tuple, Tuple[np.ndarray, int]]" = OrderedDict()
        self._fx_phrase_cache_lock = threading.Lock()
        self._fx_phrase_cache_max: int = 48
        self._utterance_gen: int = 0
        self._gen_lock = threading.Lock()
        self._shutdown = False
        self._force_quit = False
        self._is_speaking = False
        self._is_playing = False
        self._arm_bg_next_message = False
        self._last_icon_state: Optional[str] = None
        self._last_bg_playing: Optional[bool] = None
        self._last_lb_running: Optional[bool] = None
        self._lb_started_at: float = 0.0
        self._lb_last_audio_at: float = 0.0
        self._last_synth_ts: float = time.monotonic()
        self._ws_touch_lock = threading.Lock()
        self._steam_buf_was_empty: bool = True
        if tokens is None:
            self._theme_tokens: ThemeTokens = resolve_theme_tokens(
                self.config.theme_id,
                self.config.custom_accent,
                self.config.ui_font_size,
                self.config.ui_radius_scale,
            )
            set_active_tokens(self._theme_tokens)
        else:
            self._theme_tokens = tokens
        self._theme_preset_btns: dict[str, QPushButton] = {}
        self._appearance_syncing: bool = False
        _qapp = QApplication.instance()
        self._last_main_qss: str = _qapp.styleSheet() if _qapp is not None else ""
        self._last_icon_sig: str = ""
        self._last_font_size: int = int(self.config.ui_font_size)
        self._lb_scan_lock = threading.Lock()
        self._lb_pending_autostart: str = ""
        self._device_switch_lock = threading.Lock()
        self._cuda_cancel_event = threading.Event()
        self._cuda_installing = False
        self._cuda_checked = False
        self._rt_action_mode = "none"
        self._cached_vmic_status = (False, None, None)
        self._cached_win_capture = ("", "")
        self._last_mic_banner_sig: Optional[tuple] = None
        self._mic_fix_mode = ""

        self._qss_debounce_timer = QTimer(self)
        self._qss_debounce_timer.setSingleShot(True)
        self._qss_debounce_timer.setInterval(45)
        self._qss_debounce_timer.timeout.connect(lambda: self._apply_appearance(save=True))

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(400)
        self._save_timer.timeout.connect(self.config.save)

        self._audio_ui_refresh_timer = QTimer(self)
        self._audio_ui_refresh_timer.setSingleShot(True)
        self._audio_ui_refresh_timer.setInterval(250)
        self._audio_ui_refresh_timer.timeout.connect(self._refresh_audio_ui)

        self._icons = {
            "active": make_qicon("active"),
            "speaking": make_qicon("speaking"),
            "paused": make_qicon("paused"),
        }
        self._ui_icons = self._build_ui_icon_map(self._theme_tokens)

        self.setWindowTitle(APP_NAME)
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowMinMaxButtonsHint
            | Qt.WindowType.WindowSystemMenuHint
        )
        self.setMinimumSize(760, 620)
        self.resize(900, 760)
        self.setWindowIcon(self._icons["active"])
        self._resize_filter = FramelessResizeFilter(self)

        self._sfx_slot_widgets: dict[str, dict[str, QWidget]] = {}
        self._sfx_durations: dict[str, float] = {}
        self._active_sfx_slots: set[str] = set()
        self._sfx_started_at: float = 0.0
        self._downloading_model: bool = False
        self._capturing_overlay_hotkey: bool = False
        self._tr_field_labels: list[tuple[QLabel, str]] = []

        self.quick_overlay = KokoroChatOverlay(
            tokens=self._theme_tokens,
            arrow_png_path=ensure_combo_arrow_png(
                "#475569" if self._theme_tokens.is_light else "#94A3B8"
            ),
        )
        self.quick_overlay.visibility_changed.connect(lambda _v: self._sync_active_timers())
        self.quick_overlay.speak_requested.connect(
            lambda txt: self.enqueue_speech(txt, source="Оверлей")
        )
        self.quick_overlay.stop_requested.connect(self._on_stop_clicked)
        self.quick_overlay.bg_toggle_requested.connect(self._toggle_bg_playback)
        self.quick_overlay.arm_bg_toggled.connect(self._set_arm_bg)
        self.quick_overlay.voice_changed.connect(self._set_voice_from_tray)
        self.quick_overlay.monitor_toggled.connect(lambda on: self.chk_monitor.setChecked(on))
        self.quick_overlay.auto_hide_toggled.connect(self._on_overlay_autohide_toggled)
        self.quick_overlay.sound_slot_requested.connect(
            lambda key: self._play_sfx_slot(key, from_overlay=True)
        )
        self.quick_overlay.sound_stop_requested.connect(self._stop_all_mic_audio)
        self.quick_overlay.capture_changed.connect(self._on_overlay_capture_changed)
        self.quick_overlay.loopback_toggle_requested.connect(self._on_overlay_loopback_toggle)
        self.quick_overlay.loopback_refresh_requested.connect(self._refresh_loopback_windows)
        self.quick_overlay.listen_mic_toggled.connect(self._on_overlay_listen_toggled)
        self.quick_overlay.opened_over_hwnd.connect(self._on_overlay_opened_over_hwnd)

        self._build_ui()
        self._setup_tray()
        self._connect_signals()
        self._refresh_audio_ui()
        self._refresh_soundboard_ui()
        self._apply_appearance(save=False)
        self._apply_language(save=False)
        self.quick_overlay.sync_stop_hotkey(
            self.config.stop_hotkey_mod, self.config.stop_hotkey_digit
        )
        self._sync_router_settings()
        self.router.start_keepalive()
        self._update_visual_state()

        # Start 2-stage pipelined TTS workers:
        # 1) _synth_worker pre-generates next queued message while current plays
        # 2) _playback_worker plays synthesized messages in strict FIFO order
        self._synth_thread = threading.Thread(target=self._synth_worker, daemon=True)
        self._synth_thread.start()
        self._playback_thread = threading.Thread(target=self._playback_worker, daemon=True)
        self._playback_thread.start()

        # Defer heavy background model/audio/window loaders until AFTER window.show() paints & accepts focus!
        self._bg_started: bool = False
        QTimer.singleShot(40, self._start_deferred_bg_tasks)

        # Start Steam Chat & Global Hotkey watcher
        self.watcher = SteamChatWatcher(
            on_message=lambda msg, title: self.signals.steam_message.emit(msg, title),
            on_buffer_changed=lambda buf, title: self.signals.steam_buffer.emit(buf, title),
            on_quick_hotkey=lambda hwnd: self.signals.quick_hotkey.emit(hwnd),
            on_overlay_key=lambda action, payload: self.signals.overlay_key.emit(action, payload),
            on_stop_all_hotkey=lambda: self.signals.stop_all_hotkey.emit(),
        )
        self.watcher.enabled = self.config.steam_watcher_enabled
        self.watcher.tilde_overlay_enabled = self.config.tilde_overlay_enabled
        self.watcher.ignore_slash_commands = self.config.ignore_slash_commands
        self.watcher.set_stop_hotkey(
            self.config.stop_hotkey_mod, self.config.stop_hotkey_digit
        )
        self.watcher.set_overlay_hotkey(
            self.config.overlay_hotkey_vk, self.config.overlay_hotkey_mods
        )
        self.watcher.start()

        # Periodic UI sync for bg playback & stop-button availability (visibility-gated)
        self._bg_ui_timer = QTimer(self)
        self._bg_ui_timer.setInterval(350)
        self._bg_ui_timer.timeout.connect(self._on_periodic_ui_sync)

        # 30 FPS live spectrum equalizer timer (visibility-gated)
        self._eq_timer = QTimer(self)
        self._eq_timer.setInterval(33)
        self._eq_timer.timeout.connect(self._on_eq_tick)
        self._sync_active_timers()

        # Gentle 45s keeper prevents Windows from trimming idle PocketTTS pages when RAM is plentiful
        self._ws_keep_timer = QTimer(self)
        self._ws_keep_timer.setInterval(45000)
        self._ws_keep_timer.timeout.connect(
            lambda: self._prewarm_after_idle(
                min_idle_sec=30.0, warm_monitor=False, check_free_ram=True
            )
        )
        self._ws_keep_timer.start()

    # =========================================================================
    # UI Construction (Clean Voice-Cockpit Hierarchy on Shared Theme Tokens)
    # =========================================================================

    @staticmethod
    def _make_section_card(title: str = "", meta: str = "") -> tuple[QFrame, QVBoxLayout, QHBoxLayout]:
        """Create a single-layer surface card with optional header row (no nested QGroupBox frames)."""
        card = QFrame()
        card.setObjectName("sectionCard")
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)

        hdr = QHBoxLayout()
        hdr.setContentsMargins(0, 0, 0, 0)
        hdr.setSpacing(8)
        if title:
            title_lbl = QLabel(title)
            title_lbl.setObjectName("sectionTitle")
            hdr.addWidget(title_lbl)
            card._title_lbl = title_lbl
        if meta:
            meta_lbl = QLabel(meta)
            meta_lbl.setObjectName("sectionMeta")
            hdr.addWidget(meta_lbl)
            card._meta_lbl = meta_lbl
        hdr.addStretch(1)
        if title or meta:
            layout.addLayout(hdr)
        return card, layout, hdr

    def _build_ui(self) -> None:
        self._root_widget = WallpaperWidget()
        self._root_widget.setObjectName("centralRoot")
        self.setCentralWidget(self._root_widget)
        root_outer = QVBoxLayout(self._root_widget)
        root_outer.setContentsMargins(0, 0, 0, 0)
        root_outer.setSpacing(0)

        # --- 0. Modern Seamless Antigravity-Style Titlebar ---
        self.title_bar = ModernTitleBar(
            self,
            title=APP_NAME,
            nav_items=[
                (tr("nav_overlay"), lambda: self.quick_overlay.popup_centered(0)),
                (tr("nav_appearance"), lambda: self.tabs.setCurrentIndex(4)),
                (tr("nav_reset_audio"), self._stop_all_mic_audio),
            ],
            on_language_selected=self._on_language_selected,
        )
        root_outer.addWidget(self.title_bar)

        main_layout = QVBoxLayout()
        main_layout.setContentsMargins(16, 12, 16, 10)
        main_layout.setSpacing(10)
        root_outer.addLayout(main_layout, 1)

        # --- 1. Compact Virtual Microphone Status Strip (with expandable guide) ---
        self.mic_banner = QFrame()
        self.mic_banner.setObjectName("micBarWarn")
        mic_outer = QVBoxLayout(self.mic_banner)
        mic_outer.setContentsMargins(12, 8, 12, 8)
        mic_outer.setSpacing(4)

        mic_top = QHBoxLayout()
        mic_top.setContentsMargins(0, 0, 0, 0)
        mic_top.setSpacing(8)

        self.mic_dot = QLabel("●")
        self.mic_dot.setStyleSheet(status_dot_style("warn"))
        mic_top.addWidget(self.mic_dot)

        self.mic_status_label = QLabel(tr("mic_checking"))
        self.mic_status_label.setMinimumWidth(0)
        self.mic_status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        mic_top.addWidget(self.mic_status_label, 1)

        self.btn_fix_mic_route = QPushButton("")
        self.btn_fix_mic_route.setObjectName("warnBtn")
        self.btn_fix_mic_route.setMinimumHeight(28)
        self.btn_fix_mic_route.setVisible(False)
        self.btn_fix_mic_route.clicked.connect(self._on_fix_mic_route_clicked)
        mic_top.addWidget(self.btn_fix_mic_route)

        self.btn_mic_help = QPushButton("Как подключить ▼")
        self.btn_mic_help.setObjectName("ghostBtn")
        self.btn_mic_help.setCheckable(True)
        self.btn_mic_help.setChecked(False)
        self.btn_mic_help.toggled.connect(self._toggle_mic_help)
        mic_top.addWidget(self.btn_mic_help)

        self.btn_refresh_audio = QPushButton("Обновить")
        self.btn_refresh_audio.setMinimumHeight(28)
        self.btn_refresh_audio.setToolTip("Обновить список аудиоустройств")
        self.btn_refresh_audio.clicked.connect(self._on_refresh_audio_clicked)
        mic_top.addWidget(self.btn_refresh_audio)

        self.btn_setup_mic = QPushButton("Настроить")
        self.btn_setup_mic.setMinimumHeight(28)
        self.btn_setup_mic.clicked.connect(self._run_kokoromicro_setup)
        mic_top.addWidget(self.btn_setup_mic)
        mic_outer.addLayout(mic_top)

        self.mic_help_label = QLabel("")
        self.mic_help_label.setObjectName("micInstruction")
        self.mic_help_label.setWordWrap(True)
        self.mic_help_label.setVisible(False)
        mic_outer.addWidget(self.mic_help_label)
        main_layout.addWidget(self.mic_banner)

        # --- 1b. Inline First-Time Setup / GPU CUDA Progress Banner (hidden once ready) ---
        self.runtime_banner = QFrame()
        self.runtime_banner.setObjectName("micBarOk")
        rt_outer = QVBoxLayout(self.runtime_banner)
        rt_outer.setContentsMargins(12, 8, 12, 8)
        rt_outer.setSpacing(6)

        rt_top = QHBoxLayout()
        rt_top.setContentsMargins(0, 0, 0, 0)
        rt_top.setSpacing(8)

        self.rt_dot = QLabel("●")
        self.rt_dot.setStyleSheet(status_dot_style("speaking"))
        rt_top.addWidget(self.rt_dot)

        self.rt_status_label = QLabel("")
        self.rt_status_label.setMinimumWidth(0)
        self.rt_status_label.setWordWrap(True)
        self.rt_status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        rt_top.addWidget(self.rt_status_label, 1)

        self.btn_rt_guide = QPushButton(tr("rt_btn_guide"))
        self.btn_rt_guide.setObjectName("ghostBtn")
        self.btn_rt_guide.setMinimumHeight(26)
        self.btn_rt_guide.setVisible(False)
        self.btn_rt_guide.clicked.connect(self._show_gpu_manual_guide)
        rt_top.addWidget(self.btn_rt_guide)

        self.btn_rt_action = QPushButton("")
        self.btn_rt_action.setObjectName("ghostBtn")
        self.btn_rt_action.setMinimumHeight(26)
        self.btn_rt_action.setVisible(False)
        self.btn_rt_action.clicked.connect(self._on_runtime_banner_action)
        rt_top.addWidget(self.btn_rt_action)
        rt_outer.addLayout(rt_top)

        self.rt_progress = QProgressBar()
        self.rt_progress.setFixedHeight(6)
        self.rt_progress.setTextVisible(False)
        self.rt_progress.setRange(0, 100)
        self.rt_progress.setValue(0)
        self.rt_progress.setStyleSheet(
            "QProgressBar { background: rgba(255,255,255,0.08); border: none; border-radius: 3px; }"
            "QProgressBar::chunk { border-radius: 3px; background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #EC4899, stop:0.5 #7C3AED, stop:1 #38BDF8); }"
        )
        rt_outer.addWidget(self.rt_progress)
        self.runtime_banner.setVisible(False)
        main_layout.addWidget(self.runtime_banner)

        # --- 2. Primary Focal Point: Hero Speak Composer ---
        speak_card = QFrame()
        speak_card.setObjectName("speakHero")
        speak_layout = QHBoxLayout(speak_card)
        speak_layout.setContentsMargins(12, 10, 12, 10)
        speak_layout.setSpacing(8)

        self.text_input = QLineEdit()
        self.text_input.setObjectName("heroInput")
        self.text_input.setPlaceholderText("Например: Привет, отойду на пару минут — Enter чтобы сказать")
        self.text_input.setAccessibleName("Текст для озвучивания")
        self.text_input.setMinimumHeight(42)
        self.text_input.returnPressed.connect(self._on_speak_clicked)
        speak_layout.addWidget(self.text_input, 1)

        self.btn_speak = QPushButton("Сказать")
        self.btn_speak.setObjectName("primaryBtn")
        self.btn_speak.setIcon(self._ui_icons["sparkle"])
        self.btn_speak.setIconSize(QSize(15, 15))
        self.btn_speak.setMinimumHeight(42)
        self.btn_speak.setToolTip("Озвучить текст в виртуальный микрофон (Enter)")
        self.btn_speak.clicked.connect(self._on_speak_clicked)
        speak_layout.addWidget(self.btn_speak)

        self.btn_stop = QPushButton("Стоп")
        self.btn_stop.setObjectName("stopBtn")
        self.btn_stop.setMinimumHeight(42)
        self.btn_stop.setEnabled(False)
        self.btn_stop.setToolTip("Остановить текущую речь и звуки саундпада")
        self.btn_stop.clicked.connect(self._on_stop_clicked)
        speak_layout.addWidget(self.btn_stop)

        self.btn_arm_bg = QPushButton("С битом")
        self.btn_arm_bg.setCheckable(True)
        self.btn_arm_bg.setMinimumHeight(42)
        self.btn_arm_bg.setToolTip("Запустить фоновый бит одновременно со следующей фразой")
        self.btn_arm_bg.toggled.connect(self._set_arm_bg)
        speak_layout.addWidget(self.btn_arm_bg)
        main_layout.addWidget(speak_card)

        # --- 3. Main Tab Widget ---
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_chat_tab(), "Чат и фразы")
        self.tabs.addTab(self._build_soundboard_tab(), "Саундпад (1-9)")
        self.tabs.addTab(self._build_voice_tab(), "Голос и звук")
        self.tabs.addTab(self._build_audio_tab(), "Фон и окно")
        self.tabs.addTab(self._build_appearance_tab(), "Оформление")
        self.tabs.currentChanged.connect(self._on_tab_changed)
        main_layout.addWidget(self.tabs, 1)

        # --- 4. Compact Footer Status Strip (with App Menu containing Quit) ---
        footer_frame = QFrame()
        footer_frame.setObjectName("footerBar")
        footer = QHBoxLayout(footer_frame)
        footer.setContentsMargins(6, 8, 6, 2)
        footer.setSpacing(10)

        self.engine_dot = QLabel("●")
        self.engine_dot.setStyleSheet(status_dot_style("muted"))
        footer.addWidget(self.engine_dot)

        self.engine_status_label = QLabel("Загрузка модели…")
        self.engine_status_label.setStyleSheet(status_text_style("secondary"))
        self.engine_status_label.setMinimumWidth(0)
        self.engine_status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        footer.addWidget(self.engine_status_label, 1)

        self.speaking_indicator = QLabel("Готов")
        self.speaking_indicator.setStyleSheet(status_text_style("ok"))
        footer.addWidget(self.speaking_indicator)

        self.footer_eq_widget = MicEqualizerWidget(num_bars=10, compact=True)
        footer.addWidget(self.footer_eq_widget)

        self.btn_footer_bg = QPushButton("Бит")
        self.btn_footer_bg.setIcon(self._ui_icons["play"])
        self.btn_footer_bg.setIconSize(QSize(13, 13))
        self.btn_footer_bg.setMinimumHeight(32)
        self.btn_footer_bg.setToolTip("Запустить или остановить фоновый бит")
        self.btn_footer_bg.clicked.connect(self._toggle_bg_playback)
        footer.addWidget(self.btn_footer_bg)

        self.btn_hide_tray = QPushButton("В трей")
        self.btn_hide_tray.setMinimumHeight(32)
        self.btn_hide_tray.setToolTip("Свернуть окно в системный трей")
        self.btn_hide_tray.clicked.connect(self.hide)
        footer.addWidget(self.btn_hide_tray)

        self.btn_app_menu = QPushButton("Меню")
        self.btn_app_menu.setMinimumHeight(32)
        self.btn_app_menu.setMinimumWidth(84)
        self.btn_app_menu.setAccessibleName("Меню приложения")
        self._app_menu = QMenu(self)

        act_menu_overlay = self._app_menu.addAction(
            tr("menu_open_overlay", hotkey=self._overlay_hotkey_text())
        )
        act_menu_overlay.triggered.connect(lambda: self.quick_overlay.popup_centered(0))
        self.act_menu_overlay = act_menu_overlay

        self.act_menu_steam = QAction(tr("menu_steam_chat"), self)
        self.act_menu_steam.setCheckable(True)
        self.act_menu_steam.setChecked(self.config.steam_watcher_enabled)
        self.act_menu_steam.toggled.connect(self._on_tray_steam_toggled)
        self._app_menu.addAction(self.act_menu_steam)

        act_menu_stop_all = self._app_menu.addAction(tr("menu_stop_all"))
        act_menu_stop_all.triggered.connect(self._stop_all_mic_audio)
        self.act_menu_stop_all = act_menu_stop_all

        act_menu_theme = self._app_menu.addAction(tr("menu_appearance"))
        act_menu_theme.triggered.connect(lambda: self.tabs.setCurrentIndex(4))
        self.act_menu_theme = act_menu_theme

        self._app_menu.addSeparator()

        act_menu_quit = self._app_menu.addAction(tr("menu_quit"))
        act_menu_quit.triggered.connect(self._quit_app)
        self.act_menu_quit = act_menu_quit

        self.btn_app_menu.setMenu(self._app_menu)
        footer.addWidget(self.btn_app_menu)

        main_layout.addWidget(footer_frame)
        self._configure_tab_order()
        self._wheel_guard = install_scroll_wheel_guard(self)
        self.text_input.setFocus()

    def _configure_tab_order(self) -> None:
        """Keep keyboard Tab focus strictly aligned with visual top-to-bottom, left-to-right flow."""
        order = [
            self.btn_mic_help,
            self.btn_refresh_audio,
            self.btn_setup_mic,
            self.text_input,
            self.btn_speak,
            self.btn_stop,
            self.btn_arm_bg,
            self.tabs,
            self.btn_footer_bg,
            self.btn_hide_tray,
            self.btn_app_menu,
        ]
        for a, b in zip(order, order[1:]):
            QWidget.setTabOrder(a, b)

    def _build_chat_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(2, 12, 2, 12)
        layout.setSpacing(12)

        # --- Card 1: Quick Phrases (header + "+ Добавить" inline, uniform grid) ---
        self.phrases_card, phrases_outer, phrases_hdr = self._make_section_card(
            tr("card_phrases"), tr("card_phrases_meta")
        )
        self.btn_add_phrase = QPushButton(tr("btn_add"))
        self.btn_add_phrase.setObjectName("ghostBtn")
        self.btn_add_phrase.setIcon(self._ui_icons["plus"])
        self.btn_add_phrase.setIconSize(QSize(13, 13))
        self.btn_add_phrase.setMinimumHeight(28)
        self.btn_add_phrase.setToolTip("Добавить новую быструю фразу")
        self.btn_add_phrase.clicked.connect(self._on_add_phrase)
        phrases_hdr.addWidget(self.btn_add_phrase)

        self.phrases_grid_widget = QWidget()
        self.phrases_grid = QGridLayout(self.phrases_grid_widget)
        self.phrases_grid.setContentsMargins(0, 0, 0, 0)
        self.phrases_grid.setHorizontalSpacing(8)
        self.phrases_grid.setVerticalSpacing(8)
        for col in range(5):
            self.phrases_grid.setColumnStretch(col, 1)
        phrases_outer.addWidget(self.phrases_grid_widget)
        layout.addWidget(self.phrases_card)
        self._rebuild_phrases_grid()

        # --- Card 2: Live Controls (Steam Chat + Overlay) & Collapsible Reading Rules ---
        self.ctrl_card, ctrl_layout, _ = self._make_section_card(tr("card_steam"))

        steam_row = QHBoxLayout()
        steam_row.setContentsMargins(0, 0, 0, 0)
        steam_row.setSpacing(12)
        self.chk_steam = QCheckBox("Озвучивать Steam-чат")
        self.chk_steam.setChecked(self.config.steam_watcher_enabled)
        self.chk_steam.toggled.connect(self._on_settings_changed)
        steam_row.addWidget(self.chk_steam)

        self.steam_live_label = QLabel("Ожидание ввода в Steam")
        self.steam_live_label.setObjectName("sectionMeta")
        self.steam_live_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.steam_live_label.setMinimumWidth(0)
        self.steam_live_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        steam_row.addWidget(self.steam_live_label, 1)
        ctrl_layout.addLayout(steam_row)

        ov_row = QHBoxLayout()
        ov_row.setContentsMargins(0, 0, 0, 0)
        ov_row.setSpacing(8)
        self.chk_tilde = QCheckBox(tr("chk_overlay_enable"))
        self.chk_tilde.setChecked(self.config.tilde_overlay_enabled)
        self.chk_tilde.toggled.connect(self._on_settings_changed)
        ov_row.addWidget(self.chk_tilde)

        self.btn_overlay_hotkey = QPushButton(self._overlay_hotkey_text())
        self.btn_overlay_hotkey.setObjectName("hotkeyBindBtn")
        self.btn_overlay_hotkey.setMinimumHeight(30)
        self.btn_overlay_hotkey.setMinimumWidth(92)
        self.btn_overlay_hotkey.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_overlay_hotkey.setToolTip(tr("tip_bind_overlay_hotkey"))
        self.btn_overlay_hotkey.clicked.connect(self._on_toggle_overlay_hotkey_capture)
        ov_row.addWidget(self.btn_overlay_hotkey)

        self.btn_reset_overlay_hotkey = QPushButton()
        self.btn_reset_overlay_hotkey.setObjectName("iconBtn")
        self.btn_reset_overlay_hotkey.setFixedSize(30, 30)
        self.btn_reset_overlay_hotkey.setIcon(self._ui_icons["refresh"])
        self.btn_reset_overlay_hotkey.setIconSize(QSize(13, 13))
        self.btn_reset_overlay_hotkey.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_reset_overlay_hotkey.setToolTip(tr("tip_reset_overlay_hotkey"))
        self.btn_reset_overlay_hotkey.clicked.connect(self._on_reset_overlay_hotkey)
        ov_row.addWidget(self.btn_reset_overlay_hotkey)

        ov_row.addStretch(1)

        self.btn_open_overlay = QPushButton(tr("btn_open_overlay"))
        self.btn_open_overlay.setMinimumHeight(30)
        self.btn_open_overlay.setToolTip(
            tr("menu_open_overlay", hotkey=self._overlay_hotkey_text())
        )
        self.btn_open_overlay.clicked.connect(lambda: self.quick_overlay.popup_centered(0))
        ov_row.addWidget(self.btn_open_overlay)
        ctrl_layout.addLayout(ov_row)

        div = QFrame()
        div.setObjectName("hDivider")
        ctrl_layout.addWidget(div)

        # Collapsible "Правила чтения" disclosure row
        rules_hdr = QHBoxLayout()
        rules_hdr.setContentsMargins(0, 0, 0, 0)
        rules_hdr.setSpacing(8)
        self.btn_reading_rules = QPushButton("► Правила чтения")
        self.btn_reading_rules.setObjectName("disclosureBtn")
        self.btn_reading_rules.setCheckable(True)
        self.btn_reading_rules.setChecked(False)
        self.btn_reading_rules.toggled.connect(self._toggle_reading_rules)
        rules_hdr.addWidget(self.btn_reading_rules)

        self.rules_summary_label = QLabel("")
        self.rules_summary_label.setObjectName("sectionMeta")
        self.rules_summary_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.rules_summary_label.setMinimumWidth(0)
        self.rules_summary_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        rules_hdr.addWidget(self.rules_summary_label, 1)
        ctrl_layout.addLayout(rules_hdr)

        self.reading_rules_panel = QWidget()
        rules_grid = QGridLayout(self.reading_rules_panel)
        rules_grid.setContentsMargins(8, 2, 4, 2)
        rules_grid.setHorizontalSpacing(18)
        rules_grid.setVerticalSpacing(6)

        self.chk_interrupt = QCheckBox("Прерывать текущую фразу новой")
        self.chk_interrupt.setToolTip("Если выключено, фразы встают в очередь с паузой 0.3 с")
        self.chk_interrupt.setChecked(self.config.interrupt_previous)
        self.chk_interrupt.toggled.connect(self._on_settings_changed)
        rules_grid.addWidget(self.chk_interrupt, 0, 0)

        self.chk_expand_slang = QCheckBox("Раскрывать сокращения (щас → сейчас)")
        self.chk_expand_slang.setChecked(self.config.expand_slang)
        self.chk_expand_slang.toggled.connect(self._on_settings_changed)
        rules_grid.addWidget(self.chk_expand_slang, 0, 1)

        self.chk_ignore_slash = QCheckBox("Пропускать /команды")
        self.chk_ignore_slash.setChecked(self.config.ignore_slash_commands)
        self.chk_ignore_slash.toggled.connect(self._on_settings_changed)
        rules_grid.addWidget(self.chk_ignore_slash, 1, 0)

        self.chk_ignore_urls = QCheckBox("Пропускать ссылки (http://...)")
        self.chk_ignore_urls.setChecked(self.config.ignore_urls)
        self.chk_ignore_urls.toggled.connect(self._on_settings_changed)
        rules_grid.addWidget(self.chk_ignore_urls, 1, 1)

        self.reading_rules_panel.setVisible(False)
        ctrl_layout.addWidget(self.reading_rules_panel)
        self._update_rules_summary()
        layout.addWidget(self.ctrl_card)

        # --- Card 3: Session History (with clear empty state + RAM storage) ---
        self.hist_card, hist_layout, _ = self._make_section_card(
            tr("card_history"), tr("card_history_meta")
        )
        self.hist_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.history_stack = QStackedWidget()
        self.history_stack.setMinimumHeight(112)

        empty_panel = QFrame()
        empty_panel.setObjectName("insetPanel")
        empty_layout = QVBoxLayout(empty_panel)
        empty_layout.setContentsMargins(16, 18, 16, 18)
        empty_layout.setSpacing(4)
        empty_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.hist_empty_title = QLabel(tr("history_empty_title"))
        self.hist_empty_title.setObjectName("emptyTitle")
        self.hist_empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self.hist_empty_title)

        self.hist_empty_body = QLabel(tr("history_empty_body"))
        self.hist_empty_body.setObjectName("emptyBody")
        self.hist_empty_body.setWordWrap(True)
        self.hist_empty_body.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self.hist_empty_body)

        self.log_list = QListWidget()
        self.log_list.setAccessibleName("История озвученных фраз")
        self.log_list.itemDoubleClicked.connect(self._on_history_replay)

        self.history_stack.addWidget(empty_panel)
        self.history_stack.addWidget(self.log_list)
        self.history_stack.setCurrentIndex(0)
        hist_layout.addWidget(self.history_stack, 1)
        layout.addWidget(self.hist_card, 1)

        scroll.setWidget(tab)
        return scroll

    def _build_soundboard_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        container = QWidget()
        outer = QVBoxLayout(container)
        outer.setContentsMargins(2, 12, 2, 12)
        outer.setSpacing(12)

        self.sfx_top_card, top_layout, _ = self._make_section_card(
            tr("card_sfx"), tr("card_sfx_meta")
        )

        self.sfx_hint_lbl = QLabel(tr("sfx_hint", hotkey=self._overlay_hotkey_text()))
        self.sfx_hint_lbl.setObjectName("sectionMeta")
        self.sfx_hint_lbl.setWordWrap(True)
        top_layout.addWidget(self.sfx_hint_lbl)

        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(10)
        sfx_vol_lbl = QLabel(tr("lbl_volume"))
        sfx_vol_lbl.setObjectName("fieldLabel")
        self._tr_field_labels.append((sfx_vol_lbl, "lbl_volume"))
        ctrl_row.addWidget(sfx_vol_lbl)
        self.sfx_vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.sfx_vol_slider.setRange(10, 300)
        self.sfx_vol_slider.setValue(int(round(self.config.soundboard_volume * 100)))
        self.sfx_vol_slider.valueChanged.connect(self._on_settings_changed)
        sfx_vol_lbl.setBuddy(self.sfx_vol_slider)
        ctrl_row.addWidget(self.sfx_vol_slider, 1)

        self.sfx_vol_val_label = QLabel(f"{int(self.config.soundboard_volume * 100)}%")
        self.sfx_vol_val_label.setObjectName("valueLabel")
        self.sfx_vol_val_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.sfx_vol_val_label.setMinimumWidth(46)
        ctrl_row.addWidget(self.sfx_vol_val_label)

        self.chk_sfx_overlap = QCheckBox("Накладывать звуки")
        self.chk_sfx_overlap.setToolTip(
            "Если включено — звуки звучат одновременно; если выключено — новый звук заменяет предыдущий."
        )
        self.chk_sfx_overlap.setChecked(self.config.soundboard_overlap)
        self.chk_sfx_overlap.toggled.connect(self._on_settings_changed)
        ctrl_row.addWidget(self.chk_sfx_overlap)

        self.btn_stop_sfx = QPushButton("Сбросить звук в микро")
        self.btn_stop_sfx.setObjectName("stopBtn")
        self.btn_stop_sfx.setMinimumHeight(32)
        self.btn_stop_sfx.setToolTip("Мгновенно заглушить речь, саундпад и фоновый бит")
        self.btn_stop_sfx.clicked.connect(self._stop_all_mic_audio)
        ctrl_row.addWidget(self.btn_stop_sfx)
        top_layout.addLayout(ctrl_row)

        hk_row = QHBoxLayout()
        hk_row.setSpacing(8)
        hk_lbl = QLabel(tr("lbl_stop_hotkey"))
        hk_lbl.setObjectName("fieldLabel")
        self._tr_field_labels.append((hk_lbl, "lbl_stop_hotkey"))
        hk_row.addWidget(hk_lbl)

        self.stop_mod_combo = QComboBox()
        self.stop_mod_combo.setMinimumHeight(32)
        self.stop_mod_combo.setMinimumWidth(96)
        self.stop_mod_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        for lbl, val in STOP_HOTKEY_MOD_ITEMS:
            self.stop_mod_combo.addItem(lbl, val)
        m_idx = self.stop_mod_combo.findData(self.config.stop_hotkey_mod)
        if m_idx >= 0:
            self.stop_mod_combo.setCurrentIndex(m_idx)
        self.stop_mod_combo.currentIndexChanged.connect(self._on_settings_changed)
        hk_lbl.setBuddy(self.stop_mod_combo)
        hk_row.addWidget(self.stop_mod_combo)

        plus_lbl = QLabel("+")
        plus_lbl.setObjectName("sectionMeta")
        hk_row.addWidget(plus_lbl)

        self.stop_digit_combo = QComboBox()
        self.stop_digit_combo.setMinimumHeight(32)
        self.stop_digit_combo.setMinimumWidth(74)
        self.stop_digit_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        for d in "0123456789":
            self.stop_digit_combo.addItem(d, d)
        d_idx = self.stop_digit_combo.findData(self.config.stop_hotkey_digit)
        if d_idx >= 0:
            self.stop_digit_combo.setCurrentIndex(d_idx)
        self.stop_digit_combo.setEnabled(bool(self.config.stop_hotkey_mod))
        self.stop_digit_combo.currentIndexChanged.connect(self._on_settings_changed)
        hk_row.addWidget(self.stop_digit_combo)

        hk_hint = QLabel(tr("hk_hint"))
        hk_hint.setObjectName("sectionMeta")
        hk_hint.setWordWrap(True)
        self._tr_field_labels.append((hk_hint, "hk_hint"))
        hk_row.addWidget(hk_hint, 1)
        top_layout.addLayout(hk_row)

        outer.addWidget(self.sfx_top_card)

        self.sfx_slots_card, slots_outer, _ = self._make_section_card(tr("card_sfx_slots"), "1–9")
        slots_grid = QGridLayout()
        slots_grid.setContentsMargins(0, 0, 0, 0)
        slots_grid.setHorizontalSpacing(10)
        slots_grid.setVerticalSpacing(10)
        slots_grid.setColumnStretch(0, 1)
        slots_grid.setColumnStretch(1, 1)
        slots_grid.setColumnStretch(2, 1)

        for idx in range(9):
            key = str(idx + 1)
            card = QFrame()
            card.setObjectName("sfxCard")
            card.setMinimumHeight(94)
            card.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            cl = QVBoxLayout(card)
            cl.setContentsMargins(10, 9, 10, 9)
            cl.setSpacing(8)

            hdr = QHBoxLayout()
            hdr.setSpacing(6)
            badge = QLabel(key)
            badge.setObjectName("sfxKeyBadge")
            badge.setFixedWidth(24)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            hdr.addWidget(badge)

            name_lbl = QLabel("Пустой слот")
            name_lbl.setMinimumWidth(0)
            name_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            name_lbl.setStyleSheet(status_text_style("muted"))
            hdr.addWidget(name_lbl, 1)

            dur_lbl = QLabel("")
            dur_lbl.setObjectName("sectionMeta")
            hdr.addWidget(dur_lbl)
            cl.addLayout(hdr)

            btns = QHBoxLayout()
            btns.setSpacing(5)

            btn_play = QPushButton("")
            btn_play.setObjectName("sfxPlayBtn")
            btn_play.setIcon(self._ui_icons["play"])
            btn_play.setIconSize(QSize(13, 13))
            btn_play.setFixedSize(32, 32)
            btn_play.setAccessibleName(f"Проиграть слот {key}")
            btn_play.setToolTip(f"Проиграть слот {key} в микрофон и наушники")
            btn_play.clicked.connect(lambda checked=False, k=key: self._play_sfx_slot(k, from_overlay=False))
            btns.addWidget(btn_play)

            btn_load = QPushButton("Добавить")
            btn_load.setMinimumHeight(32)
            btn_load.clicked.connect(lambda checked=False, k=key: self._on_pick_sfx_slot(k))
            btns.addWidget(btn_load, 1)

            btn_ren = QPushButton("")
            btn_ren.setObjectName("iconBtn")
            btn_ren.setIcon(self._ui_icons["edit"])
            btn_ren.setIconSize(QSize(14, 14))
            btn_ren.setFixedSize(32, 32)
            btn_ren.setAccessibleName(f"Переименовать слот {key}")
            btn_ren.setToolTip("Переименовать слот")
            btn_ren.clicked.connect(lambda checked=False, k=key: self._on_rename_sfx_slot(k))
            btns.addWidget(btn_ren)

            btn_clr = QPushButton("")
            btn_clr.setObjectName("iconBtn")
            btn_clr.setIcon(self._ui_icons["close"])
            btn_clr.setIconSize(QSize(13, 13))
            btn_clr.setFixedSize(32, 32)
            btn_clr.setAccessibleName(f"Очистить слот {key}")
            btn_clr.setToolTip("Очистить слот")
            btn_clr.clicked.connect(lambda checked=False, k=key: self._on_clear_sfx_slot(k))
            btns.addWidget(btn_clr)

            cl.addLayout(btns)

            self._sfx_slot_widgets[key] = {
                "card": card,
                "name": name_lbl,
                "dur": dur_lbl,
                "play": btn_play,
                "load": btn_load,
                "rename": btn_ren,
                "clear": btn_clr,
            }
            slots_grid.addWidget(card, idx // 3, idx % 3)

        slots_outer.addLayout(slots_grid)
        outer.addWidget(self.sfx_slots_card)
        outer.addStretch(1)

        scroll.setWidget(container)
        return scroll

    def _build_voice_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        container = QWidget()
        outer = QVBoxLayout(container)
        outer.setContentsMargins(2, 12, 2, 12)
        outer.setSpacing(12)

        # Card 1: Model & Voice Customization
        self.voice_card, voice_outer, voice_hdr = self._make_section_card(tr("card_voice"))
        self.btn_clone_voice = QPushButton(tr("btn_clone"))
        self.btn_clone_voice.setIcon(self._ui_icons["plus"])
        self.btn_clone_voice.setIconSize(QSize(13, 13))
        self.btn_clone_voice.setMinimumHeight(30)
        self.btn_clone_voice.setToolTip("Выбрать образец голоса .wav/.mp3 (5–20 сек) для клонирования")
        self.btn_clone_voice.clicked.connect(self._on_add_cloned_voice)
        voice_hdr.addWidget(self.btn_clone_voice)

        self.btn_delete_all_clones = QPushButton(tr("btn_delete_all_clones"))
        self.btn_delete_all_clones.setObjectName("stopBtn")
        self.btn_delete_all_clones.setIcon(self._ui_icons["trash"])
        self.btn_delete_all_clones.setIconSize(QSize(13, 13))
        self.btn_delete_all_clones.setMinimumHeight(30)
        self.btn_delete_all_clones.setToolTip("Удалить все сохранённые клонированные голоса")
        self.btn_delete_all_clones.clicked.connect(self._on_delete_all_clones)
        voice_hdr.addWidget(self.btn_delete_all_clones)

        self.btn_models_dir = QPushButton(tr("btn_folder"))
        self.btn_models_dir.setIcon(self._ui_icons["folder"])
        self.btn_models_dir.setIconSize(QSize(14, 14))
        self.btn_models_dir.setMinimumHeight(30)
        self.btn_models_dir.setToolTip(f"Открыть папку моделей ({VOICE_MODELS_ROOT})")
        self.btn_models_dir.clicked.connect(self._open_models_folder)
        voice_hdr.addWidget(self.btn_models_dir)

        self.btn_rescan_models = QPushButton("")
        self.btn_rescan_models.setObjectName("iconBtn")
        self.btn_rescan_models.setIcon(self._ui_icons["refresh"])
        self.btn_rescan_models.setIconSize(QSize(15, 15))
        self.btn_rescan_models.setFixedSize(30, 30)
        self.btn_rescan_models.setAccessibleName("Обновить список моделей и голосов")
        self.btn_rescan_models.setToolTip("Обновить список моделей и голосов")
        self.btn_rescan_models.clicked.connect(self._refresh_models_ui)
        voice_hdr.addWidget(self.btn_rescan_models)

        vg = QGridLayout()
        vg.setContentsMargins(0, 0, 0, 0)
        vg.setHorizontalSpacing(12)
        vg.setVerticalSpacing(10)
        vg.setColumnStretch(1, 1)

        # Row 0: Wide Engine Selector (Speed + Model + CPU/GPU) + Compute Device
        lbl_eng = QLabel(tr("lbl_model_mode"))
        lbl_eng.setObjectName("fieldLabel")
        self._tr_field_labels.append((lbl_eng, "lbl_model_mode"))
        vg.addWidget(lbl_eng, 0, 0)

        eng_dev_row = QHBoxLayout()
        eng_dev_row.setContentsMargins(0, 0, 0, 0)
        eng_dev_row.setSpacing(8)

        self.engine_combo = ModelSelectorComboBox()
        self.engine_combo.setMinimumHeight(36)
        self.engine_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.engine_combo.setMinimumContentsLength(10)
        self.engine_combo.view().setMinimumWidth(520)
        for spec in MODEL_CATALOG:
            installed = is_model_installed(spec.engine_id)
            self.engine_combo.addItem(format_model_label(spec, installed), spec.engine_id)
        e_idx = self.engine_combo.findData(self.config.engine_id)
        if e_idx >= 0:
            self.engine_combo.setCurrentIndex(e_idx)
        self.engine_combo.currentIndexChanged.connect(self._on_engine_switched)
        lbl_eng.setBuddy(self.engine_combo)
        eng_dev_row.addWidget(self.engine_combo, 1)

        self.device_combo = ModelSelectorComboBox()
        self.device_combo.setMinimumHeight(36)
        self.device_combo.setMinimumWidth(136)
        self.device_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.device_combo.addItem("GPU (CUDA)", "gpu")
        self.device_combo.addItem("CPU (0 VRAM)", "cpu")
        d_idx = self.device_combo.findData(self.config.compute_device)
        if d_idx >= 0:
            self.device_combo.setCurrentIndex(d_idx)
        self.device_combo.currentIndexChanged.connect(self._on_compute_device_switched)
        eng_dev_row.addWidget(self.device_combo)

        vg.addLayout(eng_dev_row, 0, 1, 1, 2)

        # Row 0b (collapsible): Smart Game-Aware CPU Free-Core Scheduler (shown only on CPU mode)
        self.cpu_smart_panel = QWidget()
        cpu_row = QHBoxLayout(self.cpu_smart_panel)
        cpu_row.setContentsMargins(0, 2, 0, 2)
        cpu_row.setSpacing(10)

        self.cpu_smart_lbl = QLabel(tr("lbl_cpu_smart"))
        self.cpu_smart_lbl.setObjectName("fieldLabel")
        self._tr_field_labels.append((self.cpu_smart_lbl, "lbl_cpu_smart"))
        self.cpu_smart_lbl.setMinimumWidth(92)
        cpu_row.addWidget(self.cpu_smart_lbl)

        self.cpu_smart_combo = QComboBox()
        self.cpu_smart_combo.setMinimumHeight(32)
        self.cpu_smart_combo.setMinimumWidth(185)
        self.cpu_smart_combo.setToolTip(tr("cpu_smart_tip"))
        self.cpu_smart_combo.addItem(tr("cpu_mode_auto"), "auto")
        self.cpu_smart_combo.addItem(tr("cpu_mode_reserve"), "reserve")
        self.cpu_smart_combo.addItem(tr("cpu_mode_eco"), "eco")
        self.cpu_smart_combo.addItem(tr("cpu_mode_off"), "off")
        c_idx = self.cpu_smart_combo.findData(self.config.cpu_smart_mode)
        if c_idx >= 0:
            self.cpu_smart_combo.setCurrentIndex(c_idx)
        self.cpu_smart_combo.currentIndexChanged.connect(self._on_cpu_smart_mode_changed)
        cpu_row.addWidget(self.cpu_smart_combo)

        self.cpu_smart_status_label = QLabel("")
        self.cpu_smart_status_label.setObjectName("hintLabel")
        self.cpu_smart_status_label.setToolTip(tr("cpu_smart_tip"))
        self.cpu_smart_status_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        cpu_row.addWidget(self.cpu_smart_status_label, 1)

        self.cpu_smart_panel.setVisible(self.config.compute_device == "cpu")
        vg.addWidget(self.cpu_smart_panel, 1, 0, 1, 3)

        self._cpu_ui_timer = QTimer(self)
        self._cpu_ui_timer.setInterval(2000)
        self._cpu_ui_timer.timeout.connect(self._refresh_cpu_smart_label)

        # Row 2: Voice
        lbl_voice = QLabel(tr("lbl_voice"))
        lbl_voice.setObjectName("fieldLabel")
        self._tr_field_labels.append((lbl_voice, "lbl_voice"))
        vg.addWidget(lbl_voice, 2, 0)
        self.voice_combo = QComboBox()
        self.voice_combo.setMinimumHeight(34)
        self.voice_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.voice_combo.setMinimumContentsLength(10)
        self.voice_combo.currentIndexChanged.connect(self._on_settings_changed)
        lbl_voice.setBuddy(self.voice_combo)
        vg.addWidget(self.voice_combo, 2, 1)

        self.btn_test_voice = QPushButton(tr("btn_test_voice"))
        self.btn_test_voice.setIcon(self._ui_icons["play"])
        self.btn_test_voice.setIconSize(QSize(13, 13))
        self.btn_test_voice.setMinimumHeight(34)
        self.btn_test_voice.clicked.connect(
            lambda: self.enqueue_speech(tr("test_voice_phrase"), source="Test")
        )
        vg.addWidget(self.btn_test_voice, 2, 2)

        # Row 3: Speed
        lbl_spd = QLabel(tr("lbl_speed"))
        lbl_spd.setObjectName("fieldLabel")
        self._tr_field_labels.append((lbl_spd, "lbl_speed"))
        vg.addWidget(lbl_spd, 3, 0)
        self.speed_slider = QSlider(Qt.Orientation.Horizontal)
        self.speed_slider.setRange(60, 160)
        self.speed_slider.setValue(int(round(self.config.speed * 100)))
        self.speed_slider.valueChanged.connect(self._on_settings_changed)
        lbl_spd.setBuddy(self.speed_slider)
        vg.addWidget(self.speed_slider, 3, 1)
        self.speed_val_label = QLabel(f"{self.config.speed:.2f}x")
        self.speed_val_label.setObjectName("valueLabel")
        self.speed_val_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.speed_val_label.setMinimumWidth(68)
        vg.addWidget(self.speed_val_label, 3, 2)

        # Row 4: Pitch
        lbl_pit = QLabel(tr("lbl_pitch"))
        lbl_pit.setObjectName("fieldLabel")
        self._tr_field_labels.append((lbl_pit, "lbl_pitch"))
        vg.addWidget(lbl_pit, 4, 0)
        self.pitch_slider = QSlider(Qt.Orientation.Horizontal)
        self.pitch_slider.setRange(-12, 12)
        self.pitch_slider.setValue(int(round(self.config.pitch_semitones * 2)))
        self.pitch_slider.valueChanged.connect(self._on_settings_changed)
        lbl_pit.setBuddy(self.pitch_slider)
        vg.addWidget(self.pitch_slider, 4, 1)
        self.pitch_val_label = QLabel(f"{self.config.pitch_semitones:+.1f} {tr('unit_st')}")
        self.pitch_val_label.setObjectName("valueLabel")
        self.pitch_val_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.pitch_val_label.setMinimumWidth(68)
        vg.addWidget(self.pitch_val_label, 4, 2)

        # Row 5: Timbre / Brightness
        lbl_br = QLabel(tr("lbl_timbre"))
        lbl_br.setObjectName("fieldLabel")
        self._tr_field_labels.append((lbl_br, "lbl_timbre"))
        vg.addWidget(lbl_br, 5, 0)
        self.bright_slider = QSlider(Qt.Orientation.Horizontal)
        self.bright_slider.setRange(-5, 5)
        self.bright_slider.setValue(int(round(self.config.brightness)))
        self.bright_slider.valueChanged.connect(self._on_settings_changed)
        lbl_br.setBuddy(self.bright_slider)
        vg.addWidget(self.bright_slider, 5, 1)
        self.bright_val_label = QLabel(f"{self.config.brightness:+.0f}")
        self.bright_val_label.setObjectName("valueLabel")
        self.bright_val_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.bright_val_label.setMinimumWidth(68)
        vg.addWidget(self.bright_val_label, 5, 2)

        # Row 6: Temperature
        lbl_tmp = QLabel(tr("lbl_temp"))
        lbl_tmp.setObjectName("fieldLabel")
        self._tr_field_labels.append((lbl_tmp, "lbl_temp"))
        vg.addWidget(lbl_tmp, 6, 0)
        self.temp_slider = QSlider(Qt.Orientation.Horizontal)
        self.temp_slider.setRange(10, 120)
        self.temp_slider.setValue(int(round(self.config.temperature * 100)))
        self.temp_slider.setToolTip(
            "Ниже (0.20–0.40) — чётче дикция; выше (0.60–0.90) — живее интонация (PocketTTS, Qwen3-TTS, Piper)."
        )
        self.temp_slider.valueChanged.connect(self._on_settings_changed)
        lbl_tmp.setBuddy(self.temp_slider)
        vg.addWidget(self.temp_slider, 6, 1)
        self.temp_val_label = QLabel(f"{self.config.temperature:.2f}")
        self.temp_val_label.setObjectName("valueLabel")
        self.temp_val_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.temp_val_label.setMinimumWidth(68)
        vg.addWidget(self.temp_val_label, 6, 2)

        # Row 7: Voice Pre-Amp Gain
        lbl_gn = QLabel(tr("lbl_gain"))
        lbl_gn.setObjectName("fieldLabel")
        self._tr_field_labels.append((lbl_gn, "lbl_gain"))
        vg.addWidget(lbl_gn, 7, 0)
        self.gain_db_slider = QSlider(Qt.Orientation.Horizontal)
        self.gain_db_slider.setRange(-12, 30)
        self.gain_db_slider.setValue(int(round(self.config.voice_gain_db)))
        self.gain_db_slider.valueChanged.connect(self._on_settings_changed)
        lbl_gn.setBuddy(self.gain_db_slider)
        vg.addWidget(self.gain_db_slider, 7, 1)

        gain_right = QHBoxLayout()
        gain_right.setContentsMargins(0, 0, 0, 0)
        gain_right.setSpacing(8)
        self.gain_db_val_label = QLabel(f"{self.config.voice_gain_db:+.0f} {tr('unit_db')}")
        self.gain_db_val_label.setObjectName("valueLabel")
        self.gain_db_val_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.gain_db_val_label.setMinimumWidth(52)
        gain_right.addWidget(self.gain_db_val_label)
        self.btn_reset_fx = QPushButton(tr("btn_reset"))
        self.btn_reset_fx.setMinimumHeight(30)
        self.btn_reset_fx.clicked.connect(self._reset_voice_fx)
        gain_right.addWidget(self.btn_reset_fx)
        vg.addLayout(gain_right, 7, 2)

        voice_outer.addLayout(vg)
        outer.addWidget(self.voice_card)

        # Card 2: Audio Routing & Volume
        self.audio_card, audio_outer, _ = self._make_section_card(tr("card_audio_dev"))
        ag = QGridLayout()
        ag.setContentsMargins(0, 0, 0, 0)
        ag.setHorizontalSpacing(12)
        ag.setVerticalSpacing(10)
        ag.setColumnStretch(1, 1)

        self.chk_auto_audio = QCheckBox(tr("chk_auto_audio"))
        self.chk_auto_audio.setChecked(bool(self.config.auto_audio_routing))
        self.chk_auto_audio.setToolTip(tr("tip_auto_audio"))
        self.chk_auto_audio.toggled.connect(self._on_auto_audio_toggled)
        ag.addWidget(self.chk_auto_audio, 0, 0, 1, 3)

        self.auto_audio_status_label = QLabel("")
        self.auto_audio_status_label.setObjectName("mutedLabel")
        self.auto_audio_status_label.setWordWrap(True)
        self.auto_audio_status_label.setVisible(bool(self.config.auto_audio_routing))
        ag.addWidget(self.auto_audio_status_label, 1, 0, 1, 3)

        lbl_mic = QLabel(tr("lbl_mic_out"))
        lbl_mic.setObjectName("fieldLabel")
        self._tr_field_labels.append((lbl_mic, "lbl_mic_out"))
        ag.addWidget(lbl_mic, 2, 0)
        self.mic_device_combo = QComboBox()
        self.mic_device_combo.setMinimumHeight(34)
        self.mic_device_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.mic_device_combo.setMinimumContentsLength(12)
        self.mic_device_combo.currentIndexChanged.connect(self._on_settings_changed)
        lbl_mic.setBuddy(self.mic_device_combo)
        ag.addWidget(self.mic_device_combo, 2, 1, 1, 2)

        lbl_mvol = QLabel(tr("lbl_mic_vol"))
        lbl_mvol.setObjectName("fieldLabel")
        self._tr_field_labels.append((lbl_mvol, "lbl_mic_vol"))
        ag.addWidget(lbl_mvol, 3, 0)
        self.vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.vol_slider.setRange(20, 300)
        self.vol_slider.setValue(int(round(self.config.volume * 100)))
        self.vol_slider.valueChanged.connect(self._on_settings_changed)
        lbl_mvol.setBuddy(self.vol_slider)
        ag.addWidget(self.vol_slider, 3, 1)
        self.vol_val_label = QLabel(f"{int(self.config.volume * 100)}%")
        self.vol_val_label.setObjectName("valueLabel")
        self.vol_val_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.vol_val_label.setMinimumWidth(52)
        ag.addWidget(self.vol_val_label, 3, 2)

        self.chk_monitor = QCheckBox(tr("chk_monitor"))
        self.chk_monitor.setChecked(self.config.monitor_enabled)
        self.chk_monitor.toggled.connect(self._on_settings_changed)
        ag.addWidget(self.chk_monitor, 4, 0, 1, 3)

        lbl_monv = QLabel(tr("lbl_mon_vol"))
        lbl_monv.setObjectName("fieldLabel")
        self._tr_field_labels.append((lbl_monv, "lbl_mon_vol"))
        ag.addWidget(lbl_monv, 5, 0)
        self.mon_vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.mon_vol_slider.setRange(10, 300)
        self.mon_vol_slider.setValue(int(round(self.config.monitor_volume * 100)))
        self.mon_vol_slider.valueChanged.connect(self._on_settings_changed)
        lbl_monv.setBuddy(self.mon_vol_slider)
        ag.addWidget(self.mon_vol_slider, 5, 1)
        self.mon_vol_val_label = QLabel(f"{int(self.config.monitor_volume * 100)}%")
        self.mon_vol_val_label.setObjectName("valueLabel")
        self.mon_vol_val_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.mon_vol_val_label.setMinimumWidth(52)
        ag.addWidget(self.mon_vol_val_label, 5, 2)

        lbl_hp = QLabel(tr("lbl_headphones"))
        lbl_hp.setObjectName("fieldLabel")
        self._tr_field_labels.append((lbl_hp, "lbl_headphones"))
        ag.addWidget(lbl_hp, 6, 0)
        self.monitor_device_combo = QComboBox()
        self.monitor_device_combo.setMinimumHeight(34)
        self.monitor_device_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.monitor_device_combo.setMinimumContentsLength(12)
        self.monitor_device_combo.currentIndexChanged.connect(self._on_settings_changed)
        lbl_hp.setBuddy(self.monitor_device_combo)
        ag.addWidget(self.monitor_device_combo, 6, 1, 1, 2)

        audio_outer.addLayout(ag)
        outer.addWidget(self.audio_card)
        outer.addStretch(1)

        scroll.setWidget(container)
        return scroll

    def _build_audio_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        tab = QWidget()
        outer = QVBoxLayout(tab)
        outer.setContentsMargins(2, 12, 2, 12)
        outer.setSpacing(12)

        self.bg_card, bg_layout, bg_hdr = self._make_section_card(
            tr("card_bg_beat"), "MP3, WAV, OGG, FLAC"
        )
        bg_layout.setContentsMargins(14, 10, 14, 10)
        bg_layout.setSpacing(7)
        self.bg_state_label = QLabel("Остановлено")
        self.bg_state_label.setStyleSheet(status_text_style("muted"))
        bg_hdr.addWidget(self.bg_state_label)

        desc = QLabel(tr("bg_desc"))
        desc.setObjectName("sectionMeta")
        desc.setWordWrap(True)
        self._tr_field_labels.append((desc, "bg_desc"))
        bg_layout.addWidget(desc)

        file_row = QHBoxLayout()
        file_row.setSpacing(8)
        self.bg_file_label = QLabel("Файл не выбран")
        self.bg_file_label.setMinimumWidth(0)
        self.bg_file_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.bg_file_label.setStyleSheet(
            f"background-color: {TOKENS.bg_input}; border: 1px solid {TOKENS.border_default}; "
            f"border-radius: {TOKENS.radius_md}px; padding: 7px 12px; color: {TOKENS.text_primary};"
        )
        file_row.addWidget(self.bg_file_label, 1)

        self.btn_pick_bg = QPushButton("Выбрать файл…")
        self.btn_pick_bg.setMinimumHeight(34)
        self.btn_pick_bg.clicked.connect(self._on_pick_bg_audio)
        file_row.addWidget(self.btn_pick_bg)

        self.btn_clear_bg = QPushButton("Убрать")
        self.btn_clear_bg.setMinimumHeight(34)
        self.btn_clear_bg.clicked.connect(self._on_clear_bg_audio)
        file_row.addWidget(self.btn_clear_bg)
        bg_layout.addLayout(file_row)

        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(8)

        self.btn_play_bg = QPushButton("Запустить бит")
        self.btn_play_bg.setIcon(self._ui_icons["play"])
        self.btn_play_bg.setIconSize(QSize(13, 13))
        self.btn_play_bg.setMinimumHeight(36)
        self.btn_play_bg.clicked.connect(self._start_bg_now)
        ctrl_row.addWidget(self.btn_play_bg)

        self.btn_stop_bg = QPushButton("Стоп бита")
        self.btn_stop_bg.setObjectName("stopBtn")
        self.btn_stop_bg.setIcon(self._ui_icons["stop"])
        self.btn_stop_bg.setIconSize(QSize(12, 12))
        self.btn_stop_bg.setMinimumHeight(36)
        self.btn_stop_bg.setEnabled(False)
        self.btn_stop_bg.clicked.connect(self._stop_bg_now)
        ctrl_row.addWidget(self.btn_stop_bg)

        ctrl_row.addStretch(1)
        bg_layout.addLayout(ctrl_row)

        grid = QGridLayout()
        grid.setContentsMargins(0, 2, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(5)
        grid.setColumnStretch(1, 1)

        lbl_bgv = QLabel(tr("lbl_beat_vol"))
        lbl_bgv.setObjectName("fieldLabel")
        self._tr_field_labels.append((lbl_bgv, "lbl_beat_vol"))
        grid.addWidget(lbl_bgv, 0, 0)
        self.bg_vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.bg_vol_slider.setRange(5, 250)
        self.bg_vol_slider.setValue(int(round(self.config.bg_volume * 100)))
        self.bg_vol_slider.valueChanged.connect(self._on_settings_changed)
        lbl_bgv.setBuddy(self.bg_vol_slider)
        grid.addWidget(self.bg_vol_slider, 0, 1)
        self.bg_vol_val_label = QLabel(f"{int(self.config.bg_volume * 100)}%")
        self.bg_vol_val_label.setObjectName("valueLabel")
        self.bg_vol_val_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.bg_vol_val_label.setMinimumWidth(52)
        grid.addWidget(self.bg_vol_val_label, 0, 2)

        self.chk_arm_bg = QCheckBox("Запускать бит вместе со следующей фразой")
        self.chk_arm_bg.toggled.connect(self._set_arm_bg)
        grid.addWidget(self.chk_arm_bg, 1, 0, 1, 3)

        self.chk_bg_loop = QCheckBox("Повторять по кругу (Loop)")
        self.chk_bg_loop.setChecked(self.config.bg_loop)
        self.chk_bg_loop.toggled.connect(self._on_settings_changed)
        grid.addWidget(self.chk_bg_loop, 2, 0, 1, 3)

        self.chk_bg_duck = QCheckBox("Приглушать бит во время речи")
        self.chk_bg_duck.setChecked(self.config.bg_ducking)
        self.chk_bg_duck.toggled.connect(self._on_settings_changed)
        grid.addWidget(self.chk_bg_duck, 3, 0, 1, 3)

        bg_layout.addLayout(grid)
        outer.addWidget(self.bg_card)

        # --- Card 2: Per-Window Audio Broadcast (WASAPI Process Loopback) ---
        self.lb_card, lb_layout, lb_hdr = self._make_section_card(
            tr("card_window_lb"), tr("card_window_lb_meta")
        )
        self.lb_state_label = QLabel("Остановлено")
        self.lb_state_label.setStyleSheet(status_text_style("muted"))
        lb_hdr.addWidget(self.lb_state_label)

        lb_desc = QLabel(tr("lb_desc"))
        lb_desc.setObjectName("sectionMeta")
        lb_desc.setWordWrap(True)
        self._tr_field_labels.append((lb_desc, "lb_desc"))
        lb_layout.addWidget(lb_desc)

        win_row = QHBoxLayout()
        win_row.setSpacing(8)
        lbl_win = QLabel(tr("lbl_window"))
        lbl_win.setObjectName("fieldLabel")
        self._tr_field_labels.append((lbl_win, "lbl_window"))
        win_row.addWidget(lbl_win)

        self.lb_window_combo = QComboBox()
        self.lb_window_combo.setMinimumHeight(34)
        self.lb_window_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.lb_window_combo.setMinimumContentsLength(12)
        lbl_win.setBuddy(self.lb_window_combo)
        win_row.addWidget(self.lb_window_combo, 1)

        self.btn_refresh_windows = QPushButton("")
        self.btn_refresh_windows.setObjectName("iconBtn")
        self.btn_refresh_windows.setIcon(self._ui_icons["refresh"])
        self.btn_refresh_windows.setIconSize(QSize(15, 15))
        self.btn_refresh_windows.setFixedSize(34, 34)
        self.btn_refresh_windows.setAccessibleName("Обновить список окон")
        self.btn_refresh_windows.setToolTip("Обновить список открытых окон и приложений")
        self.btn_refresh_windows.clicked.connect(self._refresh_loopback_windows)
        win_row.addWidget(self.btn_refresh_windows)
        lb_layout.addLayout(win_row)

        lb_ctrl = QHBoxLayout()
        lb_ctrl.setSpacing(8)

        self.btn_start_lb = QPushButton("Пуск")
        self.btn_start_lb.setObjectName("primaryBtn")
        self.btn_start_lb.setIcon(self._ui_icons["play_white"])
        self.btn_start_lb.setIconSize(QSize(13, 13))
        self.btn_start_lb.setMinimumHeight(36)
        self.btn_start_lb.setToolTip("Начать трансляцию звука выбранного окна в ZhanulMicro")
        self.btn_start_lb.clicked.connect(self._start_loopback_now)
        lb_ctrl.addWidget(self.btn_start_lb)

        self.btn_stop_lb = QPushButton("Стоп")
        self.btn_stop_lb.setObjectName("stopBtn")
        self.btn_stop_lb.setIcon(self._ui_icons["stop"])
        self.btn_stop_lb.setIconSize(QSize(12, 12))
        self.btn_stop_lb.setMinimumHeight(36)
        self.btn_stop_lb.setEnabled(False)
        self.btn_stop_lb.setToolTip("Остановить трансляцию окна")
        self.btn_stop_lb.clicked.connect(self._stop_loopback_now)
        lb_ctrl.addWidget(self.btn_stop_lb)

        self.btn_listen_mic = QPushButton("Слушать микро")
        self.btn_listen_mic.setCheckable(True)
        self.btn_listen_mic.setIcon(self._ui_icons["headphones"])
        self.btn_listen_mic.setIconSize(QSize(14, 14))
        self.btn_listen_mic.setMinimumHeight(36)
        self.btn_listen_mic.setToolTip(
            "Прослушать в наушниках реальный выход ZhanulMicro (как его слышат собеседники). "
            "Выключите после проверки, чтобы не слышать окно дважды."
        )
        self.btn_listen_mic.toggled.connect(self._on_listen_mic_toggled)
        lb_ctrl.addWidget(self.btn_listen_mic)

        lb_ctrl.addStretch(1)
        self.lb_mini_eq = MicEqualizerWidget(num_bars=6, compact=True, compact_width=40)
        lb_ctrl.addWidget(self.lb_mini_eq)
        lb_layout.addLayout(lb_ctrl)

        self.lb_wave_widget = LiveAudioWaveWidget(height=64)
        self.lb_wave_widget.set_show_db(True)
        self.lb_wave_widget.setToolTip("Живая волна сигнала, уходящего в ZhanulMicro")
        lb_layout.addWidget(self.lb_wave_widget)

        self.lb_silence_hint = QLabel(tr("lb_silence_hint"))
        self.lb_silence_hint.setObjectName("sectionMeta")
        self.lb_silence_hint.setWordWrap(True)
        self.lb_silence_hint.setVisible(False)
        lb_layout.addWidget(self.lb_silence_hint)

        lb_grid = QGridLayout()
        lb_grid.setContentsMargins(0, 4, 0, 0)
        lb_grid.setHorizontalSpacing(12)
        lb_grid.setVerticalSpacing(8)
        lb_grid.setColumnStretch(1, 1)

        lbl_lbv = QLabel(tr("lbl_win_vol"))
        lbl_lbv.setObjectName("fieldLabel")
        self._tr_field_labels.append((lbl_lbv, "lbl_win_vol"))
        lb_grid.addWidget(lbl_lbv, 0, 0)
        self.lb_vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.lb_vol_slider.setRange(10, 200)
        self.lb_vol_slider.setValue(int(round(self.config.loopback_volume * 100)))
        self.lb_vol_slider.valueChanged.connect(self._on_settings_changed)
        lbl_lbv.setBuddy(self.lb_vol_slider)
        lb_grid.addWidget(self.lb_vol_slider, 0, 1)
        self.lb_vol_val_label = QLabel(f"{int(self.config.loopback_volume * 100)}%")
        self.lb_vol_val_label.setObjectName("valueLabel")
        self.lb_vol_val_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.lb_vol_val_label.setMinimumWidth(52)
        lb_grid.addWidget(self.lb_vol_val_label, 0, 2)

        self.chk_lb_duck = QCheckBox("Приглушать звук окна во время речи")
        self.chk_lb_duck.setChecked(self.config.loopback_ducking)
        self.chk_lb_duck.toggled.connect(self._on_settings_changed)
        lb_grid.addWidget(self.chk_lb_duck, 1, 0, 1, 3)

        lb_layout.addLayout(lb_grid)
        outer.addWidget(self.lb_card)
        outer.addStretch(1)

        scroll.setWidget(tab)
        return scroll

    @staticmethod
    def _build_ui_icon_map(t: ThemeTokens) -> dict[str, QIcon]:
        return {
            "play": make_ui_icon("play_outline", t.text_primary, t.text_disabled),
            "play_white": make_ui_icon("play", "#FFFFFF", t.text_disabled),
            "stop": make_ui_icon("stop", t.danger, t.text_disabled),
            "refresh": make_ui_icon("refresh", t.text_secondary, t.text_disabled),
            "refresh_white": make_ui_icon("refresh", "#FFFFFF", t.text_disabled),
            "edit": make_ui_icon("edit", t.text_secondary, t.text_disabled),
            "close": make_ui_icon("close", t.text_secondary, t.text_disabled),
            "plus": make_ui_icon("plus", t.text_secondary, t.text_disabled),
            "folder": make_ui_icon("folder", t.text_secondary, t.text_disabled),
            "headphones": make_ui_icon("headphones", t.text_secondary, t.text_disabled),
            "headphones_ok": make_ui_icon("headphones", t.ok, t.text_disabled),
            "music": make_ui_icon("music", t.text_secondary, t.text_disabled),
            "sparkle": make_ui_icon("sparkle", "#FFFFFF", t.text_disabled),
            "trash": make_ui_icon("trash", t.danger, t.text_disabled),
        }

    @staticmethod
    def _make_theme_swatch_icon(bg_hex: str, accent_hex: str, border_hex: str) -> QIcon:
        """Render a crisp dual-tone HiDPI circle swatch representing a theme preset."""
        icon = QIcon()
        for sz in (16, 24, 32):
            pix = QPixmap(sz, sz)
            pix.fill(Qt.GlobalColor.transparent)
            p = QPainter(pix)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            s = float(sz)
            m = s * 0.10
            rect = QRectF(m, m, s - 2 * m, s - 2 * m)
            p.setPen(QPen(QColor(border_hex), max(1.0, s * 0.08)))
            p.setBrush(QColor(bg_hex))
            p.drawEllipse(rect)
            dot_d = s * 0.44
            dot_m = (s - dot_d) * 0.5
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(accent_hex))
            p.drawEllipse(QRectF(dot_m, dot_m, dot_d, dot_d))
            p.end()
            icon.addPixmap(pix)
        return icon

    def _build_appearance_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        tab = QWidget()
        outer = QVBoxLayout(tab)
        outer.setContentsMargins(2, 12, 2, 12)
        outer.setSpacing(12)

        # --- Card 1: Theme Presets & Custom Accent ---
        self.theme_card, theme_layout, _ = self._make_section_card(
            tr("card_theme"), tr("card_theme_meta")
        )

        presets_grid = QGridLayout()
        presets_grid.setContentsMargins(0, 0, 0, 0)
        presets_grid.setHorizontalSpacing(8)
        presets_grid.setVerticalSpacing(8)
        for col in range(4):
            presets_grid.setColumnStretch(col, 1)

        self._theme_preset_btns.clear()
        for idx, (tid, (label, tok)) in enumerate(THEME_PRESETS.items()):
            btn = QPushButton(label)
            btn.setObjectName("themePresetBtn")
            btn.setIcon(self._make_theme_swatch_icon(tok.bg_surface, tok.accent, tok.border_strong))
            btn.setIconSize(QSize(16, 16))
            btn.setMinimumHeight(36)
            btn.setMinimumWidth(0)
            btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            btn.setToolTip(f"Переключить тему на «{label}»")
            btn.clicked.connect(lambda checked=False, k=tid: self._on_select_theme_preset(k))
            self._theme_preset_btns[tid] = btn
            presets_grid.addWidget(btn, idx // 4, idx % 4)
        theme_layout.addLayout(presets_grid)

        accent_row = QHBoxLayout()
        accent_row.setContentsMargins(0, 4, 0, 0)
        accent_row.setSpacing(8)
        lbl_acc = QLabel(tr("lbl_custom_accent"))
        lbl_acc.setObjectName("fieldLabel")
        self._tr_field_labels.append((lbl_acc, "lbl_custom_accent"))
        accent_row.addWidget(lbl_acc)

        self._accent_swatch_lbl = QLabel("")
        self._accent_swatch_lbl.setFixedSize(26, 26)
        accent_row.addWidget(self._accent_swatch_lbl)

        self._accent_hex_lbl = QLabel("")
        self._accent_hex_lbl.setObjectName("sectionMeta")
        accent_row.addWidget(self._accent_hex_lbl)

        accent_row.addStretch(1)

        self.btn_pick_accent = QPushButton("Выбрать цвет…")
        self.btn_pick_accent.setMinimumHeight(32)
        self.btn_pick_accent.clicked.connect(self._on_pick_custom_accent)
        accent_row.addWidget(self.btn_pick_accent)

        self.btn_reset_accent = QPushButton("Цвет темы")
        self.btn_reset_accent.setMinimumHeight(32)
        self.btn_reset_accent.setToolTip("Вернуть стандартный акцент выбранной темы")
        self.btn_reset_accent.clicked.connect(self._on_reset_custom_accent)
        accent_row.addWidget(self.btn_reset_accent)
        theme_layout.addLayout(accent_row)

        outer.addWidget(self.theme_card)

        # --- Card 2: Custom Wallpaper / Background Image ---
        self.wp_card, wp_layout, _ = self._make_section_card(
            tr("card_wallpaper"), "PNG, JPG, WEBP, BMP"
        )

        wp_file_row = QHBoxLayout()
        wp_file_row.setSpacing(8)

        self._wallpaper_thumb_lbl = QLabel("Нет")
        self._wallpaper_thumb_lbl.setFixedSize(64, 38)
        self._wallpaper_thumb_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        wp_file_row.addWidget(self._wallpaper_thumb_lbl)

        self._wallpaper_name_lbl = QLabel("Картинка не выбрана — используется цвет темы")
        self._wallpaper_name_lbl.setMinimumWidth(0)
        self._wallpaper_name_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        wp_file_row.addWidget(self._wallpaper_name_lbl, 1)

        self.btn_pick_wallpaper = QPushButton("Выбрать картинку…")
        self.btn_pick_wallpaper.setObjectName("primaryBtn")
        self.btn_pick_wallpaper.setIcon(self._ui_icons["folder"])
        self.btn_pick_wallpaper.setIconSize(QSize(14, 14))
        self.btn_pick_wallpaper.setMinimumHeight(34)
        self.btn_pick_wallpaper.clicked.connect(self._on_pick_wallpaper)
        wp_file_row.addWidget(self.btn_pick_wallpaper)

        self.btn_clear_wallpaper = QPushButton("Убрать")
        self.btn_clear_wallpaper.setMinimumHeight(34)
        self.btn_clear_wallpaper.clicked.connect(self._on_clear_wallpaper)
        wp_file_row.addWidget(self.btn_clear_wallpaper)
        wp_layout.addLayout(wp_file_row)

        wp_grid = QGridLayout()
        wp_grid.setContentsMargins(0, 4, 0, 0)
        wp_grid.setHorizontalSpacing(12)
        wp_grid.setVerticalSpacing(8)
        wp_grid.setColumnStretch(1, 1)

        lbl_fit = QLabel(tr("lbl_wp_fit"))
        lbl_fit.setObjectName("fieldLabel")
        self._tr_field_labels.append((lbl_fit, "lbl_wp_fit"))
        wp_grid.addWidget(lbl_fit, 0, 0)
        self.wp_fit_combo = QComboBox()
        self.wp_fit_combo.setMinimumHeight(32)
        self.wp_fit_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.wp_fit_combo.addItem(tr("wp_fit_cover"), "cover")
        self.wp_fit_combo.addItem(tr("wp_fit_contain"), "contain")
        self.wp_fit_combo.addItem(tr("wp_fit_center"), "center")
        f_idx = self.wp_fit_combo.findData(self.config.bg_image_fit)
        if f_idx >= 0:
            self.wp_fit_combo.setCurrentIndex(f_idx)
        self.wp_fit_combo.currentIndexChanged.connect(self._on_appearance_control_changed)
        lbl_fit.setBuddy(self.wp_fit_combo)
        wp_grid.addWidget(self.wp_fit_combo, 0, 1, 1, 2)

        lbl_dim = QLabel(tr("lbl_wp_dim"))
        lbl_dim.setObjectName("fieldLabel")
        self._tr_field_labels.append((lbl_dim, "lbl_wp_dim"))
        wp_grid.addWidget(lbl_dim, 1, 0)
        self.wp_dim_slider = QSlider(Qt.Orientation.Horizontal)
        self.wp_dim_slider.setRange(0, 95)
        self.wp_dim_slider.setValue(int(self.config.bg_image_dim))
        self.wp_dim_slider.setToolTip("Помогает сохранить читаемость текста поверх яркой или пёстрой картинки")
        self.wp_dim_slider.valueChanged.connect(self._on_wallpaper_live_slider)
        lbl_dim.setBuddy(self.wp_dim_slider)
        wp_grid.addWidget(self.wp_dim_slider, 1, 1)
        self.wp_dim_val_label = QLabel(f"{int(self.config.bg_image_dim)}%")
        self.wp_dim_val_label.setObjectName("valueLabel")
        self.wp_dim_val_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.wp_dim_val_label.setMinimumWidth(52)
        wp_grid.addWidget(self.wp_dim_val_label, 1, 2)

        lbl_blur = QLabel(tr("lbl_wp_blur"))
        lbl_blur.setObjectName("fieldLabel")
        self._tr_field_labels.append((lbl_blur, "lbl_wp_blur"))
        wp_grid.addWidget(lbl_blur, 2, 0)
        self.wp_blur_slider = QSlider(Qt.Orientation.Horizontal)
        self.wp_blur_slider.setRange(0, 24)
        self.wp_blur_slider.setValue(int(self.config.bg_image_blur))
        self.wp_blur_slider.valueChanged.connect(self._on_wallpaper_live_slider)
        lbl_blur.setBuddy(self.wp_blur_slider)
        wp_grid.addWidget(self.wp_blur_slider, 2, 1)
        self.wp_blur_val_label = QLabel(f"{int(self.config.bg_image_blur)} px")
        self.wp_blur_val_label.setObjectName("valueLabel")
        self.wp_blur_val_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.wp_blur_val_label.setMinimumWidth(52)
        wp_grid.addWidget(self.wp_blur_val_label, 2, 2)

        lbl_op = QLabel(tr("lbl_wp_opacity"))
        lbl_op.setObjectName("fieldLabel")
        self._tr_field_labels.append((lbl_op, "lbl_wp_opacity"))
        wp_grid.addWidget(lbl_op, 3, 0)
        self.wp_card_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.wp_card_opacity_slider.setRange(40, 100)
        self.wp_card_opacity_slider.setValue(int(self.config.bg_card_opacity))
        self.wp_card_opacity_slider.setToolTip("Меньше — более «стеклянные» карточки, сильнее видна картинка")
        self.wp_card_opacity_slider.valueChanged.connect(self._on_card_opacity_slider)
        lbl_op.setBuddy(self.wp_card_opacity_slider)
        wp_grid.addWidget(self.wp_card_opacity_slider, 3, 1)
        self.wp_card_opacity_val_label = QLabel(f"{int(self.config.bg_card_opacity)}%")
        self.wp_card_opacity_val_label.setObjectName("valueLabel")
        self.wp_card_opacity_val_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.wp_card_opacity_val_label.setMinimumWidth(52)
        wp_grid.addWidget(self.wp_card_opacity_val_label, 3, 2)

        self.chk_wp_overlay = QCheckBox(tr("chk_wp_overlay", hotkey=self._overlay_hotkey_text()))
        self.chk_wp_overlay.setChecked(bool(self.config.bg_image_in_overlay))
        self.chk_wp_overlay.toggled.connect(self._on_appearance_control_changed)
        wp_grid.addWidget(self.chk_wp_overlay, 4, 0, 1, 3)

        wp_layout.addLayout(wp_grid)
        outer.addWidget(self.wp_card)

        # --- Card 3: Interface Density, Corners & Overlay Opacity ---
        self.ui_card, ui_layout, ui_hdr = self._make_section_card(tr("card_ui_ov"))

        self.btn_reset_appearance = QPushButton("Сбросить оформление")
        self.btn_reset_appearance.setObjectName("ghostBtn")
        self.btn_reset_appearance.setMinimumHeight(28)
        self.btn_reset_appearance.clicked.connect(self._on_reset_appearance)
        ui_hdr.addWidget(self.btn_reset_appearance)

        ug = QGridLayout()
        ug.setContentsMargins(0, 0, 0, 0)
        ug.setHorizontalSpacing(12)
        ug.setVerticalSpacing(8)
        ug.setColumnStretch(1, 1)

        lbl_fs = QLabel(tr("lbl_font_size"))
        lbl_fs.setObjectName("fieldLabel")
        self._tr_field_labels.append((lbl_fs, "lbl_font_size"))
        ug.addWidget(lbl_fs, 0, 0)
        self.ui_font_combo = QComboBox()
        self.ui_font_combo.setMinimumHeight(32)
        self.ui_font_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.ui_font_combo.addItem(tr("font_compact"), 12)
        self.ui_font_combo.addItem(tr("font_normal"), 13)
        self.ui_font_combo.addItem(tr("font_large"), 14)
        fs_idx = self.ui_font_combo.findData(int(self.config.ui_font_size))
        if fs_idx >= 0:
            self.ui_font_combo.setCurrentIndex(fs_idx)
        self.ui_font_combo.currentIndexChanged.connect(self._on_appearance_control_changed)
        lbl_fs.setBuddy(self.ui_font_combo)
        ug.addWidget(self.ui_font_combo, 0, 1, 1, 2)

        lbl_rad = QLabel(tr("lbl_radius"))
        lbl_rad.setObjectName("fieldLabel")
        self._tr_field_labels.append((lbl_rad, "lbl_radius"))
        ug.addWidget(lbl_rad, 1, 0)
        self.ui_radius_combo = QComboBox()
        self.ui_radius_combo.setMinimumHeight(32)
        self.ui_radius_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.ui_radius_combo.addItem(tr("radius_sharp"), "sharp")
        self.ui_radius_combo.addItem(tr("radius_normal"), "normal")
        self.ui_radius_combo.addItem(tr("radius_rounded"), "rounded")
        r_idx = self.ui_radius_combo.findData(self.config.ui_radius_scale)
        if r_idx >= 0:
            self.ui_radius_combo.setCurrentIndex(r_idx)
        self.ui_radius_combo.currentIndexChanged.connect(self._on_appearance_control_changed)
        lbl_rad.setBuddy(self.ui_radius_combo)
        ug.addWidget(self.ui_radius_combo, 1, 1, 1, 2)

        lbl_ovop = QLabel(tr("lbl_ov_opacity", hotkey=self._overlay_hotkey_text()))
        lbl_ovop.setObjectName("fieldLabel")
        self.lbl_ov_opacity = lbl_ovop
        ug.addWidget(lbl_ovop, 2, 0)
        self.ov_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.ov_opacity_slider.setRange(65, 100)
        self.ov_opacity_slider.setValue(int(self.config.overlay_opacity))
        self.ov_opacity_slider.valueChanged.connect(self._on_overlay_opacity_slider)
        lbl_ovop.setBuddy(self.ov_opacity_slider)
        ug.addWidget(self.ov_opacity_slider, 2, 1)
        self.ov_opacity_val_label = QLabel(f"{int(self.config.overlay_opacity)}%")
        self.ov_opacity_val_label.setObjectName("valueLabel")
        self.ov_opacity_val_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.ov_opacity_val_label.setMinimumWidth(52)
        ug.addWidget(self.ov_opacity_val_label, 2, 2)

        ui_layout.addLayout(ug)
        outer.addWidget(self.ui_card)
        outer.addStretch(1)

        scroll.setWidget(tab)
        return scroll

    @Slot(str)
    def _on_language_selected(self, lang_code: str) -> None:
        self.config.ui_language = set_language(lang_code)
        self._apply_language(save=True)

    def _apply_language(self, save: bool = False) -> None:
        code = set_language(self.config.ui_language)
        self.setUpdatesEnabled(False)
        try:
            if hasattr(self, "title_bar"):
                self.title_bar.set_nav_labels(
                    [tr("nav_overlay"), tr("nav_appearance"), tr("nav_reset_audio")],
                    lang_code=code,
                )

            # Tabs (escape '&' -> '&&' so Qt never turns ampersand into Alt-mnemonic underscore)
            for idx, key in enumerate(
                ("tab_chat", "tab_soundboard", "tab_voice", "tab_audio", "tab_appearance")
            ):
                self.tabs.setTabText(idx, tr(key).replace("&", "&&"))

            # Top mic bar & hero composer
            mic_cap = self.mic_status_label.toolTip().strip()
            if self.mic_banner.objectName() == "micBarOk" and mic_cap:
                self.mic_status_label.setText(tr("mic_ready", name=mic_cap))
                self.mic_help_label.setText(tr("mic_help_ok", name=mic_cap))
            elif self.mic_banner.objectName() == "micBarWarn":
                self.mic_status_label.setText(tr("mic_missing"))
                self.mic_help_label.setText(tr("mic_help_missing"))
            self.steam_live_label.setText(
                tr("steam_waiting") if self.config.steam_watcher_enabled else tr("steam_off")
            )
            self.btn_mic_help.setText(
                tr("mic_help_hide") if self.btn_mic_help.isChecked() else tr("mic_help_show")
            )
            self.btn_refresh_audio.setText(tr("btn_refresh"))
            self.btn_setup_mic.setText(
                tr("btn_setup") if self.mic_banner.objectName() == "micBarOk" else tr("btn_install_mic")
            )
            self.text_input.setPlaceholderText(tr("hero_placeholder"))
            self.btn_speak.setText(tr("btn_speak"))
            self.btn_stop.setText(tr("btn_stop"))
            self.btn_arm_bg.setText(tr("btn_with_beat"))

            # Footer & Menu
            if not self._is_speaking:
                self.speaking_indicator.setText(tr("status_ready"))
            self.btn_footer_bg.setText(
                tr("btn_stop_beat") if self.router.bg_playing else tr("btn_beat")
            )
            self.btn_hide_tray.setText(tr("btn_to_tray"))
            self.btn_app_menu.setText(tr("btn_menu"))
            self.act_menu_overlay.setText(tr("menu_open_overlay", hotkey=self._overlay_hotkey_text()))
            self.act_menu_steam.setText(tr("menu_steam_chat"))
            self.act_menu_stop_all.setText(tr("menu_stop_all"))
            self.act_menu_theme.setText(tr("menu_appearance"))
            self.act_menu_quit.setText(tr("menu_quit"))

            # Section card titles & metas
            def _set_card(card: QFrame, tkey: str, mkey: str = "") -> None:
                if hasattr(card, "_title_lbl"):
                    card._title_lbl.setText(tr(tkey))
                if mkey and hasattr(card, "_meta_lbl"):
                    card._meta_lbl.setText(tr(mkey))

            _set_card(self.phrases_card, "card_phrases", "card_phrases_meta")
            self.btn_add_phrase.setText(tr("btn_add"))
            _set_card(self.ctrl_card, "card_steam")
            self.chk_steam.setText(tr("chk_steam"))
            self.chk_tilde.setText(tr("chk_overlay_enable"))
            self.btn_open_overlay.setText(tr("btn_open_overlay"))
            self.btn_reading_rules.setText(
                tr("rules_open") if self.btn_reading_rules.isChecked() else tr("rules_closed")
            )
            self.chk_interrupt.setText(tr("chk_interrupt"))
            self.chk_expand_slang.setText(tr("chk_slang"))
            self.chk_ignore_slash.setText(tr("chk_slash"))
            self.chk_ignore_urls.setText(tr("chk_urls"))
            _set_card(self.hist_card, "card_history", "card_history_meta")
            self.hist_empty_title.setText(tr("history_empty_title"))
            self.hist_empty_body.setText(tr("history_empty_body"))

            # Soundboard tab
            _set_card(self.sfx_top_card, "card_sfx", "card_sfx_meta")
            self.sfx_hint_lbl.setText(tr("sfx_hint", hotkey=self._overlay_hotkey_text()))
            self.chk_sfx_overlap.setText(tr("chk_sfx_overlap"))
            self.btn_stop_sfx.setText(tr("btn_reset_mic"))
            _set_card(self.sfx_slots_card, "card_sfx_slots")
            for key, w in self._sfx_slot_widgets.items():
                loaded = bool((self.config.soundboard_slots.get(key) or {}).get("path"))
                w["load"].setText(tr("btn_replace") if loaded else tr("btn_add"))
                if not loaded:
                    w["name"].setText(tr("slot_empty"))

            # Voice tab
            _set_card(self.voice_card, "card_voice")
            self.btn_clone_voice.setText(tr("btn_clone"))
            if hasattr(self, "btn_delete_all_clones"):
                self.btn_delete_all_clones.setText(tr("btn_delete_all_clones"))
            self.btn_models_dir.setText(tr("btn_folder"))
            self.btn_test_voice.setText(tr("btn_test_voice"))
            if hasattr(self, "btn_reset_fx"):
                self.btn_reset_fx.setText(tr("btn_reset"))
            _set_card(self.audio_card, "card_audio_dev")
            if hasattr(self, "chk_auto_audio"):
                self.chk_auto_audio.setText(tr("chk_auto_audio"))
                self.chk_auto_audio.setToolTip(tr("tip_auto_audio"))
                self._update_auto_audio_status_label()
            self.chk_monitor.setText(tr("chk_monitor"))

            # Beat & Window tab
            _set_card(self.bg_card, "card_bg_beat")
            if not self.router.bg_path:
                self.bg_file_label.setText(tr("bg_no_file"))
            self.btn_pick_bg.setText(tr("btn_pick_file"))
            self.btn_clear_bg.setText(tr("btn_remove"))
            self.btn_play_bg.setText(tr("btn_play_beat"))
            self.btn_stop_bg.setText(tr("btn_stop_beat_full"))
            self.chk_arm_bg.setText(tr("chk_arm_bg"))
            self.chk_bg_loop.setText(tr("chk_bg_loop"))
            self.chk_bg_duck.setText(tr("chk_bg_duck"))
            _set_card(self.lb_card, "card_window_lb", "card_window_lb_meta")
            self.btn_start_lb.setText(
                tr("btn_restart") if self.router.loopback_running else tr("btn_start")
            )
            self.btn_stop_lb.setText(tr("btn_stop"))
            self.btn_listen_mic.setText(
                tr("btn_listening_mic") if self.router.mic_preview else tr("btn_listen_mic")
            )
            self.lb_silence_hint.setText(tr("lb_silence_hint"))
            self.chk_lb_duck.setText(tr("chk_lb_duck"))
            if not self.router.bg_playing:
                self.bg_state_label.setText(tr("state_stopped"))
            else:
                self.bg_state_label.setText(tr("state_playing_mic"))
            if not self.router.loopback_running:
                self.lb_state_label.setText(tr("state_stopped"))

            # Appearance tab
            _set_card(self.theme_card, "card_theme", "card_theme_meta")
            for tid, btn in self._theme_preset_btns.items():
                btn.setText(tr(f"theme_{tid}"))
            self.btn_pick_accent.setText(tr("btn_pick_color"))
            self.btn_reset_accent.setText(tr("btn_theme_color"))
            _set_card(self.wp_card, "card_wallpaper")
            self.btn_pick_wallpaper.setText(tr("btn_pick_wallpaper"))
            self.btn_clear_wallpaper.setText(tr("btn_remove"))
            if not self._root_widget.has_wallpaper:
                self._wallpaper_name_lbl.setText(tr("wp_none"))
                self._wallpaper_thumb_lbl.setText(tr("wp_none_short"))
            self.chk_wp_overlay.setText(tr("chk_wp_overlay", hotkey=self._overlay_hotkey_text()))
            _set_card(self.ui_card, "card_ui_ov")
            self.btn_reset_appearance.setText(tr("btn_reset_appearance"))

            # Refresh localized combo boxes (appearance, audio defaults, stop hotkey, models & voices)
            if hasattr(self, "wp_fit_combo") and self.wp_fit_combo.count() >= 3:
                self.wp_fit_combo.setItemText(0, tr("wp_fit_cover"))
                self.wp_fit_combo.setItemText(1, tr("wp_fit_contain"))
                self.wp_fit_combo.setItemText(2, tr("wp_fit_center"))
            if hasattr(self, "ui_font_combo") and self.ui_font_combo.count() >= 3:
                self.ui_font_combo.setItemText(0, tr("font_compact"))
                self.ui_font_combo.setItemText(1, tr("font_normal"))
                self.ui_font_combo.setItemText(2, tr("font_large"))
            if hasattr(self, "ui_radius_combo") and self.ui_radius_combo.count() >= 3:
                self.ui_radius_combo.setItemText(0, tr("radius_sharp"))
                self.ui_radius_combo.setItemText(1, tr("radius_normal"))
                self.ui_radius_combo.setItemText(2, tr("radius_rounded"))
            if hasattr(self, "_accent_hex_lbl"):
                hex_c = self._theme_tokens.accent
                self._accent_hex_lbl.setText(
                    tr("accent_custom_tag", hex=hex_c)
                    if self.config.custom_accent
                    else tr("accent_theme_tag", hex=hex_c)
                )
            if hasattr(self, "mic_device_combo") and self.mic_device_combo.count() >= 1:
                self.mic_device_combo.setItemText(0, tr("mic_dev_auto"))
            if hasattr(self, "monitor_device_combo") and self.monitor_device_combo.count() >= 1:
                self.monitor_device_combo.setItemText(0, tr("mon_dev_default"))
            if hasattr(self, "stop_mod_combo") and self.stop_mod_combo.count() >= 1:
                self.stop_mod_combo.setItemText(0, tr("hk_off"))
            if hasattr(self, "pitch_val_label"):
                self.pitch_val_label.setText(f"{self.config.pitch_semitones:+.1f} {tr('unit_st')}")
            if hasattr(self, "gain_db_val_label"):
                self.gain_db_val_label.setText(f"{self.config.voice_gain_db:+.0f} {tr('unit_db')}")
            if hasattr(self, "engine_combo"):
                self._refresh_engine_combo_labels()
            if hasattr(self, "voice_combo"):
                self._refresh_models_ui()
            if hasattr(self, "act_tray_toggle_win"):
                self.act_tray_toggle_win.setText(tr("tray_toggle_win"))
                self.act_tray_quick.setText(
                    tr("tray_open_overlay", hotkey=self._overlay_hotkey_text())
                )
                self.act_tray_steam.setText(tr("chk_steam"))
                self.act_tray_tilde.setText(tr("chk_tilde", hotkey=self._overlay_hotkey_text()))
                self.act_tray_bg.setText(tr("tray_toggle_bg"))
                self.act_tray_stop.setText(tr("tray_stop_speech"))
                self.tray_voice_menu.setTitle(tr("tray_voice"))
                self.act_tray_quit.setText(tr("menu_quit"))
            if hasattr(self, "btn_rt_guide"):
                self.btn_rt_guide.setText(tr("rt_btn_guide"))
            if hasattr(self, "lb_wave_widget"):
                self.lb_wave_widget.update()
            if hasattr(self, "tray"):
                self._last_icon_state = ""
                self._update_visual_state()

            # Translate all registered field labels & rules summary (escape '&' for setBuddy labels)
            for lbl_widget, tr_key in self._tr_field_labels:
                txt = tr(tr_key)
                if lbl_widget.buddy() is not None:
                    txt = txt.replace("&", "&&")
                lbl_widget.setText(txt)
            self._update_rules_summary()

            if hasattr(self, "cpu_smart_combo"):
                self.cpu_smart_combo.blockSignals(True)
                self.cpu_smart_combo.setItemText(0, tr("cpu_mode_auto"))
                self.cpu_smart_combo.setItemText(1, tr("cpu_mode_reserve"))
                self.cpu_smart_combo.setItemText(2, tr("cpu_mode_eco"))
                self.cpu_smart_combo.setItemText(3, tr("cpu_mode_off"))
                self.cpu_smart_combo.setToolTip(tr("cpu_smart_tip"))
                self.cpu_smart_status_label.setToolTip(tr("cpu_smart_tip"))
                self.cpu_smart_combo.blockSignals(False)
                self._refresh_cpu_smart_label()

            # Translate engine ready status if engine is ready
            if hasattr(self, "engine_status_label") and self.engine.is_ready:
                eng_name = getattr(self.engine, "display_name", "Kokoro-RU")
                eng_dev = getattr(self.engine, "active_provider", "CPU")
                self.engine_status_label.setText(tr("engine_ready", name=eng_name, dev=eng_dev))
            elif hasattr(self, "engine_status_label") and not self._downloading_model:
                self.engine_status_label.setText(tr("status_loading"))

            # Translate default quick phrases automatically if user hasn't customized them
            if is_default_phrases_list(self.config.quick_phrases):
                target_phrases = get_default_phrases(code)
                if self.config.quick_phrases != target_phrases:
                    self.config.quick_phrases = target_phrases
                    self._rebuild_phrases_grid()

            # Overlay language & hotkey label sync
            self._sync_overlay_hotkey_ui()
            self._update_mic_banner_status()
            self.quick_overlay.apply_language(
                self.config.stop_hotkey_mod, self.config.stop_hotkey_digit
            )
        finally:
            self.setUpdatesEnabled(True)

        if save:
            self._save_timer.start()

    @Slot()
    def _on_select_theme_preset(self, theme_id: str) -> None:
        if theme_id not in THEME_PRESETS:
            return
        self.config.theme_id = theme_id
        self._apply_appearance(save=True)

    @Slot()
    def _on_pick_custom_accent(self) -> None:
        initial = QColor(self.config.custom_accent or self._theme_tokens.accent)
        col = QColorDialog.getColor(initial, self, tr("dlg_pick_accent"))
        if not col.isValid():
            return
        self.config.custom_accent = col.name().upper()
        self._apply_appearance(save=True)

    @Slot()
    def _on_reset_custom_accent(self) -> None:
        if not self.config.custom_accent:
            return
        self.config.custom_accent = ""
        self._apply_appearance(save=True)

    @Slot()
    def _on_pick_wallpaper(self) -> None:
        prev = self.config.bg_image_path
        start_dir = str(Path(prev).parent if prev and Path(prev).exists() else Path.home() / "Pictures")
        if not Path(start_dir).exists():
            start_dir = str(Path.home())
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr("dlg_pick_wallpaper"),
            start_dir,
            tr("filter_images"),
        )
        if not path:
            return
        test_img = QImage(path)
        if test_img.isNull():
            QMessageBox.warning(self, "Не удалось открыть", "Файл не распознан как изображение.")
            return
        self.config.bg_image_path = path
        self._apply_appearance(save=True)

    @Slot()
    def _on_clear_wallpaper(self) -> None:
        self.config.bg_image_path = ""
        self._apply_appearance(save=True)

    @Slot()
    def _on_wallpaper_live_slider(self) -> None:
        """Zero-lag wallpaper dim/blur update without re-evaluating Qt's global QSS."""
        if self._appearance_syncing:
            return
        self.config.bg_image_dim = int(self.wp_dim_slider.value())
        self.config.bg_image_blur = int(self.wp_blur_slider.value())
        self.wp_dim_val_label.setText(f"{self.config.bg_image_dim}%")
        self.wp_blur_val_label.setText(f"{self.config.bg_image_blur} px")
        t = self._theme_tokens
        self._root_widget.set_wallpaper(
            self.config.bg_image_path,
            fit_mode=self.config.bg_image_fit,
            dim_pct=self.config.bg_image_dim,
            blur_px=self.config.bg_image_blur,
            base_color=t.bg_canvas,
            scrim_color=t.bg_canvas,
        )
        if self.config.bg_image_in_overlay:
            self.quick_overlay.set_wallpaper_params(
                self.config.bg_image_dim,
                self.config.bg_image_blur,
            )
        self._save_timer.start()

    @Slot()
    def _on_card_opacity_slider(self) -> None:
        """Debounced glass panel opacity update so slider stays silky smooth."""
        if self._appearance_syncing:
            return
        self.config.bg_card_opacity = int(self.wp_card_opacity_slider.value())
        self.wp_card_opacity_val_label.setText(f"{self.config.bg_card_opacity}%")
        self._qss_debounce_timer.start()

    @Slot()
    def _on_overlay_opacity_slider(self) -> None:
        """Instant overlay opacity update (0.1ms, zero QSS work)."""
        if self._appearance_syncing:
            return
        self.config.overlay_opacity = int(self.ov_opacity_slider.value())
        self.ov_opacity_val_label.setText(f"{self.config.overlay_opacity}%")
        self.quick_overlay.setWindowOpacity(max(0.65, min(1.0, float(self.config.overlay_opacity) / 100.0)))
        self._save_timer.start()

    @Slot()
    def _on_appearance_control_changed(self) -> None:
        if self._appearance_syncing:
            return
        self.config.bg_image_fit = str(self.wp_fit_combo.currentData() or "cover")
        self.config.bg_image_dim = int(self.wp_dim_slider.value())
        self.config.bg_image_blur = int(self.wp_blur_slider.value())
        self.config.bg_card_opacity = int(self.wp_card_opacity_slider.value())
        self.config.bg_image_in_overlay = bool(self.chk_wp_overlay.isChecked())
        self.config.ui_font_size = int(self.ui_font_combo.currentData() or 13)
        self.config.ui_radius_scale = str(self.ui_radius_combo.currentData() or "normal")
        self.config.overlay_opacity = int(self.ov_opacity_slider.value())
        self._apply_appearance(save=True)

    @Slot()
    def _on_reset_appearance(self) -> None:
        self.config.theme_id = "cyber_violet"
        self.config.custom_accent = ""
        self.config.bg_image_path = ""
        self.config.bg_image_fit = "cover"
        self.config.bg_image_dim = 58
        self.config.bg_image_blur = 4
        self.config.bg_card_opacity = 84
        self.config.bg_image_in_overlay = False
        self.config.ui_font_size = 13
        self.config.ui_radius_scale = "normal"
        self.config.overlay_opacity = 100
        self._sync_appearance_controls()
        self._apply_appearance(save=True)

    def _sync_appearance_controls(self) -> None:
        if not hasattr(self, "wp_dim_slider"):
            return
        self._appearance_syncing = True
        try:
            idx_fit = self.wp_fit_combo.findData(self.config.bg_image_fit)
            if idx_fit >= 0:
                self.wp_fit_combo.setCurrentIndex(idx_fit)
            self.wp_dim_slider.setValue(int(self.config.bg_image_dim))
            self.wp_blur_slider.setValue(int(self.config.bg_image_blur))
            self.wp_card_opacity_slider.setValue(int(self.config.bg_card_opacity))
            self.chk_wp_overlay.setChecked(bool(self.config.bg_image_in_overlay))
            idx_fs = self.ui_font_combo.findData(int(self.config.ui_font_size))
            if idx_fs >= 0:
                self.ui_font_combo.setCurrentIndex(idx_fs)
            idx_rad = self.ui_radius_combo.findData(self.config.ui_radius_scale)
            if idx_rad >= 0:
                self.ui_radius_combo.setCurrentIndex(idx_rad)
            self.ov_opacity_slider.setValue(int(self.config.overlay_opacity))
        finally:
            self._appearance_syncing = False

    def _refresh_ui_icons_for_theme(self, t: ThemeTokens) -> None:
        sig = f"{t.text_primary}|{t.text_secondary}|{t.text_disabled}|{t.danger}|{t.ok}|{t.wave_start}|{t.wave_mid}|{t.wave_end}|{t.is_light}"
        if sig == self._last_icon_sig:
            return
        self._last_icon_sig = sig
        self._ui_icons = self._build_ui_icon_map(t)
        self.btn_speak.setIcon(self._ui_icons["sparkle"])
        self.btn_add_phrase.setIcon(self._ui_icons["plus"])
        self.btn_clone_voice.setIcon(self._ui_icons["plus"])
        if hasattr(self, "btn_delete_all_clones"):
            self.btn_delete_all_clones.setIcon(self._ui_icons["trash"])
        self.btn_models_dir.setIcon(self._ui_icons["folder"])
        self.btn_rescan_models.setIcon(self._ui_icons["refresh"])
        if hasattr(self, "btn_reset_overlay_hotkey"):
            self.btn_reset_overlay_hotkey.setIcon(self._ui_icons["refresh"])
        self.btn_test_voice.setIcon(self._ui_icons["play"])
        self.btn_play_bg.setIcon(self._ui_icons["play"])
        self.btn_stop_bg.setIcon(self._ui_icons["stop"])
        self.btn_refresh_windows.setIcon(self._ui_icons["refresh"])
        self.btn_stop_lb.setIcon(self._ui_icons["stop"])
        self.btn_start_lb.setIcon(
            self._ui_icons["refresh_white"] if self.router.loopback_running else self._ui_icons["play_white"]
        )
        self.btn_listen_mic.setIcon(
            self._ui_icons["headphones_ok"] if self.router.mic_preview else self._ui_icons["headphones"]
        )
        self.btn_footer_bg.setIcon(
            self._ui_icons["stop"] if self.router.bg_playing else self._ui_icons["play"]
        )
        if hasattr(self, "btn_pick_wallpaper"):
            self.btn_pick_wallpaper.setIcon(make_ui_icon("folder", "#FFFFFF", t.text_disabled))
        for w in self._sfx_slot_widgets.values():
            w["play"].setIcon(self._ui_icons["play"])
            w["rename"].setIcon(self._ui_icons["edit"])
            w["clear"].setIcon(self._ui_icons["close"])
        if hasattr(self, "title_bar"):
            self.title_bar.apply_theme(t)

    def _apply_appearance(self, save: bool = True) -> None:
        t = resolve_theme_tokens(
            self.config.theme_id,
            self.config.custom_accent,
            self.config.ui_font_size,
            self.config.ui_radius_scale,
        )
        prev_t = self._theme_tokens
        self._theme_tokens = t
        set_active_tokens(t)

        self.setUpdatesEnabled(False)
        try:
            has_wp = self._root_widget.set_wallpaper(
                self.config.bg_image_path,
                fit_mode=self.config.bg_image_fit,
                dim_pct=self.config.bg_image_dim,
                blur_px=self.config.bg_image_blur,
                base_color=t.bg_canvas,
                scrim_color=t.bg_canvas,
            )

            arrow_color = "#475569" if t.is_light else "#94A3B8"
            arrow_png = ensure_combo_arrow_png(arrow_color)
            new_qss = build_main_stylesheet(
                t,
                arrow_png_path=arrow_png,
                has_wallpaper=has_wp,
                card_opacity=self.config.bg_card_opacity,
            )
            app = QApplication.instance()
            if app is not None and int(self.config.ui_font_size) != getattr(self, "_last_font_size", 13):
                self._last_font_size = int(self.config.ui_font_size)
                apply_smooth_app_font(app, pixel_size=self._last_font_size)
            if app is not None and new_qss != self._last_main_qss:
                self._last_main_qss = new_qss
                app.setStyleSheet(new_qss)

            self._refresh_ui_icons_for_theme(t)

            if self.isVisible():
                apply_win11_window_chrome(
                    int(self.winId()), is_light=t.is_light, border_hex=t.border_default
                )

            # Update dynamic appearance tab preview controls
            if hasattr(self, "wp_dim_val_label"):
                self.wp_dim_val_label.setText(f"{int(self.config.bg_image_dim)}%")
                self.wp_blur_val_label.setText(f"{int(self.config.bg_image_blur)} px")
                self.wp_card_opacity_val_label.setText(f"{int(self.config.bg_card_opacity)}%")
                self.ov_opacity_val_label.setText(f"{int(self.config.overlay_opacity)}%")

                for tid, btn in self._theme_preset_btns.items():
                    obj = "themePresetBtnActive" if tid == self.config.theme_id else "themePresetBtn"
                    if btn.objectName() != obj:
                        btn.setObjectName(obj)
                        btn.style().unpolish(btn)
                        btn.style().polish(btn)

                self._accent_swatch_lbl.setStyleSheet(
                    f"background-color: {t.accent}; border: 1px solid {t.border_strong}; "
                    f"border-radius: {t.radius_sm}px;"
                )
                self._accent_hex_lbl.setText(
                    tr("accent_custom_tag", hex=t.accent)
                    if self.config.custom_accent
                    else tr("accent_theme_tag", hex=t.accent)
                )
                self.btn_reset_accent.setEnabled(bool(self.config.custom_accent))

                wp_path = (self.config.bg_image_path or "").strip()
                if has_wp and wp_path:
                    p = Path(wp_path)
                    self._wallpaper_name_lbl.setText(p.name)
                    self._wallpaper_name_lbl.setToolTip(str(p))
                    self._wallpaper_name_lbl.setStyleSheet(f"color: {t.text_primary}; font-weight: 600;")
                    if getattr(self, "_last_thumb_path", "") != wp_path:
                        self._last_thumb_path = wp_path
                        thumb_img = QImage(wp_path)
                        if not thumb_img.isNull():
                            pix = QPixmap.fromImage(
                                thumb_img.scaled(
                                    62,
                                    36,
                                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                    Qt.TransformationMode.SmoothTransformation,
                                )
                            )
                            self._wallpaper_thumb_lbl.setPixmap(pix)
                            self._wallpaper_thumb_lbl.setText("")
                    self._wallpaper_thumb_lbl.setStyleSheet(
                        f"background-color: {t.bg_input}; border: 1px solid {t.accent}; "
                        f"border-radius: {t.radius_sm}px;"
                    )
                    self.btn_clear_wallpaper.setEnabled(True)
                else:
                    self._last_thumb_path = ""
                    self._wallpaper_thumb_lbl.setPixmap(QPixmap())
                    self._wallpaper_thumb_lbl.setText(tr("wp_none_short"))
                    self._wallpaper_thumb_lbl.setStyleSheet(
                        f"background-color: {t.bg_input}; border: 1px dashed {t.border_default}; "
                        f"border-radius: {t.radius_sm}px; color: {t.text_muted}; font-size: 11px;"
                    )
                    self._wallpaper_name_lbl.setText(tr("wp_none"))
                    self._wallpaper_name_lbl.setToolTip("")
                    self._wallpaper_name_lbl.setStyleSheet(f"color: {t.text_muted};")
                    self.btn_clear_wallpaper.setEnabled(False)

                for ctrl in (
                    self.wp_fit_combo,
                    self.wp_dim_slider,
                    self.wp_blur_slider,
                    self.wp_card_opacity_slider,
                    self.chk_wp_overlay,
                ):
                    ctrl.setEnabled(has_wp)

            # Refresh theme-dependent inline labels only when palette changed
            if prev_t != t or not hasattr(self, "_theme_initialized"):
                self._theme_initialized = True
                if hasattr(self, "bg_file_label"):
                    self.bg_file_label.setStyleSheet(
                        f"background-color: {t.bg_input}; border: 1px solid {t.border_default}; "
                        f"border-radius: {t.radius_md}px; padding: 7px 12px; color: {t.text_primary};"
                    )
                for key, w in self._sfx_slot_widgets.items():
                    info = self.config.soundboard_slots.get(key)
                    loaded = bool((info or {}).get("path"))
                    w["name"].setStyleSheet(
                        f"color: {t.text_primary}; font-weight: 600;"
                        if loaded
                        else f"color: {t.text_muted}; font-weight: 500;"
                    )
                if hasattr(self, "engine_status_label"):
                    is_ready = bool(self.engine.is_ready)
                    self.engine_status_label.setStyleSheet(status_text_style("secondary", t))
                    self.engine_dot.setStyleSheet(status_dot_style("ok" if is_ready else "muted", t))
                if hasattr(self, "speaking_indicator"):
                    self.speaking_indicator.setStyleSheet(
                        status_text_style("speaking" if self._is_speaking else "ok", t)
                    )
                if hasattr(self, "mic_dot"):
                    mic_ok = self.mic_banner.objectName() == "micBarOk"
                    self.mic_dot.setStyleSheet(status_dot_style("ok" if mic_ok else "warn", t))

            if hasattr(self, "footer_eq_widget"):
                self.footer_eq_widget.update()
            if hasattr(self, "lb_wave_widget"):
                self.lb_wave_widget.update()
            if hasattr(self, "lb_mini_eq"):
                self.lb_mini_eq.update()
        finally:
            self.setUpdatesEnabled(True)

        # Sync tilde overlay theme lazily when hidden so theme switching in main window feels instant!
        def _sync_ov() -> None:
            self.quick_overlay.apply_theme(
                self._theme_tokens,
                arrow_png_path=ensure_combo_arrow_png("#475569" if self._theme_tokens.is_light else "#94A3B8"),
                wallpaper_path=self.config.bg_image_path,
                wallpaper_image=self._root_widget.source_image if self.config.bg_image_in_overlay else None,
                fit_mode=self.config.bg_image_fit,
                dim_pct=self.config.bg_image_dim,
                blur_px=self.config.bg_image_blur,
                card_opacity=self.config.bg_card_opacity,
                overlay_opacity=self.config.overlay_opacity,
                show_wallpaper=bool(self.config.bg_image_in_overlay),
            )

        if self.quick_overlay.isVisible():
            _sync_ov()
        else:
            QTimer.singleShot(60, _sync_ov)

        if save:
            self._save_timer.start()

    # =========================================================================
    # System Tray & Signals
    # =========================================================================

    def _setup_tray(self) -> None:
        self.tray = QSystemTrayIcon(self._icons["active"], self)
        self.tray.setToolTip(tr("tray_tip_active", app=APP_NAME))
        menu = QMenu()

        self.act_tray_toggle_win = QAction(tr("tray_toggle_win"), self)
        self.act_tray_toggle_win.triggered.connect(self._toggle_window_visibility)
        menu.addAction(self.act_tray_toggle_win)

        self.act_tray_quick = QAction(
            tr("tray_open_overlay", hotkey=self._overlay_hotkey_text()), self
        )
        self.act_tray_quick.triggered.connect(lambda: self.quick_overlay.popup_centered(0))
        menu.addAction(self.act_tray_quick)

        menu.addSeparator()

        self.act_tray_steam = QAction(tr("chk_steam"), self)
        self.act_tray_steam.setCheckable(True)
        self.act_tray_steam.setChecked(self.config.steam_watcher_enabled)
        self.act_tray_steam.toggled.connect(self._on_tray_steam_toggled)
        menu.addAction(self.act_tray_steam)

        self.act_tray_tilde = QAction(
            tr("chk_tilde", hotkey=self._overlay_hotkey_text()), self
        )
        self.act_tray_tilde.setCheckable(True)
        self.act_tray_tilde.setChecked(self.config.tilde_overlay_enabled)
        self.act_tray_tilde.toggled.connect(lambda on: self.chk_tilde.setChecked(on))
        menu.addAction(self.act_tray_tilde)

        self.act_tray_bg = QAction(tr("tray_toggle_bg"), self)
        self.act_tray_bg.triggered.connect(self._toggle_bg_playback)
        menu.addAction(self.act_tray_bg)

        self.act_tray_stop = QAction(tr("tray_stop_speech"), self)
        self.act_tray_stop.triggered.connect(self._on_stop_clicked)
        menu.addAction(self.act_tray_stop)

        self.tray_voice_menu = menu.addMenu(tr("tray_voice"))
        self._tray_voice_group = QActionGroup(self)
        self._tray_voice_actions: dict[str, QAction] = {}

        menu.addSeparator()

        self.act_tray_quit = QAction(tr("menu_quit"), self)
        self.act_tray_quit.triggered.connect(self._quit_app)
        menu.addAction(self.act_tray_quit)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _connect_signals(self) -> None:
        self.signals.engine_status.connect(self._on_engine_status)
        self.signals.steam_message.connect(self._on_steam_message)
        self.signals.steam_buffer.connect(self._on_steam_buffer)
        self.signals.quick_hotkey.connect(self.quick_overlay.popup_centered)
        self.signals.overlay_key.connect(self.quick_overlay.handle_hook_key)
        self.signals.overlay_hotkey_captured.connect(self._on_overlay_hotkey_captured)
        self.signals.stop_all_hotkey.connect(self._stop_all_mic_audio)
        self.signals.speech_state.connect(self._on_speech_state)
        self.signals.model_missing_prompt.connect(self._on_model_missing_prompt)
        self.signals.runtime_banner_update.connect(self._on_runtime_banner_update)
        self.signals.log_entry.connect(self._append_log)
        self.signals.sfx_preloaded.connect(self._on_sfx_preloaded)
        self.signals.loopback_error.connect(self._on_loopback_error)
        self.signals.model_download_done.connect(self._on_model_download_done)
        self.signals.audio_devices_refreshed.connect(self._audio_ui_refresh_timer.start)
        self.signals.win_capture_ready.connect(self._on_win_capture_ready)
        self.signals.loopback_windows_ready.connect(self._apply_loopback_windows)
        self.signals.bg_audio_loaded.connect(self._on_bg_audio_loaded)
        self.router.set_devices_changed_callback(
            lambda: self.signals.audio_devices_refreshed.emit()
        )

    @Slot(bool)
    def _on_overlay_capture_changed(self, active: bool) -> None:
        if hasattr(self, "watcher"):
            self.watcher.set_overlay_capture(active)

    # =========================================================================
    # Soundboard (1-9) Controls
    # =========================================================================

    def _restore_saved_soundboard(self) -> None:
        self._refresh_soundboard_ui()

        def _preload_all() -> None:
            for key, info in list(self.config.soundboard_slots.items()):
                path = (info or {}).get("path", "")
                if path and Path(path).exists():
                    try:
                        _, dur = self.router.preload_sfx(path)
                        self.signals.sfx_preloaded.emit(key, dur)
                    except Exception:
                        pass

        threading.Thread(target=_preload_all, daemon=True).start()

    @Slot(str, float)
    def _on_sfx_preloaded(self, slot_key: str, dur: float) -> None:
        self._sfx_durations[slot_key] = dur
        w = self._sfx_slot_widgets.get(slot_key)
        if w:
            w["dur"].setText(f"{dur:.1f}с")

    def _refresh_soundboard_ui(self) -> None:
        for key in [str(i) for i in range(1, 10)]:
            w = self._sfx_slot_widgets.get(key)
            if not w:
                continue
            info = self.config.soundboard_slots.get(key)
            path = (info or {}).get("path", "")
            loaded = bool(path and Path(path).exists())
            card = w["card"]
            if loaded:
                name = (info or {}).get("name") or Path(path).stem
                short = name if len(name) <= 20 else name[:19] + "…"
                w["name"].setText(short)
                w["name"].setToolTip(f"{name}\n{path}")
                w["name"].setStyleSheet(f"color: {self._theme_tokens.text_primary}; font-weight: 600;")
                dur = self._sfx_durations.get(key)
                w["dur"].setText(f"{dur:.1f}с" if dur is not None else "")
                card.setObjectName("sfxCardActive" if key in self._active_sfx_slots else "sfxCardLoaded")
                w["play"].setEnabled(True)
                w["load"].setText(tr("btn_replace"))
                w["rename"].setEnabled(True)
                w["clear"].setEnabled(True)
            else:
                w["name"].setText(tr("slot_empty"))
                w["name"].setToolTip("Нажмите «Добавить», чтобы назначить звук")
                w["name"].setStyleSheet(f"color: {self._theme_tokens.text_muted}; font-weight: 500;")
                w["dur"].setText("")
                card.setObjectName("sfxCard")
                w["play"].setEnabled(False)
                w["load"].setText(tr("btn_add"))
                w["rename"].setEnabled(False)
                w["clear"].setEnabled(False)
            card.style().unpolish(card)
            card.style().polish(card)
        self.quick_overlay.sync_soundboard(self.config.soundboard_slots)
        self.quick_overlay.set_active_sound_slots(self._active_sfx_slots)

    def _set_active_sfx_slots(self, active_keys: set[str]) -> None:
        self._active_sfx_slots = set(active_keys)
        for key, w in self._sfx_slot_widgets.items():
            info = self.config.soundboard_slots.get(key)
            loaded = bool((info or {}).get("path") and Path((info or {}).get("path", "")).exists())
            if loaded and key in self._active_sfx_slots:
                target = "sfxCardActive"
            elif loaded:
                target = "sfxCardLoaded"
            else:
                target = "sfxCard"
            card = w["card"]
            if card.objectName() != target:
                card.setObjectName(target)
                card.style().unpolish(card)
                card.style().polish(card)
        self.quick_overlay.set_active_sound_slots(self._active_sfx_slots)

    def _flash_soundboard_card(self, slot_key: str) -> None:
        if self.config.soundboard_overlap:
            new_active = set(self._active_sfx_slots) | {slot_key}
        else:
            new_active = {slot_key}
        self._set_active_sfx_slots(new_active)

    def _on_pick_sfx_slot(self, slot_key: str) -> None:
        prev = (self.config.soundboard_slots.get(slot_key) or {}).get("path", "")
        start_dir = str(Path(prev).parent if prev and Path(prev).exists() else Path.home())
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr("dlg_slot_pick_title", key=slot_key),
            start_dir,
            tr("filter_audio"),
        )
        if not path:
            return
        try:
            old_path = (self.config.soundboard_slots.get(slot_key) or {}).get("path", "")
            if old_path and old_path != path:
                self.router.evict_sfx(old_path)
            _, dur = self.router.preload_sfx(path)
            self.config.soundboard_slots[slot_key] = {
                "path": path,
                "name": Path(path).stem,
            }
            self._sfx_durations[slot_key] = dur
            self.config.save()
            self._refresh_soundboard_ui()
        except Exception as exc:
            QMessageBox.warning(self, tr("status_error_prefix"), f"{exc}")

    def _on_rename_sfx_slot(self, slot_key: str) -> None:
        info = self.config.soundboard_slots.get(slot_key)
        if not info or not info.get("path"):
            return
        new_name, ok = QInputDialog.getText(
            self,
            tr("dlg_slot_name_title", key=slot_key),
            tr("dlg_slot_name_prompt"),
            text=info.get("name") or Path(info["path"]).stem,
        )
        if ok and new_name.strip():
            info["name"] = new_name.strip()
            self.config.save()
            self._refresh_soundboard_ui()

    def _on_clear_sfx_slot(self, slot_key: str) -> None:
        if slot_key in self.config.soundboard_slots:
            old_path = (self.config.soundboard_slots.get(slot_key) or {}).get("path", "")
            del self.config.soundboard_slots[slot_key]
            self._sfx_durations.pop(slot_key, None)
            if old_path:
                self.router.evict_sfx(old_path)
            self.config.save()
            self._refresh_soundboard_ui()

    def _play_sfx_slot(self, slot_key: str, from_overlay: bool = False) -> None:
        info = self.config.soundboard_slots.get(slot_key)
        path = (info or {}).get("path", "")
        if not path or not Path(path).exists():
            if from_overlay:
                self.quick_overlay.set_status(
                    False, tr("ov_slot_empty_msg", key=slot_key)
                )
            return
        name = (info or {}).get("name") or Path(path).stem
        self._sync_router_settings()
        overlap = self.config.soundboard_overlap

        self._sfx_started_at = time.monotonic()
        if self.router.is_sfx_cached(path):
            try:
                _, dur = self.router.play_sfx(path, overlap=overlap)
                if slot_key not in self._sfx_durations:
                    self._on_sfx_preloaded(slot_key, dur)
            except Exception as exc:
                print(f"[Soundboard] Play error on slot {slot_key}: {exc}")
        else:
            def _trigger() -> None:
                try:
                    _, dur = self.router.play_sfx(path, overlap=overlap)
                    self.signals.sfx_preloaded.emit(slot_key, dur)
                except Exception as exc:
                    print(f"[Soundboard] Play error on slot {slot_key}: {exc}")

            threading.Thread(target=_trigger, daemon=True).start()
        self._flash_soundboard_card(slot_key)
        self._update_stop_availability()
        ts = datetime.now().strftime("%H:%M:%S")
        self.quick_overlay.add_chat_line(f"[{ts}] ► [{slot_key}] {name}")
        self.quick_overlay.set_status(True, f"► [{slot_key}] {name}")
        if from_overlay:
            self.quick_overlay.flash_sound_slot(slot_key, auto_dismiss=True)

    @Slot()
    def _stop_all_mic_audio(self) -> None:
        """Immediately silence EVERYTHING going into ZhanulMicro: TTS voice, queue, soundboard SFX, and bg beat."""
        with self._gen_lock:
            self._utterance_gen += 1
            self._drain_queue()
        self.router.stop_all()
        self._set_active_sfx_slots(set())
        self._sync_bg_buttons(force=True)
        self._sync_loopback_ui(force=True)
        self.signals.speech_state.emit(False, tr("status_mic_muted"))

    # =========================================================================
    # Per-Window Audio Broadcast (WASAPI Process Loopback)
    # =========================================================================

    def _sync_active_timers(self) -> None:
        win_vis = self.isVisible() and not self.isMinimized()
        ov_vis = hasattr(self, "quick_overlay") and self.quick_overlay.isVisible()
        any_vis = win_vis or ov_vis

        if hasattr(self, "_eq_timer"):
            if any_vis:
                if not self._eq_timer.isActive():
                    self._eq_timer.start()
            else:
                if self._eq_timer.isActive():
                    self._eq_timer.stop()
                self.router.set_meter_enabled(False)

        if hasattr(self, "_bg_ui_timer"):
            if any_vis:
                if not self._bg_ui_timer.isActive():
                    self._bg_ui_timer.start()
                    self._on_periodic_ui_sync()
            elif self._bg_ui_timer.isActive():
                self._bg_ui_timer.stop()

        if hasattr(self, "_cpu_ui_timer"):
            want_cpu = (
                win_vis
                and hasattr(self, "tabs")
                and self.tabs.currentIndex() == 2
                and self.config.compute_device == "cpu"
            )
            if want_cpu:
                if not self._cpu_ui_timer.isActive():
                    self._cpu_ui_timer.start()
                    self._refresh_cpu_smart_label()
            elif self._cpu_ui_timer.isActive():
                self._cpu_ui_timer.stop()

    @Slot(int)
    def _on_tab_changed(self, idx: int) -> None:
        if idx == 3 and not self.router.loopback_running:
            self._refresh_loopback_windows()
        self._sync_active_timers()

    @Slot(int)
    def _on_overlay_opened_over_hwnd(self, hwnd: int) -> None:
        self._prewarm_after_idle(min_idle_sec=15.0, warm_monitor=True)
        if not self.router.loopback_running:
            self._refresh_loopback_windows(prefer_hwnd=hwnd)
        self._sync_loopback_ui(force=True)
        if self._mic_fix_mode == "reset_auto":
            self.quick_overlay.set_status(
                False, tr("ov_mic_wrong_out", current=self.config.mic_device)
            )

    @Slot(int, str)
    def _on_overlay_loopback_toggle(self, pid: int, label: str) -> None:
        if self.router.loopback_running:
            self._stop_loopback_now()
            self.quick_overlay.set_status(False, tr("status_lb_stopped"))
            return
        if pid <= 0:
            self.quick_overlay.set_status(False, tr("status_lb_no_window"))
            self._refresh_loopback_windows(auto_start="overlay")
            return
        idx = self.lb_window_combo.findData(pid)
        if idx >= 0:
            self.lb_window_combo.setCurrentIndex(idx)
        self._sync_router_settings()
        try:
            self.router.start_loopback(
                pid,
                label=label,
                on_error=lambda msg: self.signals.loopback_error.emit(msg),
            )
            self._sync_loopback_ui(force=True)
            short = label if len(label) <= 28 else label[:27] + "…"
            self.quick_overlay.set_status(True, tr("status_lb_live", name=short))
        except Exception as exc:
            self.quick_overlay.set_status(False, tr("status_lb_err", err=exc))
            self._sync_loopback_ui(force=True)

    @Slot(bool)
    def _on_overlay_listen_toggled(self, checked: bool) -> None:
        if hasattr(self, "btn_listen_mic") and self.btn_listen_mic.isChecked() != checked:
            self.btn_listen_mic.setChecked(checked)
        else:
            self._on_listen_mic_toggled(checked)

    @Slot()
    def _refresh_loopback_windows(
        self,
        prefer_pid: int = 0,
        prefer_hwnd: int = 0,
        auto_start: str = "",
    ) -> None:
        """Scan desktop audio windows on a background thread so opening overlay (`) never stalls UI."""
        if not hasattr(self, "lb_window_combo"):
            return
        if auto_start:
            self._lb_pending_autostart = auto_start
        if not self._lb_scan_lock.acquire(blocking=False):
            return

        def _scan() -> None:
            try:
                pid_pref = prefer_pid
                if not pid_pref and prefer_hwnd:
                    pid_pref = get_root_pid_for_hwnd(prefer_hwnd)
                windows = list_capturable_windows()
                items = [(w.label, w.root_pid) for w in windows]
                self.signals.loopback_windows_ready.emit(items, int(pid_pref or 0))
            except Exception as exc:
                print(f"[LoopbackScan] Error: {exc}")
            finally:
                self._lb_scan_lock.release()

        threading.Thread(target=_scan, daemon=True).start()

    @Slot(list, int)
    def _apply_loopback_windows(self, items: list, prefer_pid: int = 0) -> None:
        if not hasattr(self, "lb_window_combo"):
            return
        prev_pid = prefer_pid or int(self.lb_window_combo.currentData() or 0)
        self.lb_window_combo.blockSignals(True)
        self.lb_window_combo.clear()
        if not items:
            self.lb_window_combo.addItem(tr("status_lb_no_windows_list"), 0)
        else:
            for lbl, rpid in items:
                self.lb_window_combo.addItem(lbl, rpid)
            if prev_pid:
                idx = self.lb_window_combo.findData(prev_pid)
                if idx >= 0:
                    self.lb_window_combo.setCurrentIndex(idx)
        self.lb_window_combo.blockSignals(False)
        selected = int(self.lb_window_combo.currentData() or 0)
        self.quick_overlay.sync_loopback_windows(items, selected_pid=selected)
        pending = self._lb_pending_autostart
        if pending:
            self._lb_pending_autostart = ""
            if not self.router.loopback_running:
                if selected > 0:
                    lbl = self.lb_window_combo.currentText().lstrip("● ").strip()
                    if pending == "overlay":
                        self._on_overlay_loopback_toggle(selected, lbl)
                    elif pending == "main":
                        self._start_loopback_now()
                elif pending == "overlay":
                    self.quick_overlay.set_status(False, tr("status_lb_no_window"))
                elif pending == "main":
                    self.lb_state_label.setText(tr("ov_no_windows"))
                    self.lb_state_label.setStyleSheet(status_text_style("warn"))

    @Slot()
    def _start_loopback_now(self) -> None:
        pid = int(self.lb_window_combo.currentData() or 0)
        if pid <= 0:
            self.lb_state_label.setText(tr("ov_no_windows"))
            self.lb_state_label.setStyleSheet(status_text_style("warn"))
            self._refresh_loopback_windows(auto_start="main")
            return
        label = self.lb_window_combo.currentText().lstrip("● ").strip()
        self._sync_router_settings()
        try:
            self.router.start_loopback(
                pid,
                label=label,
                on_error=lambda msg: self.signals.loopback_error.emit(msg),
            )
            self._sync_loopback_ui(force=True)
        except Exception as exc:
            self.lb_state_label.setText(f"{tr('status_error_prefix')}: {exc}")
            self.lb_state_label.setStyleSheet(status_text_style("danger"))
            self._sync_loopback_ui(force=True)

    @Slot()
    def _stop_loopback_now(self) -> None:
        self.router.stop_loopback()
        self._sync_loopback_ui(force=True)

    @Slot(bool)
    def _on_listen_mic_toggled(self, checked: bool) -> None:
        self.router.set_mic_preview(checked)
        self.btn_listen_mic.setText(tr("btn_listening_mic") if checked else tr("btn_listen_mic"))
        self.btn_listen_mic.setIcon(
            self._ui_icons["headphones_ok"] if checked else self._ui_icons["headphones"]
        )
        self._sync_loopback_ui(force=True)

    def _on_eq_tick(self) -> None:
        win_vis = self.isVisible() and not self.isMinimized()
        ov_vis = self.quick_overlay.isVisible()
        self.router.set_meter_enabled(win_vis or ov_vis)
        if not win_vis and not ov_vis:
            return
        bands, peak_db, active = self.router.get_meter_snapshot()
        if win_vis:
            if hasattr(self, "footer_eq_widget"):
                self.footer_eq_widget.update_spectrum(bands, peak_db, active)
            if self.tabs.currentIndex() == 3:
                if hasattr(self, "lb_mini_eq"):
                    self.lb_mini_eq.update_spectrum(bands, peak_db, active)
                if hasattr(self, "lb_wave_widget"):
                    self.lb_wave_widget.update_audio(bands, peak_db, active)
        if ov_vis:
            if hasattr(self.quick_overlay, "ov_eq_widget"):
                self.quick_overlay.ov_eq_widget.update_spectrum(bands, peak_db, active)
            if hasattr(self.quick_overlay, "wave_widget"):
                self.quick_overlay.wave_widget.update_audio(bands, peak_db, active)

        if hasattr(self, "lb_silence_hint"):
            now = time.monotonic()
            if self.router.loopback_running:
                if active:
                    self._lb_last_audio_at = now
                    if self.lb_silence_hint.isVisible():
                        self.lb_silence_hint.setVisible(False)
                else:
                    ref_t = max(self._lb_started_at, self._lb_last_audio_at)
                    should_show = ref_t > 0.0 and (now - ref_t) >= 3.0
                    if self.lb_silence_hint.isVisible() != should_show:
                        self.lb_silence_hint.setVisible(should_show)
            elif self.lb_silence_hint.isVisible():
                self.lb_silence_hint.setVisible(False)

    @Slot(str)
    def _on_loopback_error(self, msg: str) -> None:
        self.router.stop_loopback()
        self._sync_loopback_ui(force=True)
        self.lb_state_label.setText(msg)
        self.lb_state_label.setStyleSheet(status_text_style("warn"))

    def _sync_loopback_ui(self, force: bool = False) -> None:
        if not hasattr(self, "btn_stop_lb"):
            return
        running = self.router.loopback_running
        if not force and running == self._last_lb_running:
            return
        prev_running = self._last_lb_running
        self._last_lb_running = running
        if running and not prev_running:
            self._lb_started_at = time.monotonic()
            self._lb_last_audio_at = 0.0
        elif not running:
            self._lb_started_at = 0.0
            self._lb_last_audio_at = 0.0
            if hasattr(self, "lb_silence_hint"):
                self.lb_silence_hint.setVisible(False)
        self.btn_stop_lb.setEnabled(running)
        self.btn_start_lb.setText(tr("btn_restart") if running else tr("btn_start"))
        self.btn_start_lb.setIcon(
            self._ui_icons["refresh_white"] if running else self._ui_icons["play_white"]
        )
        if running:
            lbl = self.router.loopback_label
            short = lbl if len(lbl) <= 30 else lbl[:29] + "…"
            self.lb_state_label.setText(tr("status_lb_live_short", name=short))
            self.lb_state_label.setStyleSheet(status_text_style("ok"))
        else:
            self.lb_state_label.setText(tr("state_stopped"))
            self.lb_state_label.setStyleSheet(status_text_style("muted"))
        cap = getattr(self.router, "_lb_capturer", None)
        active_pid = int(cap.target_pid) if (running and cap is not None) else 0
        self.quick_overlay.sync_loopback_state(
            running=running,
            active_pid=active_pid,
            active_label=self.router.loopback_label if running else "",
            mic_preview=self.router.mic_preview,
        )

    # =========================================================================
    # Background Audio / Beat Controls
    # =========================================================================

    def _restore_saved_bg_audio(self) -> None:
        path = (self.config.bg_audio_path or "").strip()
        if path and Path(path).exists():
            name = Path(path).name
            self.bg_file_label.setText(f"{name}  (загрузка…)")
            self.bg_file_label.setToolTip(f"{name}\n{path}")

            def _load_bg() -> None:
                try:
                    loaded_name, dur = self.router.load_bg_audio(path)
                    self.signals.bg_audio_loaded.emit(path, loaded_name, float(dur))
                except Exception:
                    self.signals.bg_audio_loaded.emit(path, "", -1.0)

            threading.Thread(target=_load_bg, daemon=True).start()

    @Slot(str, str, float)
    def _on_bg_audio_loaded(self, path: str, name: str, dur: float) -> None:
        if path != (self.config.bg_audio_path or "").strip():
            return
        if dur >= 0.0 and name:
            self.bg_file_label.setText(f"{name}  ({dur:.1f} {tr('unit_sec')})")
            self.bg_file_label.setToolTip(f"{name}\n{path}")
        else:
            self.bg_file_label.setText(tr("bg_no_file"))
            self.bg_file_label.setToolTip("")

    @Slot()
    def _on_pick_bg_audio(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr("dlg_pick_bg_audio"),
            str(Path(self.config.bg_audio_path).parent if self.config.bg_audio_path else Path.home()),
            tr("filter_audio"),
        )
        if not path:
            return
        try:
            name, dur = self.router.load_bg_audio(path)
            self.config.bg_audio_path = path
            self.config.save()
            self.bg_file_label.setText(f"{name}  ({dur:.1f} {tr('unit_sec')})")
            self.bg_file_label.setToolTip(f"{name}\n{path}")
            self.bg_state_label.setText(tr("status_bg_ready"))
        except Exception as exc:
            QMessageBox.warning(self, tr("status_error_prefix"), f"{exc}")

    @Slot()
    def _on_clear_bg_audio(self) -> None:
        self.router.clear_bg_audio()
        self.config.bg_audio_path = ""
        self.config.save()
        self.bg_file_label.setText(tr("bg_no_file"))
        self.bg_file_label.setToolTip("")
        self._set_arm_bg(False)
        self._sync_bg_buttons()

    @Slot(bool)
    def _set_arm_bg(self, armed: bool) -> None:
        if armed and not self.router.bg_path:
            self._arm_bg_next_message = False
            self.btn_arm_bg.blockSignals(True)
            self.btn_arm_bg.setChecked(False)
            self.btn_arm_bg.blockSignals(False)
            self.chk_arm_bg.blockSignals(True)
            self.chk_arm_bg.setChecked(False)
            self.chk_arm_bg.blockSignals(False)
            self.tabs.setCurrentIndex(3)
            self._on_pick_bg_audio()
            if not self.router.bg_path:
                return
            armed = True

        self._arm_bg_next_message = armed
        for widget in (self.btn_arm_bg, self.chk_arm_bg):
            widget.blockSignals(True)
            widget.setChecked(armed)
            widget.blockSignals(False)
        self.quick_overlay.sync_state(
            self.config.voice,
            self.config.monitor_enabled,
            self.config.overlay_auto_hide,
            bg_playing=self.router.bg_playing,
            arm_bg=self._arm_bg_next_message,
        )

    @Slot()
    def _start_bg_now(self) -> None:
        if not self.router.bg_path:
            self._on_pick_bg_audio()
            if not self.router.bg_path:
                return
        self._sync_router_settings()
        self.router.start_bg(restart=True)
        self._sync_bg_buttons()

    @Slot()
    def _stop_bg_now(self) -> None:
        self.router.stop_bg()
        self._sync_bg_buttons()

    @Slot()
    def _toggle_bg_playback(self) -> None:
        if self.router.bg_playing:
            self._stop_bg_now()
        else:
            self._start_bg_now()

    @Slot(bool)
    def _toggle_mic_help(self, expanded: bool) -> None:
        self.setUpdatesEnabled(False)
        try:
            self.mic_help_label.setVisible(expanded)
            self.btn_mic_help.setText(tr("mic_help_hide") if expanded else tr("mic_help_show"))
        finally:
            self.setUpdatesEnabled(True)

    @Slot(bool)
    def _toggle_reading_rules(self, expanded: bool) -> None:
        self.setUpdatesEnabled(False)
        try:
            self.reading_rules_panel.setVisible(expanded)
            self.btn_reading_rules.setText(tr("rules_open") if expanded else tr("rules_closed"))
        finally:
            self.setUpdatesEnabled(True)

    def _update_rules_summary(self) -> None:
        if not hasattr(self, "rules_summary_label"):
            return
        parts = [tr("rule_interrupt") if self.config.interrupt_previous else tr("rule_queue")]
        if self.config.expand_slang:
            parts.append(tr("rule_slang"))
        if self.config.ignore_slash_commands:
            parts.append(tr("rule_no_slash"))
        if self.config.ignore_urls:
            parts.append(tr("rule_no_urls"))
        self.rules_summary_label.setText(" · ".join(parts))

    def _on_periodic_ui_sync(self) -> None:
        self._sync_bg_buttons()
        self._sync_loopback_ui()
        self._update_stop_availability()
        if (
            self._active_sfx_slots
            and not self.router.sfx_playing
            and (time.monotonic() - self._sfx_started_at) >= 0.6
        ):
            self._set_active_sfx_slots(set())

    def _update_stop_availability(self) -> None:
        if not hasattr(self, "btn_stop"):
            return
        active = (
            self._is_speaking
            or self._is_playing
            or not self._speech_queue.empty()
            or not self._playback_queue.empty()
            or self.router.sfx_playing
        )
        if self.btn_stop.isEnabled() != active:
            self.btn_stop.setEnabled(active)

    def _sync_bg_buttons(self, force: bool = False) -> None:
        playing = self.router.bg_playing
        if not force and playing == self._last_bg_playing:
            return
        self._last_bg_playing = playing
        self.btn_footer_bg.setText(tr("btn_stop_beat") if playing else tr("btn_beat"))
        self.btn_footer_bg.setIcon(self._ui_icons["stop"] if playing else self._ui_icons["play"])
        self.btn_stop_bg.setEnabled(playing)
        self.bg_state_label.setText(tr("state_playing_mic") if playing else tr("state_stopped"))
        self.bg_state_label.setStyleSheet(status_text_style("ok" if playing else "muted"))
        self.quick_overlay.sync_state(
            self.config.voice,
            self.config.monitor_enabled,
            self.config.overlay_auto_hide,
            bg_playing=playing,
            arm_bg=self._arm_bg_next_message,
        )

    # =========================================================================
    # Quick Phrases
    # =========================================================================

    def _rebuild_phrases_grid(self) -> None:
        while self.phrases_grid.count():
            item = self.phrases_grid.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        cols = 5
        for idx, phrase in enumerate(self.config.quick_phrases):
            btn = ElidedButton(phrase)
            btn.setObjectName("phraseBtn")
            btn.setMinimumHeight(36)
            btn.setMinimumWidth(0)
            btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            btn.setToolTip(f"{phrase} (клик — сказать, ПКМ — удалить)")
            btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            btn.clicked.connect(
                lambda checked=False, p=phrase: self.enqueue_speech(p, source="Фраза")
            )
            btn.customContextMenuRequested.connect(
                lambda pos, p=phrase, b=btn: self._phrase_context_menu(p, b, pos)
            )
            self.phrases_grid.addWidget(btn, idx // cols, idx % cols)

    def _phrase_context_menu(self, phrase: str, btn: QPushButton, pos) -> None:
        menu = QMenu(self)
        act_del = menu.addAction(tr("menu_delete_phrase", phrase=phrase))
        if menu.exec(btn.mapToGlobal(pos)) == act_del:
            if phrase in self.config.quick_phrases:
                self.config.quick_phrases.remove(phrase)
                self.config.save()
                self._rebuild_phrases_grid()

    @Slot()
    def _on_add_phrase(self) -> None:
        text, ok = QInputDialog.getText(
            self, tr("dlg_new_phrase_title"), tr("dlg_new_phrase_prompt")
        )
        if ok and text.strip():
            self.config.quick_phrases.append(text.strip())
            self.config.save()
            self._rebuild_phrases_grid()

    # =========================================================================
    # Audio & Models Management
    # =========================================================================

    @Slot(str, str)
    def _on_win_capture_ready(self, console_cap: str, comm_cap: str) -> None:
        self._cached_win_capture = (console_cap, comm_cap)
        self._update_mic_banner_status()
        self._update_auto_audio_status_label()

    def _update_auto_audio_status_label(self) -> None:
        if not hasattr(self, "auto_audio_status_label"):
            return
        on = bool(self.config.auto_audio_routing)
        self.auto_audio_status_label.setVisible(on)
        if not on:
            return
        active_mic, active_hp = self.router.get_active_auto_devices()
        _ok, play_dev, _cap_name = self._cached_vmic_status
        mic_lbl = active_mic or (play_dev.name if play_dev else tr("mic_dev_auto"))
        hp_lbl = active_hp or getattr(self.router, "_default_spk_name", "") or tr("mon_dev_default")
        self.auto_audio_status_label.setText(tr("auto_audio_live", mic=mic_lbl, hp=hp_lbl))

    @Slot(bool)
    def _on_auto_audio_toggled(self, checked: bool) -> None:
        on = bool(checked)
        self.config.auto_audio_routing = on
        if on:
            self.config.mic_device = ""
            self.config.monitor_device = ""
            if hasattr(self, "mic_device_combo"):
                self.mic_device_combo.blockSignals(True)
                self.mic_device_combo.setCurrentIndex(0)
                self.mic_device_combo.blockSignals(False)
            if hasattr(self, "monitor_device_combo"):
                self.monitor_device_combo.blockSignals(True)
                self.monitor_device_combo.setCurrentIndex(0)
                self.monitor_device_combo.blockSignals(False)
            threading.Thread(
                target=lambda: (
                    ensure_virtual_mic_default_capture(),
                    self.signals.audio_devices_refreshed.emit(),
                ),
                name="AutoAudioEnforce",
                daemon=True,
            ).start()
        self._sync_router_settings()
        self._update_mic_banner_status()
        self._update_auto_audio_status_label()
        self._save_timer.start()

    def _update_mic_banner_status(self) -> None:
        if not hasattr(self, "mic_banner"):
            return
        installed, playback_dev, capture_name = self._cached_vmic_status
        console_cap, comm_cap = self._cached_win_capture
        t = self._theme_tokens
        sig = (
            bool(installed),
            playback_dev.name if playback_dev else "",
            capture_name or "",
            (self.config.mic_device or "").strip(),
            console_cap,
            comm_cap,
            self.btn_mic_help.isChecked(),
            get_language(),
            t.accent,
            t.is_light,
        )
        if sig == self._last_mic_banner_sig:
            return
        self._last_mic_banner_sig = sig

        prev_banner_obj = self.mic_banner.objectName()
        prev_setup_obj = self.btn_setup_mic.objectName()
        prev_fix_obj = self.btn_fix_mic_route.objectName()

        if installed and playback_dev and capture_name:
            cfg_mic = (self.config.mic_device or "").strip()
            expected_out = playback_dev.name.strip().lower()
            expected_cap = capture_name.strip().lower()
            self.btn_setup_mic.setObjectName("")
            self.btn_setup_mic.setText(tr("btn_setup"))
            self.btn_mic_help.setVisible(True)
            self.mic_help_label.setText(tr("mic_help_ok", name=capture_name))
            self.mic_help_label.setVisible(self.btn_mic_help.isChecked())

            bad_win = ""
            if comm_cap and comm_cap.strip().lower() != expected_cap:
                bad_win = comm_cap.strip()
            elif console_cap and console_cap.strip().lower() != expected_cap:
                bad_win = console_cap.strip()

            if cfg_mic and cfg_mic.lower() != expected_out:
                self.mic_banner.setObjectName("micBarWarn")
                self.mic_dot.setStyleSheet(status_dot_style("warn"))
                msg = tr("mic_wrong_out", current=cfg_mic, expected=capture_name)
                self.mic_status_label.setText(msg)
                self.mic_status_label.setToolTip(msg)
                self._mic_fix_mode = "reset_auto"
                self.btn_fix_mic_route.setText(tr("btn_fix_mic_auto"))
                self.btn_fix_mic_route.setVisible(True)
            elif bad_win:
                self.mic_banner.setObjectName("micBarWarn")
                self.mic_dot.setStyleSheet(status_dot_style("warn"))
                msg = tr("mic_win_comm_warn", name=bad_win, expected=capture_name)
                self.mic_status_label.setText(msg)
                self.mic_status_label.setToolTip(msg)
                self._mic_fix_mode = "win_sound"
                self.btn_fix_mic_route.setText(tr("btn_fix_mic_win_auto"))
                self.btn_fix_mic_route.setVisible(True)
            else:
                self.mic_banner.setObjectName("micBarOk")
                self.mic_dot.setStyleSheet(status_dot_style("ok"))
                self.mic_status_label.setText(tr("mic_ready", name=capture_name))
                self.mic_status_label.setToolTip(capture_name)
                self._mic_fix_mode = ""
                self.btn_fix_mic_route.setVisible(False)
        else:
            self.mic_banner.setObjectName("micBarWarn")
            self.mic_dot.setStyleSheet(status_dot_style("warn"))
            self.mic_status_label.setText(tr("mic_missing"))
            self.mic_status_label.setToolTip("")
            self.mic_help_label.setText(tr("mic_help_missing"))
            self.btn_mic_help.setVisible(False)
            self.mic_help_label.setVisible(True)
            self.btn_setup_mic.setObjectName("warnBtn")
            self.btn_setup_mic.setText(tr("btn_install_mic"))
            self._mic_fix_mode = ""
            self.btn_fix_mic_route.setVisible(False)

        for widget, prev_obj in (
            (self.mic_banner, prev_banner_obj),
            (self.btn_setup_mic, prev_setup_obj),
            (self.btn_fix_mic_route, prev_fix_obj),
        ):
            if widget.objectName() != prev_obj:
                widget.style().unpolish(widget)
                widget.style().polish(widget)

    @Slot()
    def _on_fix_mic_route_clicked(self) -> None:
        if self._mic_fix_mode == "reset_auto":
            self.mic_device_combo.setCurrentIndex(0)
        elif self._mic_fix_mode == "win_sound":
            def _fix() -> None:
                ok, _ = ensure_virtual_mic_default_capture()
                if ok:
                    self.signals.audio_devices_refreshed.emit()
                else:
                    try:
                        subprocess.Popen(["control.exe", "mmsys.cpl,,1"])
                    except Exception:
                        pass

            threading.Thread(target=_fix, name="FixWinMicRoute", daemon=True).start()

    def _refresh_audio_ui(self) -> None:
        outputs = list_output_devices()
        self._cached_vmic_status = detect_virtual_mic_status()

        def _query_win_capture() -> None:
            try:
                c_name, comm_name = get_windows_default_capture_names()
                self.signals.win_capture_ready.emit(str(c_name or ""), str(comm_name or ""))
            except Exception:
                pass

        threading.Thread(target=_query_win_capture, daemon=True).start()

        self.mic_device_combo.blockSignals(True)
        self.monitor_device_combo.blockSignals(True)
        self.mic_device_combo.clear()
        self.monitor_device_combo.clear()

        self.mic_device_combo.addItem(tr("mic_dev_auto"), "")
        self.monitor_device_combo.addItem(tr("mon_dev_default"), "")

        for d in outputs:
            label = f"{d.name} [{d.hostapi_name}]"
            self.mic_device_combo.addItem(label, d.name)
            self.monitor_device_combo.addItem(label, d.name)

        mic_idx = self.mic_device_combo.findData(self.config.mic_device)
        if mic_idx >= 0:
            self.mic_device_combo.setCurrentIndex(mic_idx)

        mon_idx = self.monitor_device_combo.findData(self.config.monitor_device)
        if mon_idx >= 0:
            self.monitor_device_combo.setCurrentIndex(mon_idx)

        self.mic_device_combo.blockSignals(False)
        self.monitor_device_combo.blockSignals(False)
        self._update_mic_banner_status()
        self._update_auto_audio_status_label()

    @Slot()
    def _on_refresh_audio_clicked(self) -> None:
        # Safely re-scan PortAudio inside AudioRouter._mixer_loop between stream close/reopen
        self.router.force_device_refresh(
            on_done=lambda: self.signals.audio_devices_refreshed.emit()
        )

    @Slot()
    def _run_kokoromicro_setup(self) -> None:
        bat = APP_DIR / "setup_zhanulmicro.bat"
        if not bat.exists():
            bat = BASE_DIR / "setup_zhanulmicro.bat"
        if not bat.exists():
            QMessageBox.warning(self, "Ошибка", f"Не найден файл {bat}")
            return
        try:
            subprocess.Popen(["cmd.exe", "/c", str(bat)], cwd=str(bat.parent))
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка запуска", str(exc))

    def _active_engine(self):
        if self.config.engine_id == "piper_onnx":
            return self.piper_engine
        if self.config.engine_id == "pocket_tts":
            return self.pocket_engine
        if self.config.engine_id == "qwen3_tts_06b":
            return self.qwen_06b_engine
        if self.config.engine_id == "qwen3_tts":
            return self.qwen_engine
        return self.kokoro_engine

    @Slot()
    def _on_add_cloned_voice(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr("dlg_clone_pick_title"),
            str(Path.home()),
            tr("filter_clone_audio"),
        )
        if not path:
            return
        src = Path(path)
        name, ok = QInputDialog.getText(
            self,
            tr("dlg_clone_name_title"),
            tr("dlg_clone_name_prompt"),
            text=src.stem,
        )
        if not ok or not name.strip():
            return
        try:
            if src.suffix.lower() == ".safetensors":
                import shutil

                POCKET_CLONED_DIR.mkdir(parents=True, exist_ok=True)
                dst = POCKET_CLONED_DIR / f"{name.strip()}.safetensors"
                if src.resolve() != dst.resolve():
                    shutil.copy2(src, dst)
                dur_info = ""
            else:
                dst, dur = PocketRuEngine.save_cloned_voice_sample(
                    src, voice_name=name.strip(), trim_silence=True, dst_dir=POCKET_CLONED_DIR
                )
                dur_info = f" ({dur:.1f} {tr('unit_sec')}, 24 kHz)"

            if self.config.engine_id not in ("pocket_tts", "qwen3_tts_06b", "qwen3_tts"):
                p_idx = self.engine_combo.findData("pocket_tts")
                if p_idx >= 0:
                    self.engine_combo.setCurrentIndex(p_idx)
            self._refresh_models_ui()
            v_key = f"clone:{dst.stem}"
            v_idx = self.voice_combo.findData(v_key)
            if v_idx >= 0:
                self.voice_combo.setCurrentIndex(v_idx)
            QMessageBox.information(
                self,
                tr("dlg_clone_saved_title"),
                tr("dlg_clone_saved_body", name=dst.stem, dur=dur_info, path=POCKET_CLONED_DIR),
            )
        except Exception as exc:
            QMessageBox.warning(self, tr("status_error_prefix"), f"{exc}")

    @Slot()
    def _on_delete_all_clones(self) -> None:
        files = PocketRuEngine.list_all_cloned_voice_files()
        if not files:
            info = QMessageBox(self)
            info.setIcon(QMessageBox.Icon.Information)
            info.setWindowTitle(tr("btn_delete_all_clones"))
            info.setText(tr("dlg_no_clones"))
            style_dialog_chrome(info)
            info.exec()
            return

        msg = QMessageBox(self)
        msg.setIcon(QMessageBox.Icon.Warning)
        msg.setWindowTitle(tr("btn_delete_all_clones"))
        msg.setText(tr("dlg_del_clones_q", count=len(files)))
        preview_names = ", ".join(f.stem for f in files[:6])
        if len(files) > 6:
            preview_names += tr("dlg_del_clones_more", count=len(files) - 6)
        msg.setInformativeText(tr("dlg_del_clones_info", names=preview_names))
        btn_del = msg.addButton(tr("btn_delete_all"), QMessageBox.ButtonRole.DestructiveRole)
        btn_cancel = msg.addButton(tr("btn_cancel"), QMessageBox.ButtonRole.RejectRole)
        msg.setDefaultButton(btn_cancel)
        msg.setEscapeButton(btn_cancel)
        style_dialog_chrome(msg)
        msg.exec()
        if msg.clickedButton() != btn_del:
            return

        removed = PocketRuEngine.delete_all_cloned_voices()
        self.pocket_engine.clear_voice_cache()
        self._clear_fx_phrase_cache()
        self.qwen_06b_engine.clear_voice_cache()
        self.qwen_engine.clear_voice_cache()
        self._refresh_models_ui()
        self.signals.speech_state.emit(False, tr("status_deleted_clones", count=removed))

    @Slot()
    def _open_models_folder(self) -> None:
        VOICE_MODELS_ROOT.mkdir(parents=True, exist_ok=True)
        PIPER_MODELS_DIR.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(VOICE_MODELS_ROOT))
        except Exception:
            pass

    @Slot()
    def _reset_voice_fx(self) -> None:
        self.speed_slider.setValue(100)
        self.pitch_slider.setValue(0)
        self.bright_slider.setValue(0)
        self.temp_slider.setValue(50)
        self.gain_db_slider.setValue(0)

    def _refresh_engine_combo_labels(self) -> None:
        self.engine_combo.blockSignals(True)
        for i in range(self.engine_combo.count()):
            eid = str(self.engine_combo.itemData(i) or "")
            spec = MODEL_BY_ID.get(eid)
            if spec is not None:
                self.engine_combo.setItemText(i, format_model_label(spec, is_model_installed(eid)))
        idx = self.engine_combo.findData(self.config.engine_id)
        if idx >= 0:
            self.engine_combo.setCurrentIndex(idx)
        self.engine_combo.blockSignals(False)

    def _prompt_and_download_model(self, engine_id: str) -> bool:
        """Show a dark localized prompt to download an official HuggingFace model into VoiceModels/."""
        if self._downloading_model:
            return False
        spec = MODEL_BY_ID.get(engine_id)
        if spec is None:
            return False

        msg = QMessageBox(self)
        msg.setIcon(QMessageBox.Icon.Question)
        msg.setWindowTitle(tr("dlg_download_title", name=spec.short_name))
        msg.setText(tr("dlg_download_text", label=format_model_label(spec, installed=True)))
        msg.setInformativeText(
            tr(
                "dlg_download_info",
                size=spec.approx_size,
                url=spec.official_url,
                path=spec.target_dir,
            )
        )
        btn_dl = msg.addButton(tr("btn_download"), QMessageBox.ButtonRole.AcceptRole)
        btn_cancel = msg.addButton(tr("btn_cancel"), QMessageBox.ButtonRole.RejectRole)
        msg.setDefaultButton(btn_dl)
        msg.setEscapeButton(btn_cancel)
        style_dialog_chrome(msg)
        msg.exec()
        if msg.clickedButton() != btn_dl:
            return False

        self._downloading_model = True
        self.engine_combo.setEnabled(False)
        self.signals.engine_status.emit(
            tr("status_model_downloading", name=spec.short_name, size=spec.approx_size), False
        )

        def _dl_worker() -> None:
            try:
                download_official_model(
                    engine_id,
                    progress_cb=lambda m: self.signals.engine_status.emit(m, False),
                )
                self.signals.model_download_done.emit(engine_id, True, "")
            except Exception as exc:
                self.signals.model_download_done.emit(engine_id, False, str(exc))

        threading.Thread(target=_dl_worker, daemon=True).start()
        return True

    @Slot(bool, int, str, str, str)
    def _on_runtime_banner_update(
        self, visible: bool, pct: int, text: str, kind: str, action: str
    ) -> None:
        self.runtime_banner.setVisible(visible)
        if not visible:
            return
        self._rt_action_mode = action
        self.rt_status_label.setText(text)
        self.rt_dot.setStyleSheet(status_dot_style("ok" if kind == "ok" else ("warn" if kind == "warn" else "speaking")))
        if pct < 0:
            self.rt_progress.setVisible(True)
            self.rt_progress.setRange(0, 0)  # smooth indeterminate animation
        elif pct >= 100:
            self.rt_progress.setRange(0, 100)
            self.rt_progress.setValue(100)
            self.rt_progress.setVisible(False)
        else:
            self.rt_progress.setVisible(True)
            self.rt_progress.setRange(0, 100)
            self.rt_progress.setValue(max(0, min(100, pct)))

        if action == "cancel_cuda":
            self.btn_rt_guide.setText(tr("rt_btn_guide"))
            self.btn_rt_guide.setVisible(True)
            self.btn_rt_action.setText(tr("rt_btn_keep_cpu"))
            self.btn_rt_action.setObjectName("ghostBtn")
            self.btn_rt_action.setVisible(True)
        elif action == "cuda_err":
            self.btn_rt_guide.setText(tr("rt_btn_guide"))
            self.btn_rt_guide.setVisible(True)
            self.btn_rt_action.setText(tr("rt_btn_hide"))
            self.btn_rt_action.setObjectName("ghostBtn")
            self.btn_rt_action.setVisible(True)
        elif action == "restart":
            self.btn_rt_guide.setVisible(False)
            self.btn_rt_action.setText(tr("rt_btn_restart_gpu"))
            self.btn_rt_action.setObjectName("primaryBtn")
            self.btn_rt_action.setVisible(True)
        elif action == "hide":
            self.btn_rt_guide.setVisible(False)
            self.btn_rt_action.setText(tr("rt_btn_hide"))
            self.btn_rt_action.setObjectName("ghostBtn")
            self.btn_rt_action.setVisible(True)
        else:
            self.btn_rt_guide.setVisible(False)
            self.btn_rt_action.setVisible(False)
        self.btn_rt_action.style().unpolish(self.btn_rt_action)
        self.btn_rt_action.style().polish(self.btn_rt_action)

    @Slot()
    def _on_runtime_banner_action(self) -> None:
        mode = self._rt_action_mode
        if mode == "cancel_cuda":
            self._cuda_cancel_event.set()
            self.signals.runtime_banner_update.emit(
                True, 100, tr("rt_cuda_cancelled"), "warn", "hide"
            )
            QTimer.singleShot(3500, lambda: self.runtime_banner.setVisible(False))
        elif mode == "restart":
            self._restart_application()
        elif mode in ("hide", "cuda_err"):
            self.runtime_banner.setVisible(False)

    def _build_gpu_manual_commands(self) -> str:
        py_ver = f"{sys.version_info.major}.{sys.version_info.minor}"
        if getattr(sys, "frozen", False):
            target = str(CUDA_RUNTIME_DIR)
            return (
                f"# 1. PyTorch CUDA 12.8 -> {target}\n"
                f'pip install --target "{target}" --python-version {py_ver} --only-binary=:all: '
                f"torch torchaudio --index-url https://download.pytorch.org/whl/cu128\n\n"
                f"# 2. ONNX Runtime GPU + NVIDIA cuDNN / cuBLAS\n"
                f'pip install --target "{target}" --python-version {py_ver} --only-binary=:all: '
                f"onnxruntime-gpu nvidia-cublas-cu12 nvidia-cuda-nvrtc-cu12 nvidia-cudnn-cu12\n\n"
                f"# 3. Mark CUDA runtime ready\n"
                f'echo {{"py":"{py_ver}"}} > "{target}\\.cuda_ready.json"'
            )
        py_exe = str(Path(sys.executable))
        return (
            "# 1. PyTorch CUDA 12.8\n"
            f'"{py_exe}" -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu128\n\n'
            "# 2. ONNX Runtime GPU + NVIDIA cuDNN / cuBLAS\n"
            f'"{py_exe}" -m pip install onnxruntime-gpu nvidia-cublas-cu12 nvidia-cuda-nvrtc-cu12 nvidia-cudnn-cu12'
        )

    @Slot()
    def _show_gpu_manual_guide(self) -> None:
        """Open a dark Cyber Violet dialog with direct links, proxy/mirror tips & copyable commands."""
        is_ru = get_language() == "ru"
        py_ver = f"{sys.version_info.major}.{sys.version_info.minor}"
        cmds = self._build_gpu_manual_commands()
        target_hint = str(CUDA_RUNTIME_DIR) if getattr(sys, "frozen", False) else str(Path(sys.executable).parent.parent)
        t = self._theme_tokens

        if is_ru:
            html = f"""
            <style>
              body {{ color: {t.text_primary}; font-size: 13px; line-height: 1.5; }}
              h3 {{ color: {t.accent}; margin: 12px 0 6px 0; }}
              a {{ color: #38BDF8; text-decoration: none; }}
              code, pre {{ background: rgba(255,255,255,0.06); padding: 2px 5px; border-radius: 4px; font-family: Consolas, monospace; font-size: 12px; }}
              pre {{ padding: 10px; white-space: pre-wrap; border: 1px solid {t.border_default}; }}
              ul {{ margin: 4px 0 8px 18px; padding: 0; }}
              li {{ margin-bottom: 4px; }}
            </style>
            <p>Если автоматическое скачивание не сработало (например, в вашей стране или сети заблокированы серверы PyTorch, NVIDIA или GitHub), вы можете установить компоненты NVIDIA GPU вручную через <b>VPN, прокси, зеркало PyPI</b> или <b>офлайн `.whl` файлы</b>.</p>

            <h3>1. Официальные ссылки</h3>
            <ul>
              <li><b>Драйвер видеокарты NVIDIA:</b> <a href="https://www.nvidia.com/drivers">https://www.nvidia.com/drivers</a></li>
              <li><b>Архив колёс PyTorch CUDA 12.8:</b> <a href="https://download.pytorch.org/whl/cu128">https://download.pytorch.org/whl/cu128</a></li>
              <li><b>Конструктор команд PyTorch:</b> <a href="https://pytorch.org/get-started/locally/">https://pytorch.org/get-started/locally/</a></li>
              <li><b>ONNX Runtime GPU (PyPI):</b> <a href="https://pypi.org/project/onnxruntime-gpu/">https://pypi.org/project/onnxruntime-gpu/</a></li>
              <li><b>Установщик uv (GitHub):</b> <a href="https://github.com/astral-sh/uv/releases/latest">https://github.com/astral-sh/uv/releases/latest</a></li>
            </ul>

            <h3>2. Команды для ручной установки (Python {py_ver})</h3>
            <p>Папка назначения: <code>{target_hint}</code></p>
            <pre>{cmds}</pre>

            <h3>3. Если сайты заблокированы (VPN / Прокси / Зеркала / Офлайн)</h3>
            <ul>
              <li><b>Через локальный VPN / прокси (v2ray / Nekoray / Clash):</b> добавьте к командам флаг <code>--proxy http://127.0.0.1:10808</code> (подставьте ваш порт прокси).</li>
              <li><b>Через альтернативное зеркало PyPI (например, Tsinghua / Aliyun):</b> добавьте <code>-i https://pypi.tuna.tsinghua.edu.cn/simple</code> для <code>onnxruntime-gpu</code> и <code>nvidia-*</code>.</li>
              <li><b>Офлайн-установка из скачанных `.whl`:</b> скачайте <code>torch</code>, <code>torchaudio</code>, <code>onnxruntime_gpu</code>, <code>nvidia_cudnn_cu12</code>, <code>nvidia_cublas_cu12</code>, <code>nvidia_cuda_nvrtc_cu12</code> для Python {py_ver} (win_amd64) в одну папку (например <code>C:\\wheels</code>) и выполните:<br>
              <code>pip install --no-index --find-links="C:\\wheels" torch torchaudio onnxruntime-gpu nvidia-cublas-cu12 nvidia-cuda-nvrtc-cu12 nvidia-cudnn-cu12</code></li>
            </ul>
            <p>После установки просто <b>перезапустите ZhanulVoice</b> — программа сама обнаружит установленный GPU CUDA и повторно ничего скачивать не будет.</p>
            """
        else:
            html = f"""
            <style>
              body {{ color: {t.text_primary}; font-size: 13px; line-height: 1.5; }}
              h3 {{ color: {t.accent}; margin: 12px 0 6px 0; }}
              a {{ color: #38BDF8; text-decoration: none; }}
              code, pre {{ background: rgba(255,255,255,0.06); padding: 2px 5px; border-radius: 4px; font-family: Consolas, monospace; font-size: 12px; }}
              pre {{ padding: 10px; white-space: pre-wrap; border: 1px solid {t.border_default}; }}
              ul {{ margin: 4px 0 8px 18px; padding: 0; }}
              li {{ margin-bottom: 4px; }}
            </style>
            <p>If automatic download fails (for example, PyTorch, NVIDIA, or GitHub servers are blocked in your region or network), you can install NVIDIA GPU acceleration manually via <b>VPN, proxy, PyPI mirror</b>, or <b>offline `.whl` files</b>.</p>

            <h3>1. Official Links</h3>
            <ul>
              <li><b>NVIDIA GPU Driver:</b> <a href="https://www.nvidia.com/drivers">https://www.nvidia.com/drivers</a></li>
              <li><b>PyTorch CUDA 12.8 Wheels:</b> <a href="https://download.pytorch.org/whl/cu128">https://download.pytorch.org/whl/cu128</a></li>
              <li><b>PyTorch Install Selector:</b> <a href="https://pytorch.org/get-started/locally/">https://pytorch.org/get-started/locally/</a></li>
              <li><b>ONNX Runtime GPU (PyPI):</b> <a href="https://pypi.org/project/onnxruntime-gpu/">https://pypi.org/project/onnxruntime-gpu/</a></li>
              <li><b>uv Package Manager (GitHub):</b> <a href="https://github.com/astral-sh/uv/releases/latest">https://github.com/astral-sh/uv/releases/latest</a></li>
            </ul>

            <h3>2. Manual Install Commands (Python {py_ver})</h3>
            <p>Destination folder: <code>{target_hint}</code></p>
            <pre>{cmds}</pre>

            <h3>3. Bypassing Regional / Network Blocks (Proxy, Mirrors, Offline)</h3>
            <ul>
              <li><b>Via local VPN / proxy (v2ray / Nekoray / Clash):</b> append <code>--proxy http://127.0.0.1:10808</code> (replace with your local proxy port).</li>
              <li><b>Via PyPI mirror (e.g. Tsinghua / Aliyun):</b> append <code>-i https://pypi.tuna.tsinghua.edu.cn/simple</code> for <code>onnxruntime-gpu</code> and <code>nvidia-*</code>.</li>
              <li><b>Offline `.whl` install:</b> download <code>torch</code>, <code>torchaudio</code>, <code>onnxruntime_gpu</code>, <code>nvidia_cudnn_cu12</code>, <code>nvidia_cublas_cu12</code>, <code>nvidia_cuda_nvrtc_cu12</code> for Python {py_ver} (win_amd64) into a folder (e.g. <code>C:\\wheels</code>) and run:<br>
              <code>pip install --no-index --find-links="C:\\wheels" torch torchaudio onnxruntime-gpu nvidia-cublas-cu12 nvidia-cuda-nvrtc-cu12 nvidia-cudnn-cu12</code></li>
            </ul>
            <p>Once installed, simply <b>restart ZhanulVoice</b> — it will detect your CUDA libraries automatically and never download them again.</p>
            """

        dlg = QDialog(self)
        dlg.setWindowTitle(tr("gpu_guide_title"))
        dlg.resize(650, 520)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(12)

        browser = QTextBrowser(dlg)
        browser.setOpenExternalLinks(True)
        browser.setHtml(html)
        browser.setStyleSheet(
            f"QTextBrowser {{ background: {t.bg_input}; border: 1px solid {t.border_default}; "
            f"border-radius: {t.radius_md}px; padding: 10px; color: {t.text_primary}; }}"
        )
        lay.addWidget(browser, 1)

        btn_row = QHBoxLayout()
        btn_copy = QPushButton(tr("gpu_guide_copy"))
        btn_copy.setObjectName("primaryBtn")
        btn_copy.setMinimumHeight(34)

        def _copy() -> None:
            QApplication.clipboard().setText(cmds)
            btn_copy.setText(tr("gpu_guide_copied"))
            QTimer.singleShot(2000, lambda: btn_copy.setText(tr("gpu_guide_copy")))

        btn_copy.clicked.connect(_copy)
        btn_row.addWidget(btn_copy)
        btn_row.addStretch(1)

        btn_close = QPushButton(tr("gpu_guide_close"))
        btn_close.setObjectName("ghostBtn")
        btn_close.setMinimumHeight(34)
        btn_close.clicked.connect(dlg.accept)
        btn_row.addWidget(btn_close)
        lay.addLayout(btn_row)

        style_dialog_chrome(dlg)
        dlg.exec()

    def _show_gpu_missing_dialog(self) -> None:
        """Notify user that GPU CUDA download has started and offer the Manual Setup Guide."""
        msg = QMessageBox(self)
        msg.setIcon(QMessageBox.Icon.Information)
        msg.setWindowTitle(tr("gpu_missing_title"))
        msg.setText(tr("gpu_missing_text"))
        msg.setInformativeText(tr("gpu_missing_info"))
        btn_guide = msg.addButton(tr("gpu_btn_get_guide"), QMessageBox.ButtonRole.AcceptRole)
        btn_ok = msg.addButton(tr("gpu_btn_ok"), QMessageBox.ButtonRole.RejectRole)
        msg.setDefaultButton(btn_guide)
        msg.setEscapeButton(btn_ok)
        style_dialog_chrome(msg)
        msg.exec()
        if msg.clickedButton() == btn_guide:
            self._show_gpu_manual_guide()

    def _start_cuda_install_thread(self, gpu_name: str, *, wait_for_model: bool = False) -> None:
        """Start background NVIDIA CUDA installation in the inline banner (idempotent)."""
        if self._cuda_installing or self._shutdown:
            return
        self._cuda_installing = True
        self._cuda_cancel_event.clear()

        def _worker() -> None:
            try:
                if wait_for_model:
                    while self._downloading_model and not self._shutdown:
                        time.sleep(0.5)
                    if self._shutdown:
                        return

                base_msg = tr("rt_cuda_downloading", gpu=gpu_name)
                self.signals.runtime_banner_update.emit(True, 3, base_msg, "busy", "cancel_cuda")

                def _prog(pct: int, detail: str) -> None:
                    if self._shutdown or self._cuda_cancel_event.is_set():
                        return
                    txt = f"{base_msg}  ({pct}% · {detail})" if detail else f"{base_msg}  ({pct}%)"
                    self.signals.runtime_banner_update.emit(True, pct, txt, "busy", "cancel_cuda")

                changed = install_cuda_runtime(_prog, self._cuda_cancel_event)
                if changed and not self._shutdown:
                    self.signals.runtime_banner_update.emit(
                        True, 100, tr("rt_cuda_done"), "ok", "restart"
                    )
                elif not self._shutdown:
                    self.signals.runtime_banner_update.emit(False, 100, "", "ok", "none")
            except Exception as exc:
                if str(exc) != "CANCELLED" and not self._shutdown:
                    print(f"[CudaAutoSetup] {exc}")
                    self.signals.runtime_banner_update.emit(
                        True, 100, tr("rt_cuda_err"), "warn", "cuda_err"
                    )
            finally:
                self._cuda_installing = False

        threading.Thread(target=_worker, daemon=True).start()

    def _restart_application(self) -> None:
        """Cleanly spawn a fresh instance of ZhanulVoice and quit the current one."""
        try:
            self.config.save()
        except Exception:
            pass
        if getattr(sys, "frozen", False):
            cmd = [sys.executable, *[a for a in sys.argv[1:] if a != "--restarted"], "--restarted"]
        else:
            cmd = [sys.executable, "-X", "utf8", "-m", "app.main", "--restarted"]
        self._force_quit = True
        self._quit_app()
        try:
            subprocess.Popen(cmd, cwd=str(BASE_DIR))
        except Exception:
            pass

    def _start_inline_model_download(self, engine_id: str) -> None:
        """Download a TTS model seamlessly inside the main window banner (no modal setup wizard)."""
        if self._downloading_model or is_model_installed(engine_id):
            return
        spec = MODEL_BY_ID.get(engine_id)
        if spec is None:
            return
        self._downloading_model = True
        self.engine_combo.setEnabled(False)
        headline = tr("rt_model_downloading", name=spec.short_name, size=spec.approx_size)
        self.signals.engine_status.emit(
            tr("status_model_downloading", name=spec.short_name, size=spec.approx_size), False
        )
        self.signals.runtime_banner_update.emit(True, -1, headline, "busy", "none")

        def _dl_worker() -> None:
            try:
                download_official_model(
                    engine_id,
                    progress_cb=lambda m: (
                        self.signals.engine_status.emit(m, False),
                        self.signals.runtime_banner_update.emit(True, -1, m, "busy", "none"),
                    ),
                )
                self.signals.model_download_done.emit(engine_id, True, "")
            except Exception as exc:
                self.signals.model_download_done.emit(engine_id, False, str(exc))

        threading.Thread(target=_dl_worker, daemon=True).start()

    def _check_nvidia_cuda_bg(self) -> None:
        """Check if NVIDIA GPU is present & CUDA runtime is missing — never downloads twice!"""
        if self._cuda_checked or self._shutdown:
            return
        self._cuda_checked = True
        try:
            # 1. Instant local check: if CUDA is ALREADY installed (in .venv or .cuda_runtime), skip!
            status = inspect_cuda_status()
            if status.get("ready"):
                return

            # 2. Check whether this PC actually has an NVIDIA GPU
            gpu_name = detect_nvidia_gpu()
            if not gpu_name or self._shutdown:
                return

            # 3. Start inline background CUDA installation after any active model download finishes
            self._start_cuda_install_thread(gpu_name, wait_for_model=True)
        except Exception as exc:
            print(f"[CudaAutoSetup] {exc}")

    @Slot(str)
    def _on_model_missing_prompt(self, engine_id: str) -> None:
        if is_model_installed(engine_id) or self._downloading_model:
            return
        self._start_inline_model_download(engine_id)

    @Slot()
    def _on_engine_switched(self) -> None:
        prev_id = self.config.engine_id
        new_id = str(self.engine_combo.currentData() or "kokoro_ru")
        if new_id == prev_id:
            return
        if self._downloading_model:
            self._refresh_engine_combo_labels()
            return

        if not is_model_installed(new_id):
            if not self._prompt_and_download_model(new_id):
                self._refresh_engine_combo_labels()
            return

        self._commit_engine_switch(prev_id, new_id)

    @Slot(str, bool, str)
    def _on_model_download_done(self, engine_id: str, ok: bool, err: str) -> None:
        self._downloading_model = False
        self.engine_combo.setEnabled(True)
        if ok:
            prev_id = self.config.engine_id
            self._commit_engine_switch(prev_id, engine_id)
            self._refresh_engine_combo_labels()
            spec = MODEL_BY_ID.get(engine_id)
            name = spec.short_name if spec else engine_id
            self.signals.engine_status.emit(tr("status_model_downloaded", name=name), True)
            if not self._cuda_installing:
                self.signals.runtime_banner_update.emit(
                    True, 100, tr("rt_model_done", name=name), "ok", "none"
                )
                QTimer.singleShot(
                    3000,
                    lambda: (not self._cuda_installing and not self._downloading_model)
                    and self.runtime_banner.setVisible(False),
                )
            # Kick off background load of the newly downloaded active engine so first phrase is instant!
            threading.Thread(target=self._load_engine_bg, daemon=True).start()
        else:
            self._refresh_engine_combo_labels()
            self.signals.engine_status.emit(tr("status_model_dl_err", err=err), False)
            if not self._cuda_installing:
                self.signals.runtime_banner_update.emit(
                    True, 100, tr("status_model_dl_err", err=err), "warn", "hide"
                )

    def _clear_fx_phrase_cache(self) -> None:
        with self._fx_phrase_cache_lock:
            self._fx_phrase_cache.clear()

    def _schedule_engine_unload(self, engine_id: str, eng) -> None:
        def _worker() -> None:
            lock = getattr(eng, "_lock", None)
            if lock is not None:
                with lock:
                    if self.config.engine_id == engine_id:
                        return
                    if eng.is_ready:
                        eng.unload()
            else:
                if self.config.engine_id != engine_id and eng.is_ready:
                    eng.unload()

        threading.Thread(target=_worker, daemon=True).start()

    def _commit_engine_switch(self, prev_id: str, new_id: str) -> None:
        self.config.engine_id = new_id
        self.engine = self._active_engine()
        # Automatically free GPU VRAM & System RAM when leaving previous TTS engine
        # (re-checks active engine_id under eng._lock so rapid A -> B -> A never unloads A)
        if prev_id == "qwen3_tts" and new_id != "qwen3_tts" and self.qwen_engine.is_ready:
            self._schedule_engine_unload("qwen3_tts", self.qwen_engine)
        if prev_id == "qwen3_tts_06b" and new_id != "qwen3_tts_06b" and self.qwen_06b_engine.is_ready:
            self._schedule_engine_unload("qwen3_tts_06b", self.qwen_06b_engine)
        if prev_id == "pocket_tts" and new_id != "pocket_tts" and self.pocket_engine.is_ready:
            self._schedule_engine_unload("pocket_tts", self.pocket_engine)
        if prev_id == "kokoro_ru" and new_id != "kokoro_ru" and self.kokoro_engine.is_ready:
            self._schedule_engine_unload("kokoro_ru", self.kokoro_engine)
        if prev_id == "piper_onnx" and new_id != "piper_onnx":
            self._schedule_engine_unload("piper_onnx", self.piper_engine)
        self._refresh_models_ui()
        self.config.save()

    @Slot()
    def _on_compute_device_switched(self) -> None:
        dev = str(self.device_combo.currentData() or "gpu")
        if dev == "gpu":
            cuda_state = inspect_cuda_status()
            if not cuda_state.get("ready"):
                gpu_name = detect_nvidia_gpu() or "NVIDIA GPU"
                self._start_cuda_install_thread(gpu_name, wait_for_model=False)
                self._show_gpu_missing_dialog()
                # Keep config saved as 'gpu' so GPU activates automatically once installed & restarted
                self.config.compute_device = "gpu"
                self._save_timer.start()
                return

        self.config.compute_device = dev
        self._save_timer.start()
        self.cpu_scheduler.configure(compute_device=dev, mode=self.config.cpu_smart_mode)
        if hasattr(self, "cpu_smart_panel"):
            self.cpu_smart_panel.setVisible(dev == "cpu")
            self._sync_active_timers()
        label = "GPU CUDA" if dev == "gpu" else "CPU"
        self.signals.engine_status.emit(tr("status_switching_dev", dev=label), False)

        def _apply() -> None:
            with self._device_switch_lock:
                target = self.config.compute_device
                for eng in (
                    self.kokoro_engine,
                    self.piper_engine,
                    self.pocket_engine,
                    self.qwen_06b_engine,
                    self.qwen_engine,
                ):
                    eng.set_device(target)
                cur_lbl = "GPU CUDA" if target == "gpu" else "CPU"
                self.signals.engine_status.emit(tr("status_dev_ready", dev=cur_lbl), True)

        threading.Thread(target=_apply, daemon=True).start()

    @Slot()
    def _on_cpu_smart_mode_changed(self) -> None:
        mode = str(self.cpu_smart_combo.currentData() or "auto")
        self.config.cpu_smart_mode = mode
        self._save_timer.start()
        self.cpu_scheduler.configure(compute_device=self.config.compute_device, mode=mode)
        self.kokoro_engine.reset_cpu_sessions()
        self.piper_engine.reset_cpu_sessions()
        self._refresh_cpu_smart_label()

    @Slot()
    def _refresh_cpu_smart_label(self) -> None:
        if not hasattr(self, "cpu_smart_status_label"):
            return
        if self.config.compute_device != "cpu":
            return
        lang = self.config.ui_language or "ru"
        self.cpu_smart_status_label.setText(self.cpu_scheduler.format_status_summary(lang=lang))

    @Slot()
    def _refresh_models_ui(self) -> None:
        eng = self._active_engine()
        self.engine = eng
        voices = eng.discover_voices()

        self.voice_combo.blockSignals(True)
        self.voice_combo.clear()
        if voices:
            for key, meta in voices.items():
                self.voice_combo.addItem(meta.get("label", key), key)
            idx = self.voice_combo.findData(self.config.voice)
            if idx < 0:
                idx = 0
                self.config.voice = str(self.voice_combo.itemData(0) or "")
            self.voice_combo.setCurrentIndex(idx)
        else:
            if eng in (self.qwen_engine, self.qwen_06b_engine):
                self.voice_combo.addItem(tr("voice_no_clones"), "")
            else:
                self.voice_combo.addItem(tr("voice_no_piper"), "")
        self.voice_combo.blockSignals(False)

        if hasattr(self, "tray_voice_menu"):
            for old_act in list(self._tray_voice_actions.values()):
                self._tray_voice_group.removeAction(old_act)
                old_act.deleteLater()
            self.tray_voice_menu.clear()
            self._tray_voice_actions.clear()
            for key, meta in voices.items():
                act_v = QAction(meta.get("label", key), self.tray_voice_menu)
                act_v.setCheckable(True)
                act_v.setChecked(self.config.voice == key)
                act_v.triggered.connect(
                    lambda checked=False, k=key: self._set_voice_from_tray(k)
                )
                self._tray_voice_group.addAction(act_v)
                self.tray_voice_menu.addAction(act_v)
                self._tray_voice_actions[key] = act_v

        self.quick_overlay.sync_voices(voices, self.config.voice)

    def _sync_router_settings(self) -> None:
        self.router.update_settings(
            mic_device_name=self.config.mic_device,
            mic_volume=self.config.volume,
            voice_gain_db=self.config.voice_gain_db,
            monitor_enabled=self.config.monitor_enabled,
            monitor_device_name=self.config.monitor_device,
            monitor_volume=self.config.monitor_volume,
            bg_volume=self.config.bg_volume,
            bg_loop=self.config.bg_loop,
            bg_ducking=self.config.bg_ducking,
            sfx_volume=self.config.soundboard_volume,
            loopback_volume=self.config.loopback_volume,
            loopback_ducking=self.config.loopback_ducking,
            auto_audio_routing=self.config.auto_audio_routing,
        )

    @Slot()
    def _on_settings_changed(self) -> None:
        self.config.voice = str(self.voice_combo.currentData() or "dima")
        self.config.speed = self.speed_slider.value() / 100.0
        self.config.pitch_semitones = self.pitch_slider.value() / 2.0
        self.config.brightness = float(self.bright_slider.value())
        self.config.temperature = self.temp_slider.value() / 100.0
        self.config.voice_gain_db = float(self.gain_db_slider.value())
        self.config.volume = self.vol_slider.value() / 100.0
        self.config.mic_device = str(self.mic_device_combo.currentData() or "")
        self.config.monitor_enabled = self.chk_monitor.isChecked()
        self.config.monitor_volume = self.mon_vol_slider.value() / 100.0
        self.config.monitor_device = str(self.monitor_device_combo.currentData() or "")
        if (
            (self.config.mic_device or self.config.monitor_device)
            and hasattr(self, "chk_auto_audio")
            and self.chk_auto_audio.isChecked()
        ):
            self.config.auto_audio_routing = False
            self.chk_auto_audio.blockSignals(True)
            self.chk_auto_audio.setChecked(False)
            self.chk_auto_audio.blockSignals(False)
            self._update_auto_audio_status_label()
        self.config.steam_watcher_enabled = self.chk_steam.isChecked()
        self.config.tilde_overlay_enabled = self.chk_tilde.isChecked()
        self.config.interrupt_previous = self.chk_interrupt.isChecked()
        self.config.expand_slang = self.chk_expand_slang.isChecked()
        self.config.ignore_slash_commands = self.chk_ignore_slash.isChecked()
        self.config.ignore_urls = self.chk_ignore_urls.isChecked()
        self.config.bg_volume = self.bg_vol_slider.value() / 100.0
        self.config.bg_loop = self.chk_bg_loop.isChecked()
        self.config.bg_ducking = self.chk_bg_duck.isChecked()
        if hasattr(self, "lb_vol_slider"):
            self.config.loopback_volume = self.lb_vol_slider.value() / 100.0
            self.lb_vol_val_label.setText(f"{int(self.config.loopback_volume * 100)}%")
        if hasattr(self, "chk_lb_duck"):
            self.config.loopback_ducking = self.chk_lb_duck.isChecked()
        if hasattr(self, "sfx_vol_slider"):
            self.config.soundboard_volume = self.sfx_vol_slider.value() / 100.0
            self.sfx_vol_val_label.setText(f"{int(self.config.soundboard_volume * 100)}%")
        if hasattr(self, "chk_sfx_overlap"):
            self.config.soundboard_overlap = self.chk_sfx_overlap.isChecked()
        if hasattr(self, "stop_mod_combo") and hasattr(self, "stop_digit_combo"):
            self.config.stop_hotkey_mod = str(self.stop_mod_combo.currentData() or "")
            self.config.stop_hotkey_digit = str(self.stop_digit_combo.currentData() or "0")
            self.stop_digit_combo.setEnabled(bool(self.config.stop_hotkey_mod))
            self.quick_overlay.sync_stop_hotkey(
                self.config.stop_hotkey_mod, self.config.stop_hotkey_digit
            )
            if hasattr(self, "watcher"):
                self.watcher.set_stop_hotkey(
                    self.config.stop_hotkey_mod, self.config.stop_hotkey_digit
                )

        self.speed_val_label.setText(f"{self.config.speed:.2f}x")
        self.pitch_val_label.setText(f"{self.config.pitch_semitones:+.1f} {tr('unit_st')}")
        self.bright_val_label.setText(f"{self.config.brightness:+.0f}")
        self.temp_val_label.setText(f"{self.config.temperature:.2f}")
        self.gain_db_val_label.setText(f"{self.config.voice_gain_db:+.0f} {tr('unit_db')}")
        self.vol_val_label.setText(f"{int(self.config.volume * 100)}%")
        self.mon_vol_val_label.setText(f"{int(self.config.monitor_volume * 100)}%")
        self.bg_vol_val_label.setText(f"{int(self.config.bg_volume * 100)}%")

        self._sync_router_settings()
        self._update_mic_banner_status()

        if hasattr(self, "watcher"):
            self.watcher.enabled = self.config.steam_watcher_enabled
            self.watcher.tilde_overlay_enabled = self.config.tilde_overlay_enabled
            self.watcher.ignore_slash_commands = self.config.ignore_slash_commands
        self._sync_overlay_hotkey_ui()

        if hasattr(self, "act_tray_steam"):
            self.act_tray_steam.blockSignals(True)
            self.act_tray_steam.setChecked(self.config.steam_watcher_enabled)
            self.act_tray_steam.blockSignals(False)

        if hasattr(self, "act_menu_steam"):
            self.act_menu_steam.blockSignals(True)
            self.act_menu_steam.setChecked(self.config.steam_watcher_enabled)
            self.act_menu_steam.blockSignals(False)

        if hasattr(self, "act_tray_tilde"):
            self.act_tray_tilde.blockSignals(True)
            self.act_tray_tilde.setChecked(self.config.tilde_overlay_enabled)
            self.act_tray_tilde.blockSignals(False)

        self._update_rules_summary()

        if hasattr(self, "_tray_voice_actions") and self.config.voice in self._tray_voice_actions:
            self._tray_voice_actions[self.config.voice].setChecked(True)

        self.quick_overlay.sync_state(
            self.config.voice,
            self.config.monitor_enabled,
            self.config.overlay_auto_hide,
            bg_playing=self.router.bg_playing,
            arm_bg=self._arm_bg_next_message,
        )
        self._update_visual_state()
        self._save_timer.start()

    def _on_overlay_autohide_toggled(self, checked: bool) -> None:
        self.config.overlay_auto_hide = checked
        self.config.save()

    def _on_tray_steam_toggled(self, checked: bool) -> None:
        self.chk_steam.setChecked(checked)

    def _set_voice_from_tray(self, voice_key: str) -> None:
        idx = self.voice_combo.findData(voice_key)
        if idx >= 0:
            self.voice_combo.setCurrentIndex(idx)

    def _update_visual_state(self) -> None:
        if not hasattr(self, "tray"):
            return
        if self._is_speaking:
            state = "speaking"
            tip = tr("tray_tip_speaking", app=APP_NAME)
        elif not self.config.steam_watcher_enabled and not self.config.tilde_overlay_enabled:
            state = "paused"
            tip = tr("tray_tip_paused", app=APP_NAME)
        else:
            state = "active"
            tip = tr("tray_tip_active", app=APP_NAME)

        # Only call Win32 Shell_NotifyIconW when visual state actually changes!
        if state != self._last_icon_state:
            self._last_icon_state = state
            icon = self._icons[state]
            self.tray.setIcon(icon)
            self.tray.setToolTip(tip)
            self.setWindowIcon(icon)

        if hasattr(self, "steam_live_label"):
            off_txt = tr("steam_off")
            if not self.config.steam_watcher_enabled:
                self.steam_live_label.setText(off_txt)
                self.steam_live_label.setStyleSheet(status_text_style("muted"))
            elif self.steam_live_label.text() == off_txt:
                self.steam_live_label.setText(tr("steam_waiting"))
                self.steam_live_label.setStyleSheet(status_text_style("muted"))

        self._update_stop_availability()

    # =========================================================================
    # Engine Loading & Speech Worker
    # =========================================================================

    def _start_deferred_bg_tasks(self) -> None:
        """Start heavy background preloaders AFTER the window is visible, painted, and responsive."""
        if self._shutdown or self._bg_started:
            return
        self._bg_started = True
        self._loader_thread = threading.Thread(target=self._load_engine_bg, daemon=True)
        self._loader_thread.start()
        self._refresh_loopback_windows()
        self._restore_saved_bg_audio()
        self._restore_saved_soundboard()
        # Quietly check if an NVIDIA GPU is present without CUDA runtime installed yet (skips if already ready!)
        threading.Thread(target=self._check_nvidia_cuda_bg, daemon=True).start()

    def _load_engine_bg(self) -> None:
        # Lower thread priority only when a game is running so startup loads at full speed
        try:
            if self.cpu_scheduler.get_allocation(refresh=False).active_game_name:
                self.cpu_scheduler.pin_current_thread(
                    self.cpu_scheduler._full_mask,
                    priority=-1,
                )
        except Exception:
            pass
        try:
            eng_id = self.config.engine_id
            if eng_id == "pocket_tts":
                if not is_model_installed("pocket_tts"):
                    self.signals.engine_status.emit(
                        tr("status_model_missing", name="xVibePocketTTS"), False
                    )
                    self.signals.model_missing_prompt.emit("pocket_tts")
                    return
                self.pocket_engine.load(
                    progress_cb=lambda msg: self.signals.engine_status.emit(msg, False),
                    initial_voice=self.config.voice,
                )
                self.signals.engine_status.emit(
                    tr("engine_ready", name="xVibePocketTTS", dev=self.pocket_engine.active_provider),
                    True,
                )
            elif eng_id == "piper_onnx":
                if not is_model_installed("piper_onnx"):
                    self.signals.engine_status.emit(
                        tr("status_model_missing", name="Piper ONNX"), False
                    )
                    self.signals.model_missing_prompt.emit("piper_onnx")
                    return
                self.signals.engine_status.emit(
                    tr("engine_ready", name="Piper ONNX", dev="CPU"), True
                )
            elif eng_id in ("qwen3_tts_06b", "qwen3_tts"):
                if not is_model_installed(eng_id):
                    spec = MODEL_BY_ID.get(eng_id)
                    self.signals.engine_status.emit(
                        tr("status_model_missing", name=spec.short_name if spec else eng_id), False
                    )
                    self.signals.model_missing_prompt.emit(eng_id)
                    return
                eng = self._active_engine()
                self.signals.engine_status.emit(
                    tr("status_qwen_lazy", name=eng.display_name), True
                )
            else:
                if not is_model_installed("kokoro_ru"):
                    self.signals.engine_status.emit(
                        tr("status_model_missing", name="Kokoro-RU"), False
                    )
                    self.signals.model_missing_prompt.emit("kokoro_ru")
                    return
                self.kokoro_engine.load(
                    progress_cb=lambda msg: self.signals.engine_status.emit(msg, False),
                    initial_voice=self.config.voice if eng_id == "kokoro_ru" else "dima",
                )
                self.signals.engine_status.emit(
                    tr("engine_ready", name="Kokoro-RU", dev=self.kokoro_engine.active_provider), True
                )
        except Exception as exc:
            self.signals.engine_status.emit(tr("status_model_dl_err", err=exc), False)

    @Slot(str, bool)
    def _on_engine_status(self, msg: str, ready: bool) -> None:
        self.engine_status_label.setText(msg)
        self.engine_status_label.setToolTip(msg)
        if ready:
            self.engine_dot.setStyleSheet(status_dot_style("ok"))
            self.engine_status_label.setStyleSheet(status_text_style("secondary"))
        elif "Ошибка" in msg or "Error" in msg or "error" in msg.lower():
            self.engine_dot.setStyleSheet(status_dot_style("danger"))
            self.engine_status_label.setStyleSheet(status_text_style("danger"))
        else:
            self.engine_dot.setStyleSheet(status_dot_style("speaking"))
            self.engine_status_label.setStyleSheet(status_text_style("secondary"))

    @Slot(str, str)
    def _on_steam_message(self, text: str, title: str) -> None:
        # Never show or include Steam window titles / other tabs (+ další konverzace)
        self.enqueue_speech(text, source="Steam")

    def _prewarm_after_idle(
        self,
        *,
        min_idle_sec: float = 15.0,
        warm_monitor: bool = False,
        check_free_ram: bool = False,
    ) -> None:
        """Silently warm Bluetooth monitor & keep PocketTTS weight pages resident after idle."""
        if self._shutdown:
            return
        if warm_monitor and self.config.monitor_enabled:
            self.router.prewarm_monitor(8.0)
        if (
            (time.monotonic() - self._last_synth_ts) < min_idle_sec
            or self._is_speaking
            or self._is_playing
        ):
            return
        if self._active_engine() is not self.pocket_engine or not self.pocket_engine.is_ready:
            return
        if not self._ws_touch_lock.acquire(blocking=False):
            return

        def _warm() -> None:
            try:
                try:
                    self.cpu_scheduler.pin_current_thread(
                        self.cpu_scheduler._full_mask, priority=-2
                    )
                except Exception:
                    pass
                if check_free_ram:
                    import psutil

                    vm = psutil.virtual_memory()
                    if vm.available < 4 * 1024**3 or vm.percent >= 75.0:
                        return
                self.pocket_engine.touch_working_set()
            except Exception:
                pass
            finally:
                self._ws_touch_lock.release()

        threading.Thread(target=_warm, name="PocketWorkingSetWarm", daemon=True).start()

    @Slot(str, str)
    def _on_steam_buffer(self, buf: str, title: str) -> None:
        if buf:
            if self._steam_buf_was_empty:
                self._steam_buf_was_empty = False
                self._prewarm_after_idle(min_idle_sec=15.0, warm_monitor=True)
            preview = buf if len(buf) <= 48 else "…" + buf[-45:]
            self.steam_live_label.setText(tr("steam_typing", text=preview))
            self.steam_live_label.setStyleSheet(status_text_style("ok"))
        else:
            self._steam_buf_was_empty = True
            self.steam_live_label.setText(
                tr("steam_off") if not self.config.steam_watcher_enabled else tr("steam_waiting")
            )
            self.steam_live_label.setStyleSheet(status_text_style("muted"))

    @Slot()
    def _on_speak_clicked(self) -> None:
        text = self.text_input.text().strip()
        if not text:
            return
        self.text_input.clear()
        self.enqueue_speech(text, source="Ручной ввод")

    def _is_cancelled(self, gen: int) -> bool:
        return self._shutdown or (gen != self._utterance_gen)

    def _drain_queue(self) -> None:
        while not self._speech_queue.empty():
            try:
                self._speech_queue.get_nowait()
            except queue.Empty:
                break
        while not self._playback_queue.empty():
            try:
                entry = self._playback_queue.get_nowait()
                if entry is not None:
                    try:
                        entry[3].put_nowait(None)
                    except Exception:
                        pass
            except queue.Empty:
                break
        active_q = self._active_chunk_q
        if active_q is not None:
            try:
                active_q.put_nowait(None)
            except Exception:
                pass

    @Slot()
    def _on_stop_clicked(self) -> None:
        with self._gen_lock:
            self._utterance_gen += 1
            self._drain_queue()
        self.router.stop()
        self.router.stop_sfx()
        self._set_active_sfx_slots(set())
        self.signals.speech_state.emit(False, tr("state_stopped"))

    @Slot(QListWidgetItem)
    def _on_history_replay(self, item: QListWidgetItem) -> None:
        raw_text = item.data(Qt.ItemDataRole.UserRole)
        if raw_text:
            self.enqueue_speech(str(raw_text), source="Повтор")

    def enqueue_speech(self, text: str, source: str = "Input") -> None:
        clean = text.strip()
        if not clean:
            return

        if not is_model_installed(self.config.engine_id):
            self.signals.model_missing_prompt.emit(self.config.engine_id)
            return

        # If attached audio was armed for the next message, trigger it right alongside this speech!
        if self._arm_bg_next_message and self.router.bg_path:
            self._set_arm_bg(False)
            self._sync_router_settings()
            self.router.start_bg(restart=True)
            self._sync_bg_buttons()

        with self._gen_lock:
            if self.config.interrupt_previous:
                self._utterance_gen += 1
                self._drain_queue()
                self.router.stop()
            gen = self._utterance_gen
        self._speech_queue.put((gen, clean, source))
        self._update_stop_availability()

    def _synth_worker(self) -> None:
        """Stage 1 (Producer): synthesizes messages ahead of playback so message #2
        is already generating on GPU/CPU while message #1 is still speaking."""
        while not self._shutdown:
            item = self._speech_queue.get()
            if item is None:
                self._playback_queue.put(None)
                break
            gen, text, source = item
            if self._is_cancelled(gen):
                continue

            chunk_q: Optional["queue.Queue"] = None
            try:
                eng = self._active_engine()
                voice = self.config.voice
                speed = self.config.speed
                pitch = self.config.pitch_semitones
                brightness = self.config.brightness
                temperature = self.config.temperature
                ignore_urls = self.config.ignore_urls
                expand_slang = self.config.expand_slang

                if not eng.is_ready:
                    if eng is self.pocket_engine:
                        if not self._is_playing:
                            self.signals.speech_state.emit(True, tr("status_loading_named", name="xVibePocketTTS"))
                        self.pocket_engine.load(
                            progress_cb=lambda msg: self.signals.engine_status.emit(msg, False),
                            initial_voice=voice,
                        )
                        self.signals.engine_status.emit(
                            tr("engine_ready", name="xVibePocketTTS", dev=self.pocket_engine.active_provider),
                            True,
                        )
                    elif eng in (self.qwen_engine, self.qwen_06b_engine):
                        # Unload the other Qwen3 variant first so both never occupy VRAM at once
                        other_q = self.qwen_06b_engine if eng is self.qwen_engine else self.qwen_engine
                        if other_q.is_ready:
                            other_q.unload()
                        if not self._is_playing:
                            self.signals.speech_state.emit(True, tr("status_loading_named", name=eng.display_name))
                        eng.load(
                            progress_cb=lambda msg: self.signals.engine_status.emit(msg, False)
                        )
                        self.signals.engine_status.emit(
                            tr("engine_ready", name=eng.display_name, dev=eng.active_provider),
                            True,
                        )
                    elif eng is self.kokoro_engine:
                        if not self._is_playing:
                            self.signals.speech_state.emit(True, tr("status_loading_named", name="Kokoro-RU"))
                        self.kokoro_engine.load(
                            progress_cb=lambda msg: self.signals.engine_status.emit(msg, False),
                            initial_voice=voice,
                        )
                        self.signals.engine_status.emit(
                            tr("engine_ready", name="Kokoro-RU", dev=self.kokoro_engine.active_provider),
                            True,
                        )

                if self._is_cancelled(gen):
                    continue

                if not self._is_playing:
                    self.signals.speech_state.emit(True, tr("status_synthesizing"))

                # Enqueue this message's chunk stream into playback FIFO immediately so
                # chunk 1 starts playing with 0ms delay while remaining chunks & next messages generate ahead!
                chunk_q = queue.Queue()
                self._playback_queue.put((gen, text, source, chunk_q))

                need_fx = abs(pitch) >= 0.05 or abs(brightness) >= 0.1
                need_speed_fx = abs(speed - 1.0) >= 0.04
                eng_provider = getattr(eng, "active_provider", "CPU")

                cancel_fn = lambda g=gen: self._is_cancelled(g)
                with self.cpu_scheduler.inference_guard(
                    provider=eng_provider,
                    max_torch_threads=3 if eng is self.pocket_engine else None,
                ):
                    if eng is self.pocket_engine and (need_fx or need_speed_fx):
                        fx_key = None
                        if len(text) <= 120:
                            fx_key = (
                                eng.engine_id,
                                text.strip(),
                                voice,
                                int(round(speed * 100)),
                                int(round(pitch * 100)),
                                int(round(brightness * 100)),
                                int(round(temperature * 100)),
                                bool(ignore_urls),
                                bool(expand_slang),
                            )
                            with self._fx_phrase_cache_lock:
                                cached_fx = self._fx_phrase_cache.get(fx_key)
                                if cached_fx is not None:
                                    self._fx_phrase_cache.move_to_end(fx_key)
                            if cached_fx is not None:
                                if not self._is_cancelled(gen):
                                    chunk_q.put(cached_fx)
                                continue

                        # Stream PocketTTS at speed=1.0 and run one fused vectorized StreamingVoiceFx
                        # pass (eliminates full-sentence buffering AND double phase-vocoder cost!).
                        fx_pipe: Optional[StreamingVoiceFx] = None
                        sr_out = 24000
                        fx_cache_parts: list[np.ndarray] = []
                        fx_cache_len = 0
                        fx_cache_ok = fx_key is not None
                        for wav, sr in eng.synthesize_stream(
                            text,
                            voice=voice,
                            speed=1.0,
                            ignore_urls=ignore_urls,
                            expand_slang=expand_slang,
                            temperature=temperature,
                            cancel_check=cancel_fn,
                        ):
                            if self._is_cancelled(gen):
                                break
                            if wav.size == 0:
                                continue
                            if fx_pipe is None or sr != sr_out:
                                sr_out = sr
                                fx_pipe = StreamingVoiceFx(
                                    sr_out,
                                    speed=speed,
                                    pitch_semitones=pitch,
                                    brightness=brightness,
                                )
                            for out_pkt in fx_pipe.push(wav):
                                if self._is_cancelled(gen):
                                    break
                                if fx_cache_ok:
                                    fx_cache_len += out_pkt.size
                                    if fx_cache_len <= int(sr_out * 6.0):
                                        fx_cache_parts.append(out_pkt)
                                    else:
                                        fx_cache_ok = False
                                        fx_cache_parts.clear()
                                chunk_q.put((out_pkt, sr_out))
                        if fx_pipe is not None and not self._is_cancelled(gen):
                            for out_pkt in fx_pipe.flush():
                                if self._is_cancelled(gen):
                                    break
                                if fx_cache_ok:
                                    fx_cache_len += out_pkt.size
                                    if fx_cache_len <= int(sr_out * 6.0):
                                        fx_cache_parts.append(out_pkt)
                                    else:
                                        fx_cache_ok = False
                                        fx_cache_parts.clear()
                                chunk_q.put((out_pkt, sr_out))
                        if fx_cache_ok and fx_cache_parts and not self._is_cancelled(gen):
                            merged_fx = np.concatenate(fx_cache_parts).astype(
                                np.float32, copy=False
                            )
                            with self._fx_phrase_cache_lock:
                                self._fx_phrase_cache[fx_key] = (merged_fx, sr_out)
                                self._fx_phrase_cache.move_to_end(fx_key)
                                while len(self._fx_phrase_cache) > self._fx_phrase_cache_max:
                                    self._fx_phrase_cache.popitem(last=False)
                    else:
                        stream_kwargs = dict(
                            voice=voice,
                            speed=speed,
                            ignore_urls=ignore_urls,
                            expand_slang=expand_slang,
                            temperature=temperature,
                        )
                        if eng is self.pocket_engine:
                            stream_kwargs["cancel_check"] = cancel_fn
                        for wav, sr in eng.synthesize_stream(text, **stream_kwargs):
                            if self._is_cancelled(gen):
                                break
                            if wav.size == 0:
                                continue
                            if need_fx:
                                wav = apply_voice_fx(
                                    wav,
                                    sr,
                                    pitch_semitones=pitch,
                                    brightness=brightness,
                                )
                            if self._is_cancelled(gen):
                                break
                            chunk_q.put((wav, sr))
            except Exception as exc:
                print(f"[SynthWorker] Error on {text[:80]!r}: {exc}")
                self.signals.log_entry.emit(f"[{tr('status_error_prefix')}] {exc}\n")
                if not self._is_playing and self._speech_queue.empty() and self._playback_queue.empty():
                    self.signals.speech_state.emit(False, tr("status_ready"))
            finally:
                self._last_synth_ts = time.monotonic()
                if chunk_q is not None:
                    chunk_q.put(None)

    def _playback_worker(self) -> None:
        """Stage 2 (Consumer): plays synthesized messages in strict FIFO order without blocking synthesis."""
        self.cpu_scheduler.register_protected_current_thread()
        while not self._shutdown:
            entry = self._playback_queue.get()
            if entry is None:
                break
            gen, text, source, chunk_q = entry
            if self._is_cancelled(gen):
                continue

            self._is_playing = True
            self._active_chunk_q = chunk_q
            logged = False
            last_ev = None
            try:
                # Adaptive live-RTF lead pre-buffer under game/heavy CPU load:
                # 0 extra delay when live_rtf <= 1.15; buffers up to 1.8s (or 3.5s wait)
                # during extreme CPU overload so teammates hear zero mid-word gaps.
                utterance_t0 = time.monotonic()
                need_lead_buf = False
                lead_target_sec = 0.24
                lead_acc: list[tuple[np.ndarray, int]] = []
                lead_sec = 0.0
                pkt_idx = 0
                if self.cpu_scheduler.is_active:
                    try:
                        alloc = self.cpu_scheduler.get_allocation(refresh=False)
                        need_lead_buf = alloc.avg_load_pct >= 65.0 or bool(alloc.active_game_name)
                    except Exception:
                        need_lead_buf = False

                def _push_chunk(w_arr: np.ndarray, w_sr: int) -> None:
                    nonlocal logged, last_ev
                    if not logged:
                        ts = datetime.now().strftime("%H:%M:%S")
                        self.signals.log_entry.emit(f"[{ts}] {text}\n{text}")
                        logged = True
                    self.signals.speech_state.emit(True, tr("status_speaking"))
                    last_ev = self.router.push_voice(
                        w_arr,
                        w_sr,
                        mic_device_name=self.config.mic_device,
                        mic_volume=self.config.volume,
                        monitor_enabled=self.config.monitor_enabled,
                        monitor_device_name=self.config.monitor_device,
                        monitor_volume=self.config.monitor_volume,
                        add_tail=False,
                    )

                while not self._is_cancelled(gen):
                    pkt = chunk_q.get()
                    if pkt is None:
                        break
                    if self._is_cancelled(gen):
                        break
                    wav, sr = pkt
                    if wav.size == 0:
                        continue
                    pkt_idx += 1
                    if need_lead_buf and not logged:
                        lead_acc.append((wav, sr))
                        lead_sec += wav.size / float(max(1, sr))
                        elapsed = time.monotonic() - utterance_t0
                        live_rtf = elapsed / max(lead_sec, 0.05)
                        should_hold_more = (
                            (pkt_idx == 1 and elapsed >= 0.85 and live_rtf > 1.25)
                            or (
                                pkt_idx > 1
                                and (lead_sec < lead_target_sec or live_rtf > 1.25)
                            )
                        )
                        if (
                            not should_hold_more
                            or lead_sec >= 1.2
                            or elapsed >= 2.4
                        ):
                            need_lead_buf = False
                            for lw, lsr in lead_acc:
                                if self._is_cancelled(gen):
                                    break
                                _push_chunk(lw, lsr)
                            lead_acc.clear()
                        continue
                    _push_chunk(wav, sr)

                if lead_acc and not self._is_cancelled(gen):
                    for lw, lsr in lead_acc:
                        if self._is_cancelled(gen):
                            break
                        _push_chunk(lw, lsr)
                    lead_acc.clear()

                if last_ev is not None and not self._is_cancelled(gen):
                    # Small clean silence tail at the very end of the utterance
                    tail_ev = self.router.push_voice(
                        np.zeros(int(24000 * 0.05), dtype=np.float32),
                        24000,
                        mic_device_name=self.config.mic_device,
                        mic_volume=self.config.volume,
                        monitor_enabled=self.config.monitor_enabled,
                        monitor_device_name=self.config.monitor_device,
                        monitor_volume=self.config.monitor_volume,
                        add_tail=False,
                    )
                    tail_ev.wait()

                # Natural 0.30s pause between queued messages (interruptible on Stop)
                if (
                    not self._is_cancelled(gen)
                    and not self.config.interrupt_previous
                    and (not self._playback_queue.empty() or not self._speech_queue.empty())
                ):
                    for _ in range(6):
                        if self._is_cancelled(gen):
                            break
                        time.sleep(0.05)
            except Exception as exc:
                print(f"[PlaybackWorker] Error on {text[:80]!r}: {exc}")
                self.signals.log_entry.emit(f"[{tr('status_error_prefix')}] {exc}\n")
            finally:
                self._active_chunk_q = None
                self._is_playing = False
                if (
                    not self._shutdown
                    and self._playback_queue.empty()
                    and self._speech_queue.empty()
                    and (not self.config.interrupt_previous or gen == self._utterance_gen)
                ):
                    self.signals.speech_state.emit(False, tr("status_ready"))

    @Slot(bool, str)
    def _on_speech_state(self, speaking: bool, label: str) -> None:
        self._is_speaking = speaking
        self.speaking_indicator.setText(label)
        low = label.lower()
        if speaking:
            kind = "speaking"
        elif any(k in low for k in ("остановлено", "сброшен", "stopped", "silenced", "muted")):
            kind = "warn"
        elif any(k in low for k in ("ошибка", "error")):
            kind = "danger"
        else:
            kind = "ok"
        self.speaking_indicator.setStyleSheet(status_text_style(kind))
        self.quick_overlay.set_status(speaking, label)
        self._update_visual_state()

    @Slot(str)
    def _append_log(self, packed: str) -> None:
        display, _, raw_text = packed.partition("\n")
        item = QListWidgetItem(display)
        item.setData(Qt.ItemDataRole.UserRole, raw_text)
        self.log_list.insertItem(0, item)
        while self.log_list.count() > 100:
            self.log_list.takeItem(self.log_list.count() - 1)
        if hasattr(self, "history_stack") and self.log_list.count() > 0:
            self.history_stack.setCurrentIndex(1)
        self.quick_overlay.add_chat_line(display)

    def _on_tray_activated(self, reason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._toggle_window_visibility()

    def _toggle_window_visibility(self) -> None:
        if self.isVisible() and not self.isMinimized():
            self.hide()
        else:
            self._restore_from_tray()

    def _restore_from_tray(self) -> None:
        self._prewarm_after_idle(min_idle_sec=15.0, warm_monitor=False)
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.showNormal()
        self.raise_()
        force_foreground_window(int(self.winId()), topmost=False)
        self.activateWindow()
        self.text_input.setFocus(Qt.FocusReason.ActiveWindowFocusReason)

    def _quit_app(self) -> None:
        self._force_quit = True
        with self._gen_lock:
            self._shutdown = True
            self._utterance_gen += 1
            self._drain_queue()
        self._cuda_cancel_event.set()
        for tname in ("_save_timer", "_qss_debounce_timer", "_bg_ui_timer", "_eq_timer", "_cpu_ui_timer", "_ws_keep_timer", "_audio_ui_refresh_timer"):
            tmr = getattr(self, tname, None)
            if tmr is not None and tmr.isActive():
                tmr.stop()
                if tname == "_save_timer":
                    self.config.save()
        if hasattr(self, "router"):
            self.router.stop()
        self._speech_queue.put(None)
        self._playback_queue.put(None)
        synth_t = getattr(self, "_synth_thread", None)
        if synth_t is not None and synth_t.is_alive():
            synth_t.join(timeout=1.5)
        play_t = getattr(self, "_playback_thread", None)
        if play_t is not None and play_t.is_alive():
            play_t.join(timeout=1.5)
        if synth_t is None or not synth_t.is_alive():
            for eng in (
                self.pocket_engine,
                self.qwen_engine,
                self.qwen_06b_engine,
                self.kokoro_engine,
                self.piper_engine,
            ):
                try:
                    if eng.is_ready:
                        eng.unload()
                except Exception:
                    pass
        self._clear_fx_phrase_cache()
        if hasattr(self, "cpu_scheduler"):
            self.cpu_scheduler.shutdown()
        if hasattr(self, "quick_overlay"):
            self.quick_overlay.hide()
            self.quick_overlay.close()
        if hasattr(self, "watcher"):
            self.watcher.stop()
        self.router.shutdown()
        if hasattr(self, "tray"):
            self.tray.hide()
        _release_single_instance_mutex()
        QApplication.quit()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        apply_win11_window_chrome(
            int(self.winId()),
            is_light=self._theme_tokens.is_light,
            border_hex=self._theme_tokens.border_default,
        )
        self._sync_active_timers()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._sync_active_timers()

    def _overlay_hotkey_text(self) -> str:
        return format_hotkey_label(
            self.config.overlay_hotkey_vk,
            self.config.overlay_hotkey_mods,
            get_language(),
        )

    def _sync_overlay_hotkey_ui(self) -> None:
        hk = self._overlay_hotkey_text()
        is_default = (
            int(self.config.overlay_hotkey_vk) == VK_OEM_3
            and not (self.config.overlay_hotkey_mods or "").strip()
        )
        enabled = bool(self.config.tilde_overlay_enabled)
        if hasattr(self, "chk_tilde"):
            self.chk_tilde.setText(tr("chk_overlay_enable"))
        if hasattr(self, "btn_overlay_hotkey"):
            rec = bool(self._capturing_overlay_hotkey)
            self.btn_overlay_hotkey.setText(tr("btn_press_key") if rec else hk)
            self.btn_overlay_hotkey.setToolTip(tr("tip_bind_overlay_hotkey"))
            self.btn_overlay_hotkey.setEnabled(enabled or rec)
            if self.btn_overlay_hotkey.property("recording") != rec:
                self.btn_overlay_hotkey.setProperty("recording", rec)
                st = self.btn_overlay_hotkey.style()
                if st is not None:
                    st.unpolish(self.btn_overlay_hotkey)
                    st.polish(self.btn_overlay_hotkey)
        if hasattr(self, "btn_reset_overlay_hotkey"):
            self.btn_reset_overlay_hotkey.setToolTip(tr("tip_reset_overlay_hotkey"))
            self.btn_reset_overlay_hotkey.setEnabled(enabled and not is_default)
        if hasattr(self, "btn_open_overlay"):
            self.btn_open_overlay.setToolTip(tr("menu_open_overlay", hotkey=hk))
        if hasattr(self, "act_menu_overlay"):
            self.act_menu_overlay.setText(tr("menu_open_overlay", hotkey=hk))
        if hasattr(self, "act_tray_quick"):
            self.act_tray_quick.setText(tr("tray_open_overlay", hotkey=hk))
        if hasattr(self, "act_tray_tilde"):
            self.act_tray_tilde.setText(tr("chk_tilde", hotkey=hk))
        if hasattr(self, "sfx_hint_lbl"):
            self.sfx_hint_lbl.setText(tr("sfx_hint", hotkey=hk))
        if hasattr(self, "chk_wp_overlay"):
            self.chk_wp_overlay.setText(tr("chk_wp_overlay", hotkey=hk))
        if hasattr(self, "lbl_ov_opacity"):
            txt = tr("lbl_ov_opacity", hotkey=hk)
            if self.lbl_ov_opacity.buddy() is not None:
                txt = txt.replace("&", "&&")
            self.lbl_ov_opacity.setText(txt)

    @Slot()
    def _on_toggle_overlay_hotkey_capture(self) -> None:
        if self._capturing_overlay_hotkey:
            self._cancel_overlay_hotkey_capture()
            return
        if not self.chk_tilde.isChecked():
            self.chk_tilde.setChecked(True)
        self._capturing_overlay_hotkey = True
        if hasattr(self, "watcher"):
            self.watcher.start_key_capture(
                lambda vk, mods: self.signals.overlay_hotkey_captured.emit(int(vk), str(mods))
            )
        self._sync_overlay_hotkey_ui()

    def _cancel_overlay_hotkey_capture(self) -> None:
        if not self._capturing_overlay_hotkey:
            return
        self._capturing_overlay_hotkey = False
        if hasattr(self, "watcher"):
            self.watcher.cancel_key_capture()
        self._sync_overlay_hotkey_ui()

    @Slot(int, str)
    def _on_overlay_hotkey_captured(self, vk: int, mods: str) -> None:
        self._capturing_overlay_hotkey = False
        if vk > 0:
            self.config.overlay_hotkey_vk = int(vk)
            self.config.overlay_hotkey_mods = str(mods or "")
            if hasattr(self, "watcher"):
                self.watcher.set_overlay_hotkey(
                    self.config.overlay_hotkey_vk, self.config.overlay_hotkey_mods
                )
            self._save_timer.start()
        self._sync_overlay_hotkey_ui()

    @Slot()
    def _on_reset_overlay_hotkey(self) -> None:
        self._cancel_overlay_hotkey_capture()
        self.config.overlay_hotkey_vk = VK_OEM_3
        self.config.overlay_hotkey_mods = ""
        if hasattr(self, "watcher"):
            self.watcher.set_overlay_hotkey(VK_OEM_3, "")
        self._sync_overlay_hotkey_ui()
        self._save_timer.start()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == event.Type.WindowStateChange:
            if hasattr(self, "title_bar"):
                self.title_bar.sync_maximize_icon()
            self._sync_active_timers()
        if event.type() == event.Type.WindowDeactivate:
            self._cancel_overlay_hotkey_capture()

    def closeEvent(self, event) -> None:
        self._cancel_overlay_hotkey_capture()
        if not self._force_quit and self.tray.isVisible():
            event.ignore()
            self.hide()
            return
        self._quit_app()
        event.accept()


def _acquire_single_instance_mutex() -> bool:
    """Acquire a kernel-level Win32 named mutex to prevent any double-launch race condition."""
    global _SINGLE_INSTANCE_MUTEX_HANDLE
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_bool
        handle = kernel32.CreateMutexW(None, False, SINGLE_INSTANCE_MUTEX_NAME)
        last_err = ctypes.get_last_error()
        if not handle:
            return True
        if last_err == 183:  # ERROR_ALREADY_EXISTS
            kernel32.CloseHandle(handle)
            return False
        _SINGLE_INSTANCE_MUTEX_HANDLE = handle
        return True
    except Exception:
        return True


def _release_single_instance_mutex() -> None:
    """Release the single-instance Win32 mutex cleanly on quit/restart."""
    global _SINGLE_INSTANCE_MUTEX_HANDLE
    handle = _SINGLE_INSTANCE_MUTEX_HANDLE
    if not handle:
        return
    _SINGLE_INSTANCE_MUTEX_HANDLE = None
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_bool
        kernel32.CloseHandle(handle)
    except Exception:
        pass


def main() -> None:
    register_external_cuda_runtime()
    try:
        sys.setswitchinterval(0.002)
    except Exception:
        pass
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("HF_HOME", str(VOICE_MODELS_ROOT / ".hf_cache"))
    enable_crisp_windows_fontengine()
    if sys.stdout is None or sys.stderr is None:
        try:
            log_file = open(APP_DIR / "zhanulvoice.log", "a", encoding="utf-8", buffering=1)
            if sys.stdout is None:
                sys.stdout = log_file
            if sys.stderr is None:
                sys.stderr = log_file
        except Exception:
            pass

    # Strict OS-level single-instance gate BEFORE constructing QApplication/MainWindow
    is_primary = _acquire_single_instance_mutex()
    if not is_primary and "--restarted" in sys.argv:
        for _ in range(15):
            time.sleep(0.1)
            is_primary = _acquire_single_instance_mutex()
            if is_primary:
                break

    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "ZhanulVoice.TTS.App.1"
        )
    except Exception:
        pass

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)

    if not is_primary:
        # Fast-path exit BEFORE loading config/themes/icons when another instance is already running
        for _ in range(10):
            probe = QLocalSocket()
            probe.connectToServer(SINGLE_INSTANCE_KEY)
            if probe.waitForConnected(150):
                probe.write(b"SHOW")
                probe.flush()
                probe.waitForBytesWritten(200)
                probe.disconnectFromServer()
                break
            time.sleep(0.12)
        sys.exit(0)

    _boot_cfg = AppConfig.load()
    if _boot_cfg.engine_id == "pocket_tts" and is_model_installed("pocket_tts"):
        threading.Thread(
            target=PocketRuEngine.preload_imports,
            name="PocketBootPreload",
            daemon=True,
        ).start()
    apply_smooth_app_font(app, pixel_size=int(_boot_cfg.ui_font_size))
    set_language(_boot_cfg.ui_language)
    _boot_tokens = resolve_theme_tokens(
        _boot_cfg.theme_id,
        _boot_cfg.custom_accent,
        _boot_cfg.ui_font_size,
        _boot_cfg.ui_radius_scale,
    )
    set_active_tokens(_boot_tokens)
    _boot_arrow = ensure_combo_arrow_png("#475569" if _boot_tokens.is_light else "#94A3B8")
    _boot_has_wp = bool(_boot_cfg.bg_image_path and Path(_boot_cfg.bg_image_path).is_file())
    app.setStyleSheet(
        build_main_stylesheet(
            _boot_tokens,
            arrow_png_path=_boot_arrow,
            has_wallpaper=_boot_has_wp,
            card_opacity=_boot_cfg.bg_card_opacity,
        )
    )

    try:
        src_png = BASE_DIR / "icon" / "icon.png"
        src_mtime = src_png.stat().st_mtime if src_png.is_file() else 0.0
        if not ICON_PATH.exists() or src_mtime > ICON_PATH.stat().st_mtime:
            save_windows_ico(ICON_PATH)
    except Exception:
        pass

    app.setWindowIcon(make_qicon("active"))
    window = KokoroMainWindow(config=_boot_cfg, tokens=_boot_tokens)

    QLocalServer.removeServer(SINGLE_INSTANCE_KEY)
    server = QLocalServer(window)
    server.listen(SINGLE_INSTANCE_KEY)

    def _on_new_instance() -> None:
        sock = server.nextPendingConnection()
        if sock:
            sock.waitForReadyRead(100)
            sock.close()
        window._restore_from_tray()

    server.newConnection.connect(_on_new_instance)

    window.show()
    rc = app.exec()
    server.close()
    sys.exit(rc)


if __name__ == "__main__":
    main()
