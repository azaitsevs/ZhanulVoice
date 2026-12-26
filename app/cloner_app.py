from __future__ import annotations

import builtins
import ctypes
import os
import sys
import threading
from pathlib import Path
from typing import Optional

_ORIG_IMPORT = builtins.__import__

import numpy as np
import soundfile as sf
from PySide6.QtCore import QObject, QSize, Qt, Signal, Slot
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

builtins.__import__ = _ORIG_IMPORT

from app.audio_router import AudioRouter
from app.config import APP_DIR, APP_NAME, VOICE_MODELS_ROOT, AppConfig
from app.i18n import set_language, tr
from app.icons import (
    ensure_combo_arrow_png,
    make_qicon,
    make_ui_icon,
)
from app.pocket_engine import POCKET_CLONED_DIR, PocketRuEngine
from app.qwen_engine import QWEN_06B_MODELS_DIR, Qwen3TtsEngine
from app.theme import (
    ThemeTokens,
    build_main_stylesheet,
    resolve_theme_tokens,
    set_active_tokens,
    status_dot_style,
    status_text_style,
)
from app.ui_widgets import (
    FramelessResizeFilter,
    ModelSelectorComboBox,
    ModernTitleBar,
    apply_smooth_app_font,
    apply_win11_window_chrome,
    enable_crisp_windows_fontengine,
    install_scroll_wheel_guard,
    style_dialog_chrome,
)
from app.voice_fx import apply_voice_fx
from app.wallpaper import WallpaperWidget


class ClonerSignals(QObject):
    status = Signal(str, str)  # text, semantic kind (ok/speaking/warn/danger/secondary/muted)
    busy = Signal(bool)
    playing = Signal(bool)
    error = Signal(str)
    wav_ready = Signal(object, int)  # np.ndarray, sr


class VoiceClonerWindow(QMainWindow):
    """Standalone Russian Voice Cloning Studio powered by xVibePocketTTS & Qwen3-TTS."""

    def __init__(
        self,
        config: Optional[AppConfig] = None,
        tokens: Optional[ThemeTokens] = None,
    ):
        super().__init__()
        if config is None:
            self.config = AppConfig.load()
            set_language(self.config.ui_language)
        else:
            self.config = config
        self.pocket_engine = PocketRuEngine()
        self.qwen_06b_engine = Qwen3TtsEngine(
            models_dir=QWEN_06B_MODELS_DIR,
            engine_id="qwen3_tts_06b",
            display_name="Qwen3-TTS 0.6B",
        )
        self.qwen_engine = Qwen3TtsEngine()
        for eng in (self.pocket_engine, self.qwen_06b_engine, self.qwen_engine):
            eng.set_device(self.config.compute_device)
        self.engine = self.pocket_engine
        self.router = AudioRouter()
        self.signals = ClonerSignals()

        self._selected_src_path: Optional[Path] = None
        self._src_duration: float = 0.0
        self._last_wav: Optional[np.ndarray] = None
        self._last_sr: int = 24000
        self._is_busy: bool = False
        self._is_playing: bool = False
        if tokens is None:
            self._theme_tokens = resolve_theme_tokens(
                self.config.theme_id,
                self.config.custom_accent,
                self.config.ui_font_size,
                self.config.ui_radius_scale,
            )
            set_active_tokens(self._theme_tokens)
        else:
            self._theme_tokens = tokens
        t = self._theme_tokens

        self._ui_icons = {
            "play": make_ui_icon("play", t.text_primary, t.text_disabled),
            "stop": make_ui_icon("stop", t.danger_text, t.text_disabled),
            "refresh": make_ui_icon("refresh", t.text_secondary, t.text_disabled),
            "folder": make_ui_icon("folder", t.text_secondary, t.text_disabled),
            "plus": make_ui_icon("plus", t.text_primary, t.text_disabled),
            "trash": make_ui_icon("trash", t.danger_text, t.text_disabled),
            "headphones_white": make_ui_icon("headphones", "#FFFFFF", t.text_disabled),
        }

        self.setWindowTitle(f"{APP_NAME} Cloner")
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowMinMaxButtonsHint
            | Qt.WindowType.WindowSystemMenuHint
        )
        self.setMinimumSize(760, 620)
        self.resize(900, 760)
        self.setWindowIcon(make_qicon("cloner"))
        self._resize_filter = FramelessResizeFilter(self)

        self._build_ui()
        self._connect_signals()
        self._refresh_clones_list()

        # Preload xVibePocketTTS on GPU CUDA in background
        threading.Thread(target=self._load_model_bg, daemon=True).start()

    @staticmethod
    def _make_section_card(title: str, meta: str = "") -> tuple[QFrame, QVBoxLayout, QHBoxLayout]:
        card = QFrame()
        card.setObjectName("sectionCard")
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)

        hdr = QHBoxLayout()
        hdr.setContentsMargins(0, 0, 0, 0)
        hdr.setSpacing(8)
        title_lbl = QLabel(title)
        title_lbl.setObjectName("sectionTitle")
        hdr.addWidget(title_lbl)
        if meta:
            meta_lbl = QLabel(meta)
            meta_lbl.setObjectName("sectionMeta")
            hdr.addWidget(meta_lbl)
        hdr.addStretch(1)
        layout.addLayout(hdr)
        return card, layout, hdr

    def _build_ui(self) -> None:
        t = self._theme_tokens
        self._root_widget = WallpaperWidget()
        self._root_widget.setObjectName("centralRoot")
        self._root_widget.set_wallpaper(
            self.config.bg_image_path,
            fit_mode=self.config.bg_image_fit,
            dim_pct=self.config.bg_image_dim,
            blur_px=self.config.bg_image_blur,
            base_color=t.bg_canvas,
            scrim_color=t.bg_canvas,
        )
        self.setCentralWidget(self._root_widget)
        root_outer = QVBoxLayout(self._root_widget)
        root_outer.setContentsMargins(0, 0, 0, 0)
        root_outer.setSpacing(0)

        self.title_bar = ModernTitleBar(
            self,
            title=f"{APP_NAME} Cloner",
            nav_items=[
                (tr("cloner_nav_folder"), self._on_open_clones_dir),
                (tr("btn_refresh"), self._refresh_clones_list),
            ],
            on_language_selected=self._on_language_selected,
        )
        root_outer.addWidget(self.title_bar)

        main_layout = QVBoxLayout()
        main_layout.setContentsMargins(16, 12, 16, 10)
        main_layout.setSpacing(10)
        root_outer.addLayout(main_layout, 1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 2, 2)
        content_layout.setSpacing(10)

        # --- Card 1: Create New Cloned Voice ---
        create_card, create_layout, _ = self._make_section_card(
            tr("cloner_card_create"), "WAV, MP3, OGG, FLAC · 5–20 с чистой речи"
        )
        self._card_title_create = create_card.findChild(QLabel, "sectionTitle")
        cg = QGridLayout()
        cg.setContentsMargins(0, 0, 0, 0)
        cg.setHorizontalSpacing(10)
        cg.setVerticalSpacing(8)
        cg.setColumnStretch(1, 1)

        lbl_src = QLabel("Аудио-образец:")
        lbl_src.setObjectName("fieldLabel")
        cg.addWidget(lbl_src, 0, 0)

        self.src_file_lbl = QLabel("Файл не выбран — рекомендуется 5–20 с речи без музыки")
        self.src_file_lbl.setMinimumWidth(0)
        self.src_file_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.src_file_lbl.setStyleSheet(
            f"background-color: {t.bg_input}; border: 1px solid {t.border_default}; "
            f"border-radius: {t.radius_md}px; padding: 7px 12px; color: {t.text_secondary};"
        )
        cg.addWidget(self.src_file_lbl, 0, 1, 1, 3)

        self.btn_browse_src = QPushButton("Выбрать файл…")
        self.btn_browse_src.setIcon(self._ui_icons["folder"])
        self.btn_browse_src.setIconSize(QSize(14, 14))
        self.btn_browse_src.setMinimumHeight(34)
        self.btn_browse_src.clicked.connect(self._on_browse_source)
        lbl_src.setBuddy(self.btn_browse_src)
        cg.addWidget(self.btn_browse_src, 0, 4)

        lbl_name = QLabel("Название голоса:")
        lbl_name.setObjectName("fieldLabel")
        cg.addWidget(lbl_name, 1, 0)
        self.name_edit = QLineEdit()
        self.name_edit.setMinimumHeight(34)
        self.name_edit.setPlaceholderText("Например: Пудж, Снайпер, Мой голос…")
        lbl_name.setBuddy(self.name_edit)
        cg.addWidget(self.name_edit, 1, 1)

        lbl_frag = QLabel("Фрагмент:")
        lbl_frag.setObjectName("fieldLabel")
        cg.addWidget(lbl_frag, 1, 2)
        trim_row = QHBoxLayout()
        trim_row.setContentsMargins(0, 0, 0, 0)
        trim_row.setSpacing(6)
        self.spin_start = QDoubleSpinBox()
        self.spin_start.setMinimumHeight(34)
        self.spin_start.setRange(0.0, 3600.0)
        self.spin_start.setDecimals(1)
        self.spin_start.setSingleStep(0.5)
        self.spin_start.setPrefix("от ")
        self.spin_start.setSuffix(" с")
        lbl_frag.setBuddy(self.spin_start)
        trim_row.addWidget(self.spin_start)

        self.spin_end = QDoubleSpinBox()
        self.spin_end.setMinimumHeight(34)
        self.spin_end.setRange(0.0, 3600.0)
        self.spin_end.setDecimals(1)
        self.spin_end.setSingleStep(0.5)
        self.spin_end.setPrefix("до ")
        self.spin_end.setSuffix(" с")
        trim_row.addWidget(self.spin_end)
        cg.addLayout(trim_row, 1, 3, 1, 2)

        lbl_ref = QLabel("Текст образца:")
        lbl_ref.setObjectName("fieldLabel")
        cg.addWidget(lbl_ref, 2, 0)
        self.ref_text_edit = QLineEdit()
        self.ref_text_edit.setMinimumHeight(34)
        self.ref_text_edit.setPlaceholderText(
            "Необязательно — расшифровка фразы из образца улучшает качество Qwen3-TTS"
        )
        lbl_ref.setBuddy(self.ref_text_edit)
        cg.addWidget(self.ref_text_edit, 2, 1, 1, 4)

        self.chk_trim_silence = QCheckBox("Обрезать тишину по краям и выровнять громкость")
        self.chk_trim_silence.setChecked(True)
        cg.addWidget(self.chk_trim_silence, 3, 0, 1, 3)

        self.btn_save_clone = QPushButton("Сохранить клон")
        self.btn_save_clone.setIcon(self._ui_icons["plus"])
        self.btn_save_clone.setIconSize(QSize(13, 13))
        self.btn_save_clone.setMinimumHeight(34)
        self.btn_save_clone.clicked.connect(self._on_save_clone)
        cg.addWidget(self.btn_save_clone, 3, 3, 1, 2)

        create_layout.addLayout(cg)
        content_layout.addWidget(create_card)

        # --- Middle Row: Saved Clones Library + Synthesis Test ---
        mid = QHBoxLayout()
        mid.setSpacing(12)

        # Card 2: Saved Cloned Voices Library
        lib_card, lib_layout, lib_hdr = self._make_section_card(
            tr("cloner_card_lib"), "cloned_voices"
        )
        self._card_title_lib = lib_card.findChild(QLabel, "sectionTitle")
        self.btn_delete_all = QPushButton(tr("btn_delete_all_clones"))
        self.btn_delete_all.setObjectName("stopBtn")
        self.btn_delete_all.setIcon(self._ui_icons["trash"])
        self.btn_delete_all.setIconSize(QSize(13, 13))
        self.btn_delete_all.setMinimumHeight(28)
        self.btn_delete_all.setToolTip("Удалить все сохранённые клонированные голоса")
        self.btn_delete_all.clicked.connect(self._on_delete_all_clones)
        lib_hdr.addWidget(self.btn_delete_all)
        lib_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.clones_stack = QStackedWidget()
        self.clones_stack.setMinimumHeight(200)

        empty_panel = QFrame()
        empty_panel.setObjectName("insetPanel")
        empty_layout = QVBoxLayout(empty_panel)
        empty_layout.setContentsMargins(16, 20, 16, 20)
        empty_layout.setSpacing(6)
        empty_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        empty_title = QLabel("Клонов пока нет")
        empty_title.setObjectName("emptyTitle")
        empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(empty_title)

        empty_body = QLabel(
            "Выберите аудио-образец 5–20 с выше и нажмите «Сохранить клон», чтобы добавить первый голос."
        )
        empty_body.setObjectName("emptyBody")
        empty_body.setWordWrap(True)
        empty_body.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(empty_body)

        self.clones_list = QListWidget()
        self.clones_list.setAccessibleName("Список клонированных голосов")
        self.clones_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.clones_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.clones_list.currentRowChanged.connect(lambda _: self._update_clone_actions())

        self.clones_stack.addWidget(empty_panel)
        self.clones_stack.addWidget(self.clones_list)
        lib_layout.addWidget(self.clones_stack, 1)

        lib_btns = QHBoxLayout()
        lib_btns.setSpacing(6)
        self.btn_play_ref = QPushButton("Образец")
        self.btn_play_ref.setIcon(self._ui_icons["play"])
        self.btn_play_ref.setIconSize(QSize(13, 13))
        self.btn_play_ref.setMinimumHeight(34)
        self.btn_play_ref.setToolTip("Прослушать исходный образец голоса")
        self.btn_play_ref.clicked.connect(self._on_play_reference)
        lib_btns.addWidget(self.btn_play_ref)

        self.btn_open_dir = QPushButton("Папка")
        self.btn_open_dir.setIcon(self._ui_icons["folder"])
        self.btn_open_dir.setIconSize(QSize(14, 14))
        self.btn_open_dir.setMinimumHeight(34)
        self.btn_open_dir.setToolTip("Открыть папку cloned_voices")
        self.btn_open_dir.clicked.connect(self._on_open_clones_dir)
        lib_btns.addWidget(self.btn_open_dir)

        self.btn_refresh = QPushButton("")
        self.btn_refresh.setObjectName("iconBtn")
        self.btn_refresh.setIcon(self._ui_icons["refresh"])
        self.btn_refresh.setIconSize(QSize(15, 15))
        self.btn_refresh.setFixedSize(34, 34)
        self.btn_refresh.setAccessibleName("Обновить список клонов")
        self.btn_refresh.setToolTip("Обновить список сохранённых клонов")
        self.btn_refresh.clicked.connect(self._refresh_clones_list)
        lib_btns.addWidget(self.btn_refresh)

        self.btn_delete = QPushButton("Удалить")
        self.btn_delete.setObjectName("stopBtn")
        self.btn_delete.setIcon(self._ui_icons["trash"])
        self.btn_delete.setIconSize(QSize(14, 14))
        self.btn_delete.setMinimumHeight(34)
        self.btn_delete.clicked.connect(self._on_delete_clone)
        lib_btns.addWidget(self.btn_delete)
        lib_layout.addLayout(lib_btns)

        mid.addWidget(lib_card, 1)

        # Card 3: Test & Speak with Selected Clone
        test_card, tg, _ = self._make_section_card(
            tr("cloner_card_test"), "поддерживает +ударение"
        )
        self._card_title_test = test_card.findChild(QLabel, "sectionTitle")
        test_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.text_edit = QTextEdit()
        self.text_edit.setAccessibleName("Текст для проверки клонированного голоса")
        self.text_edit.setMinimumHeight(64)
        self.text_edit.setPlaceholderText(
            "Введите текст для проверки клонированного голоса…\n"
            "Можно ставить ударение знаком +, например: з+амок или зам+ок."
        )
        self.text_edit.setText("Привет! Это проверка моего нового клонированного голоса.")
        tg.addWidget(self.text_edit, 1)

        fx_grid = QGridLayout()
        fx_grid.setContentsMargins(0, 0, 0, 0)
        fx_grid.setHorizontalSpacing(10)
        fx_grid.setVerticalSpacing(6)
        fx_grid.setColumnStretch(1, 1)

        lbl_vol = QLabel("Громкость:")
        lbl_vol.setObjectName("fieldLabel")
        fx_grid.addWidget(lbl_vol, 0, 0)
        self.vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.vol_slider.setRange(20, 300)
        self.vol_slider.setValue(120)
        self.vol_slider.valueChanged.connect(lambda v: self.vol_lbl.setText(f"{v}%"))
        lbl_vol.setBuddy(self.vol_slider)
        fx_grid.addWidget(self.vol_slider, 0, 1)
        self.vol_lbl = QLabel("120%")
        self.vol_lbl.setObjectName("valueLabel")
        self.vol_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.vol_lbl.setMinimumWidth(56)
        fx_grid.addWidget(self.vol_lbl, 0, 2)

        lbl_spd = QLabel("Скорость:")
        lbl_spd.setObjectName("fieldLabel")
        fx_grid.addWidget(lbl_spd, 1, 0)
        self.speed_slider = QSlider(Qt.Orientation.Horizontal)
        self.speed_slider.setRange(60, 160)
        self.speed_slider.setValue(100)
        self.speed_slider.valueChanged.connect(lambda v: self.speed_lbl.setText(f"{v / 100:.2f}x"))
        lbl_spd.setBuddy(self.speed_slider)
        fx_grid.addWidget(self.speed_slider, 1, 1)
        self.speed_lbl = QLabel("1.00x")
        self.speed_lbl.setObjectName("valueLabel")
        self.speed_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.speed_lbl.setMinimumWidth(56)
        fx_grid.addWidget(self.speed_lbl, 1, 2)

        lbl_pit = QLabel("Высота тона:")
        lbl_pit.setObjectName("fieldLabel")
        fx_grid.addWidget(lbl_pit, 2, 0)
        self.pitch_slider = QSlider(Qt.Orientation.Horizontal)
        self.pitch_slider.setRange(-12, 12)
        self.pitch_slider.setValue(0)
        self.pitch_slider.valueChanged.connect(lambda v: self.pitch_lbl.setText(f"{v / 2:+.1f} пт"))
        lbl_pit.setBuddy(self.pitch_slider)
        fx_grid.addWidget(self.pitch_slider, 2, 1)
        self.pitch_lbl = QLabel("+0.0 пт")
        self.pitch_lbl.setObjectName("valueLabel")
        self.pitch_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.pitch_lbl.setMinimumWidth(56)
        fx_grid.addWidget(self.pitch_lbl, 2, 2)

        lbl_gn = QLabel("Усиление:")
        lbl_gn.setObjectName("fieldLabel")
        fx_grid.addWidget(lbl_gn, 3, 0)
        self.gain_db_slider = QSlider(Qt.Orientation.Horizontal)
        self.gain_db_slider.setRange(-12, 30)
        self.gain_db_slider.setValue(0)
        self.gain_db_slider.valueChanged.connect(lambda v: self.gain_db_lbl.setText(f"{v:+d} дБ"))
        lbl_gn.setBuddy(self.gain_db_slider)
        fx_grid.addWidget(self.gain_db_slider, 3, 1)
        self.gain_db_lbl = QLabel("+0 дБ")
        self.gain_db_lbl.setObjectName("valueLabel")
        self.gain_db_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.gain_db_lbl.setMinimumWidth(56)
        fx_grid.addWidget(self.gain_db_lbl, 3, 2)

        lbl_tmp = QLabel("Температура:")
        lbl_tmp.setObjectName("fieldLabel")
        fx_grid.addWidget(lbl_tmp, 4, 0)
        self.temp_slider = QSlider(Qt.Orientation.Horizontal)
        self.temp_slider.setRange(10, 120)
        self.temp_slider.setValue(int(round(self.config.temperature * 100)))
        self.temp_slider.setToolTip(
            "Ниже (0.20–0.40) — чётче дикция; выше (0.60–0.90) — живее интонация"
        )
        self.temp_slider.valueChanged.connect(lambda v: self.temp_lbl.setText(f"{v / 100:.2f}"))
        lbl_tmp.setBuddy(self.temp_slider)
        fx_grid.addWidget(self.temp_slider, 4, 1)
        self.temp_lbl = QLabel(f"{self.config.temperature:.2f}")
        self.temp_lbl.setObjectName("valueLabel")
        self.temp_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.temp_lbl.setMinimumWidth(56)
        fx_grid.addWidget(self.temp_lbl, 4, 2)

        lbl_eng = QLabel("Движок:")
        lbl_eng.setObjectName("fieldLabel")
        fx_grid.addWidget(lbl_eng, 5, 0)
        self.engine_combo = ModelSelectorComboBox()
        self.engine_combo.setMinimumHeight(34)
        self.engine_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.engine_combo.setMinimumContentsLength(10)
        self.engine_combo.addItem("Medium (xVibePocketTTS) · CPU / GPU · RECOMMENDED", "pocket_tts")
        if self.qwen_06b_engine.is_installed():
            self.engine_combo.addItem("Medium (Qwen3-TTS 0.6B) · CPU / GPU", "qwen3_tts_06b")
        if self.qwen_engine.is_installed():
            self.engine_combo.addItem("Slow (Qwen3-TTS 1.7B) · CPU / GPU", "qwen3_tts")
        self.engine_combo.currentIndexChanged.connect(self._on_engine_changed)
        lbl_eng.setBuddy(self.engine_combo)
        fx_grid.addWidget(self.engine_combo, 5, 1, 1, 2)

        lbl_dev = QLabel("Режим:")
        lbl_dev.setObjectName("fieldLabel")
        fx_grid.addWidget(lbl_dev, 6, 0)
        self.device_combo = ModelSelectorComboBox()
        self.device_combo.setMinimumHeight(34)
        self.device_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.device_combo.setMinimumContentsLength(8)
        self.device_combo.addItem("GPU (CUDA)", "gpu")
        self.device_combo.addItem("CPU (0 VRAM)", "cpu")
        d_idx = self.device_combo.findData(self.config.compute_device)
        if d_idx >= 0:
            self.device_combo.setCurrentIndex(d_idx)
        self.device_combo.currentIndexChanged.connect(self._on_device_changed)
        lbl_dev.setBuddy(self.device_combo)
        fx_grid.addWidget(self.device_combo, 6, 1, 1, 2)
        tg.addLayout(fx_grid)

        act_row1 = QHBoxLayout()
        act_row1.setSpacing(8)
        self.btn_test_ears = QPushButton("В наушники")
        self.btn_test_ears.setObjectName("primaryBtn")
        self.btn_test_ears.setIcon(self._ui_icons["headphones_white"])
        self.btn_test_ears.setIconSize(QSize(14, 14))
        self.btn_test_ears.setMinimumHeight(38)
        self.btn_test_ears.clicked.connect(lambda: self._run_synth(to_mic=False))
        act_row1.addWidget(self.btn_test_ears, 1)

        self.btn_test_mic = QPushButton("В ZhanulMicro")
        self.btn_test_mic.setIcon(self._ui_icons["play"])
        self.btn_test_mic.setIconSize(QSize(13, 13))
        self.btn_test_mic.setMinimumHeight(38)
        self.btn_test_mic.clicked.connect(lambda: self._run_synth(to_mic=True))
        act_row1.addWidget(self.btn_test_mic, 1)
        tg.addLayout(act_row1)

        act_row2 = QHBoxLayout()
        act_row2.setSpacing(8)
        self.btn_save_wav = QPushButton("Сохранить WAV…")
        self.btn_save_wav.setMinimumHeight(34)
        self.btn_save_wav.setEnabled(False)
        self.btn_save_wav.clicked.connect(self._on_export_wav)
        act_row2.addWidget(self.btn_save_wav, 1)

        self.btn_stop = QPushButton("Стоп")
        self.btn_stop.setObjectName("stopBtn")
        self.btn_stop.setIcon(self._ui_icons["stop"])
        self.btn_stop.setIconSize(QSize(12, 12))
        self.btn_stop.setMinimumHeight(34)
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self._on_stop_clicked)
        act_row2.addWidget(self.btn_stop)
        tg.addLayout(act_row2)

        mid.addWidget(test_card, 1)
        content_layout.addLayout(mid, 1)

        scroll.setWidget(content)
        main_layout.addWidget(scroll, 1)

        # --- Footer Status Strip ---
        footer_frame = QFrame()
        footer_frame.setObjectName("footerBar")
        footer = QHBoxLayout(footer_frame)
        footer.setContentsMargins(2, 8, 2, 0)
        footer.setSpacing(8)

        self.status_dot = QLabel("●")
        self.status_dot.setStyleSheet(status_dot_style("muted"))
        footer.addWidget(self.status_dot)

        self.status_lbl = QLabel("Загрузка xVibePocketTTS…")
        self.status_lbl.setStyleSheet(status_text_style("secondary"))
        self.status_lbl.setMinimumWidth(0)
        self.status_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        footer.addWidget(self.status_lbl, 1)

        hint_lbl = QLabel(f"Новые клоны появятся в {APP_NAME} после обновления списка голосов")
        hint_lbl.setObjectName("sectionMeta")
        footer.addWidget(hint_lbl)
        main_layout.addWidget(footer_frame)

        self._configure_tab_order()
        self._wheel_guard = install_scroll_wheel_guard(self)

    def _configure_tab_order(self) -> None:
        order = [
            self.btn_browse_src,
            self.name_edit,
            self.spin_start,
            self.spin_end,
            self.ref_text_edit,
            self.chk_trim_silence,
            self.btn_save_clone,
            self.clones_list,
            self.btn_play_ref,
            self.btn_open_dir,
            self.btn_refresh,
            self.btn_delete,
            self.text_edit,
            self.vol_slider,
            self.speed_slider,
            self.pitch_slider,
            self.gain_db_slider,
            self.temp_slider,
            self.engine_combo,
            self.device_combo,
            self.btn_test_ears,
            self.btn_test_mic,
            self.btn_save_wav,
            self.btn_stop,
        ]
        for a, b in zip(order, order[1:]):
            QWidget.setTabOrder(a, b)

    def _connect_signals(self) -> None:
        self.signals.status.connect(self._on_status)
        self.signals.busy.connect(self._on_busy)
        self.signals.playing.connect(self._on_playing)
        self.signals.error.connect(lambda msg: QMessageBox.warning(self, "Ошибка", msg))
        self.signals.wav_ready.connect(self._on_wav_ready)

    @Slot(str, str)
    def _on_status(self, text: str, kind: str) -> None:
        self.status_lbl.setText(text)
        self.status_lbl.setToolTip(text)
        self.status_lbl.setStyleSheet(status_text_style(kind))
        dot_kind = kind if kind in ("ok", "warn", "danger", "speaking") else "muted"
        self.status_dot.setStyleSheet(status_dot_style(dot_kind))

    @Slot(bool)
    def _on_busy(self, is_busy: bool) -> None:
        self._is_busy = is_busy
        self.btn_test_ears.setEnabled(not is_busy)
        self.btn_test_mic.setEnabled(not is_busy)
        self._update_stop_button()

    @Slot(bool)
    def _on_playing(self, is_playing: bool) -> None:
        self._is_playing = is_playing
        self._update_stop_button()

    def _update_stop_button(self) -> None:
        self.btn_stop.setEnabled(self._is_busy or self._is_playing)

    @Slot()
    def _on_stop_clicked(self) -> None:
        self.router.stop_all()
        self._is_playing = False
        self._update_stop_button()
        self.signals.status.emit("Воспроизведение остановлено", "warn")

    def _update_clone_actions(self) -> None:
        has_sel = self._selected_clone() is not None
        self.btn_play_ref.setEnabled(has_sel)
        self.btn_delete.setEnabled(has_sel)
        if hasattr(self, "btn_delete_all"):
            self.btn_delete_all.setEnabled(self.clones_list.count() > 0)

    @Slot(object, int)
    def _on_wav_ready(self, wav: np.ndarray, sr: int) -> None:
        self._last_wav = wav
        self._last_sr = sr
        self.btn_save_wav.setEnabled(wav is not None and wav.size > 0)

    def _load_model_bg(self) -> None:
        try:
            self.engine.load(
                progress_cb=lambda m: self.signals.status.emit(m, "secondary")
            )
            self.signals.status.emit(
                f"xVibePocketTTS готов ({self.engine.active_provider})", "ok"
            )
        except Exception as exc:
            self.signals.status.emit(f"Ошибка загрузки: {exc}", "danger")

    @Slot()
    def _on_engine_changed(self) -> None:
        eng_id = str(self.engine_combo.currentData() or "pocket_tts")
        if eng_id == "qwen3_tts_06b":
            if self.qwen_engine.is_ready:
                threading.Thread(target=self.qwen_engine.unload, daemon=True).start()
            self.engine = self.qwen_06b_engine
            self.signals.status.emit(
                "Выбран Qwen3-TTS 0.6B (загрузится при первом тесте)", "secondary"
            )
        elif eng_id == "qwen3_tts":
            if self.qwen_06b_engine.is_ready:
                threading.Thread(target=self.qwen_06b_engine.unload, daemon=True).start()
            self.engine = self.qwen_engine
            self.signals.status.emit(
                "Выбран Qwen3-TTS 1.7B (загрузится при первом тесте)", "secondary"
            )
        else:
            for qeng in (self.qwen_06b_engine, self.qwen_engine):
                if qeng.is_ready:
                    threading.Thread(target=qeng.unload, daemon=True).start()
            self.engine = self.pocket_engine
            self.signals.status.emit(
                f"Выбран xVibePocketTTS ({self.pocket_engine.active_provider})", "ok"
            )

    @Slot()
    def _on_device_changed(self) -> None:
        dev = str(self.device_combo.currentData() or "gpu")
        label = "GPU CUDA" if dev == "gpu" else "CPU"
        self.signals.status.emit(f"Переключение на {label}…", "secondary")

        def _apply() -> None:
            for eng in (self.pocket_engine, self.qwen_06b_engine, self.qwen_engine):
                eng.set_device(dev)
            self.signals.status.emit(f"Режим вычислений: {self.engine.active_provider}", "ok")

        threading.Thread(target=_apply, daemon=True).start()

    @Slot()
    def _on_browse_source(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Выберите аудиофайл с голосом для клонирования",
            str(Path.home()),
            "Аудиофайлы (*.wav *.mp3 *.ogg *.flac *.aiff);;Все файлы (*.*)",
        )
        if not path:
            return
        p = Path(path)
        try:
            info = sf.info(str(p))
            dur = float(info.duration)
        except Exception as exc:
            QMessageBox.warning(self, "Ошибка файла", f"Не удалось прочитать аудиофайл:\n{exc}")
            return

        self._selected_src_path = p
        self._src_duration = dur
        self.src_file_lbl.setText(f"{p.name}  ({dur:.1f} с)")
        self.src_file_lbl.setToolTip(str(p))
        t = self._theme_tokens
        self.src_file_lbl.setStyleSheet(
            f"background-color: {t.bg_input}; border: 1px solid {t.border_default}; "
            f"border-radius: {t.radius_md}px; padding: 7px 12px; color: {t.text_primary};"
        )
        if not self.name_edit.text().strip():
            self.name_edit.setText(p.stem)
        self.spin_start.setMaximum(max(0.0, dur))
        self.spin_end.setMaximum(max(0.0, dur))
        self.spin_start.setValue(0.0)
        self.spin_end.setValue(min(dur, 20.0))

    @Slot()
    def _on_save_clone(self) -> None:
        if self._selected_src_path is None:
            QMessageBox.information(self, "Выберите файл", "Сначала выберите аудиофайл-образец.")
            return
        voice_name = self.name_edit.text().strip() or self._selected_src_path.stem
        try:
            out_path, dur = PocketRuEngine.save_cloned_voice_sample(
                self._selected_src_path,
                voice_name=voice_name,
                start_sec=self.spin_start.value(),
                end_sec=self.spin_end.value(),
                trim_silence=self.chk_trim_silence.isChecked(),
                dst_dir=POCKET_CLONED_DIR,
            )
            ref_txt = self.ref_text_edit.text().strip()
            txt_path = out_path.with_suffix(".txt")
            if ref_txt:
                txt_path.write_text(ref_txt, encoding="utf-8")
            elif txt_path.exists():
                txt_path.unlink(missing_ok=True)
            self._refresh_clones_list(select_name=out_path.stem)
            self.signals.status.emit(
                f"Клон «{out_path.stem}» ({dur:.1f} с) сохранён",
                "ok",
            )
        except Exception as exc:
            QMessageBox.warning(self, "Ошибка сохранения", str(exc))

    def _refresh_clones_list(self, select_name: Optional[str] = None) -> None:
        POCKET_CLONED_DIR.mkdir(parents=True, exist_ok=True)
        self.clones_list.clear()

        for ext in ("*.wav", "*.mp3", "*.ogg", "*.flac", "*.safetensors"):
            for p in sorted(POCKET_CLONED_DIR.glob(ext)):
                if p.name.startswith("."):
                    continue
                dur_txt = ""
                if p.suffix.lower() != ".safetensors":
                    try:
                        dur_txt = f" ({sf.info(str(p)).duration:.1f} с)"
                    except Exception:
                        pass
                display = f"{p.stem}{dur_txt}"
                item = QListWidgetItem(display)
                item.setToolTip(f"{display}\n{p}")
                item.setData(Qt.ItemDataRole.UserRole, (f"clone:{p.stem}", str(p)))
                self.clones_list.addItem(item)
                if select_name and p.stem == select_name:
                    self.clones_list.setCurrentItem(item)

        if self.clones_list.count() > 0:
            if self.clones_list.currentRow() < 0:
                self.clones_list.setCurrentRow(0)
            self.clones_stack.setCurrentIndex(1)
        else:
            self.clones_stack.setCurrentIndex(0)
        self._update_clone_actions()

    def _selected_clone(self) -> Optional[tuple[str, Path]]:
        item = self.clones_list.currentItem()
        if item is None:
            return None
        key, p_str = item.data(Qt.ItemDataRole.UserRole)
        return key, Path(p_str)

    @Slot()
    def _on_play_reference(self) -> None:
        sel = self._selected_clone()
        if not sel:
            return
        _, path = sel
        if path.suffix.lower() == ".safetensors":
            QMessageBox.information(
                self,
                "Вектор голоса",
                "Файл .safetensors не содержит исходного аудио — нажмите «В наушники», чтобы прослушать синтез.",
            )
            return
        try:
            data, sr = sf.read(str(path), dtype="float32", always_2d=True)
            mono = np.mean(data, axis=1)
            vol = self.vol_slider.value() / 100.0

            def _play_ref() -> None:
                self.signals.playing.emit(True)
                try:
                    self.router.play(
                        audio=mono,
                        sample_rate=int(sr),
                        mic_device_name="",
                        mic_volume=0.0,
                        monitor_enabled=True,
                        monitor_device_name=self.config.monitor_device,
                        monitor_volume=vol,
                    )
                finally:
                    self.signals.playing.emit(False)

            threading.Thread(target=_play_ref, daemon=True).start()
        except Exception as exc:
            QMessageBox.warning(self, "Ошибка", str(exc))

    @Slot()
    def _on_open_clones_dir(self) -> None:
        POCKET_CLONED_DIR.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(POCKET_CLONED_DIR))
        except Exception:
            pass

    @Slot()
    def _on_delete_all_clones(self) -> None:
        files = PocketRuEngine.list_all_cloned_voice_files()
        if not files:
            return
        box = QMessageBox(self)
        box.setWindowTitle(tr("btn_delete_all_clones"))
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(f"Удалить все клонированные голоса ({len(files)} шт.)?")
        box.setInformativeText(
            "Все клонированные голоса, текстовые расшифровки и кэш-файлы будут удалены безвозвратно. Встроенные голоса останутся."
        )
        btn_cancel = box.addButton("Отмена", QMessageBox.ButtonRole.RejectRole)
        btn_del = box.addButton("Удалить все", QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(btn_cancel)
        box.setEscapeButton(btn_cancel)
        style_dialog_chrome(box)
        box.exec()
        if box.clickedButton() != btn_del:
            return
        removed = PocketRuEngine.delete_all_cloned_voices()
        self.pocket_engine.clear_voice_cache()
        self.qwen_06b_engine.clear_voice_cache()
        self.qwen_engine.clear_voice_cache()
        self._refresh_clones_list()
        self.signals.status.emit(f"Удалено клонов: {removed}", "secondary")

    @Slot()
    def _on_delete_clone(self) -> None:
        sel = self._selected_clone()
        if not sel:
            return
        _, path = sel
        box = QMessageBox(self)
        box.setWindowTitle("Удалить клон голоса?")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(f"Удалить голос «{path.stem}»?")
        box.setInformativeText("Файл образца и его текстовая расшифровка будут удалены с диска.")
        btn_cancel = box.addButton("Отмена", QMessageBox.ButtonRole.RejectRole)
        btn_del = box.addButton("Удалить клон", QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(btn_cancel)
        box.setEscapeButton(btn_cancel)
        style_dialog_chrome(box)
        box.exec()
        if box.clickedButton() == btn_del:
            try:
                path.unlink(missing_ok=True)
                path.with_suffix(".txt").unlink(missing_ok=True)
                self._refresh_clones_list()
                self.signals.status.emit(f"Клон «{path.stem}» удалён", "secondary")
            except Exception as exc:
                QMessageBox.warning(self, "Ошибка", str(exc))

    def _run_synth(self, to_mic: bool) -> None:
        sel = self._selected_clone()
        if not sel:
            QMessageBox.information(
                self,
                "Нет выбранного клона",
                "Сначала создайте клон голоса выше или выберите его в списке слева.",
            )
            return
        text = self.text_edit.toPlainText().strip()
        if not text:
            return

        voice_key, _ = sel
        vol = self.vol_slider.value() / 100.0
        speed = self.speed_slider.value() / 100.0
        pitch = self.pitch_slider.value() / 2.0
        gain_db = float(self.gain_db_slider.value())
        temp_val = self.temp_slider.value() / 100.0
        self.router.update_settings(
            mic_device_name=self.config.mic_device if to_mic else "",
            mic_volume=vol if to_mic else 0.0,
            voice_gain_db=gain_db,
            monitor_enabled=True,
            monitor_device_name=self.config.monitor_device,
            monitor_volume=vol,
        )

        self.signals.busy.emit(True)
        self.signals.status.emit("Синтез клонированного голоса…", "speaking")

        def _worker() -> None:
            try:
                if not self.engine.is_ready:
                    self.engine.load(
                        progress_cb=lambda m: self.signals.status.emit(m, "secondary")
                    )
                parts = []
                sr_out = 24000
                for wav, sr in self.engine.synthesize_stream(
                    text,
                    voice=voice_key,
                    speed=speed,
                    expand_slang=False,
                    temperature=temp_val,
                ):
                    sr_out = sr
                    if abs(pitch) >= 0.05:
                        wav = apply_voice_fx(wav, sr, pitch_semitones=pitch)
                    parts.append(wav)
                if not parts:
                    self.signals.status.emit("Пустой результат синтеза", "danger")
                    return
                full = np.concatenate(parts)
                self.signals.wav_ready.emit(full, sr_out)
                self.signals.status.emit(
                    "Воспроизведение в ZhanulMicro…" if to_mic else "Воспроизведение в наушниках…",
                    "speaking",
                )
                self.signals.playing.emit(True)
                self.router.play(
                    full,
                    sr_out,
                    mic_device_name=self.config.mic_device if to_mic else "",
                    mic_volume=vol if to_mic else 0.0,
                    monitor_enabled=True,
                    monitor_device_name=self.config.monitor_device,
                    monitor_volume=vol,
                )
                self.signals.status.emit(
                    f"Готово ({len(full) / sr_out:.2f} с, {self.engine.active_provider})",
                    "ok",
                )
            except Exception as exc:
                self.signals.error.emit(str(exc))
                self.signals.status.emit(f"Ошибка: {exc}", "danger")
            finally:
                self.signals.playing.emit(False)
                self.signals.busy.emit(False)

        threading.Thread(target=_worker, daemon=True).start()

    @Slot()
    def _on_export_wav(self) -> None:
        if self._last_wav is None or self._last_wav.size == 0:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Сохранить озвучку в WAV", str(Path.home() / "voice_clone.wav"), "WAV (*.wav)"
        )
        if not path:
            return
        try:
            sf.write(path, self._last_wav, self._last_sr, subtype="PCM_16")
            self.signals.status.emit(f"Сохранено: {Path(path).name}", "ok")
        except Exception as exc:
            QMessageBox.warning(self, "Ошибка сохранения", str(exc))

    @Slot(str)
    def _on_language_selected(self, lang_code: str) -> None:
        self.config.ui_language = set_language(lang_code)
        self.config.save()
        self.title_bar.set_nav_labels(
            [tr("cloner_nav_folder"), tr("btn_refresh")], lang_code=self.config.ui_language
        )
        if getattr(self, "_card_title_create", None) is not None:
            self._card_title_create.setText(tr("cloner_card_create"))
        if getattr(self, "_card_title_lib", None) is not None:
            self._card_title_lib.setText(tr("cloner_card_lib"))
        if getattr(self, "_card_title_test", None) is not None:
            self._card_title_test.setText(tr("cloner_card_test"))
        self.btn_save_clone.setText(tr("cloner_btn_save"))
        self.btn_play_ref.setText(tr("cloner_btn_sample"))
        self.btn_open_dir.setText(tr("btn_folder"))
        self.btn_delete.setText(tr("cloner_btn_delete"))
        if hasattr(self, "btn_delete_all"):
            self.btn_delete_all.setText(tr("btn_delete_all_clones"))
        self.btn_test_ears.setText(tr("cloner_btn_ears"))
        self.btn_test_mic.setText(tr("cloner_btn_mic"))
        self.btn_save_wav.setText(tr("cloner_btn_export"))
        self.btn_stop.setText(tr("btn_stop"))

    def showEvent(self, event) -> None:
        super().showEvent(event)
        apply_win11_window_chrome(
            int(self.winId()),
            is_light=self._theme_tokens.is_light,
            border_hex=self._theme_tokens.border_default,
        )

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if hasattr(self, "title_bar") and event.type() == event.Type.WindowStateChange:
            self.title_bar.sync_maximize_icon()

    def closeEvent(self, event) -> None:
        self.router.shutdown()
        event.accept()


def main() -> None:
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("HF_HOME", str(VOICE_MODELS_ROOT / ".hf_cache"))
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    enable_crisp_windows_fontengine()

    if sys.stdout is None or sys.stderr is None:
        try:
            log_file = open(APP_DIR / "zhanulvoice_cloner.log", "a", encoding="utf-8", buffering=1)
            if sys.stdout is None:
                sys.stdout = log_file
            if sys.stderr is None:
                sys.stderr = log_file
        except Exception:
            pass

    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "ZhanulVoice.Cloner.App.1"
        )
    except Exception:
        pass

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName(f"{APP_NAME} Cloner")
    _cfg = AppConfig.load()
    apply_smooth_app_font(app, pixel_size=int(_cfg.ui_font_size))
    set_language(_cfg.ui_language)
    _tok = resolve_theme_tokens(
        _cfg.theme_id, _cfg.custom_accent, _cfg.ui_font_size, _cfg.ui_radius_scale
    )
    set_active_tokens(_tok)
    _arrow = ensure_combo_arrow_png("#475569" if _tok.is_light else "#94A3B8")
    _has_wp = bool(_cfg.bg_image_path and Path(_cfg.bg_image_path).is_file())
    app.setStyleSheet(
        build_main_stylesheet(
            _tok,
            arrow_png_path=_arrow,
            has_wallpaper=_has_wp,
            card_opacity=_cfg.bg_card_opacity,
        )
    )

    app.setWindowIcon(make_qicon("cloner"))
    win = VoiceClonerWindow(config=_cfg, tokens=_tok)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
