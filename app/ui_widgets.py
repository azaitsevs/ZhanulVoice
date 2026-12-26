"""Modern frameless Windows titlebar (Antigravity-style) and live audio-reactive neon wave widget."""
from __future__ import annotations

import ctypes
import math
import os
import re
import sys
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QEvent, QObject, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSlider,
    QStyle,
    QStyleOptionComboBox,
    QStyleOptionViewItem,
    QStylePainter,
    QStyledItemDelegate,
    QWidget,
)

from app.i18n import LANGUAGES, get_language_display_name, tr
from app.icons import make_ui_icon, make_wave_logo_icon
from app.theme import ThemeTokens, get_active_tokens

_LOADED_UI_FONT_FAMILY: Optional[str] = None


def _ensure_bundled_inter_font() -> str:
    """Load bundled Inter variable font (Cyrillic + Latin + Czech/Slovak) once per process."""
    global _LOADED_UI_FONT_FAMILY
    if _LOADED_UI_FONT_FAMILY is not None:
        return _LOADED_UI_FONT_FAMILY
    candidates = [
        Path(__file__).resolve().parent / "fonts" / "Inter-Variable.ttf",
    ]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.insert(0, Path(meipass) / "app" / "fonts" / "Inter-Variable.ttf")
    for p in candidates:
        if p.is_file():
            fid = QFontDatabase.addApplicationFont(str(p))
            if fid >= 0:
                fams = QFontDatabase.applicationFontFamilies(fid)
                if fams:
                    _LOADED_UI_FONT_FAMILY = fams[0]
                    return _LOADED_UI_FONT_FAMILY
    _LOADED_UI_FONT_FAMILY = "Segoe UI"
    return _LOADED_UI_FONT_FAMILY


def enable_crisp_windows_fontengine() -> None:
    """Enable Qt6 FreeType font engine on Windows (must be called BEFORE QApplication).

    Paired with Inter + PreferNoHinting (and zero `font-family` QSS overrides), this renders
    smooth, rounded Chromium/Antigravity-grade typography with zero jagged pixel stairs.
    """
    if os.name == "nt" and not os.environ.get("QT_QPA_PLATFORM"):
        os.environ["QT_QPA_PLATFORM"] = "windows:fontengine=freetype"


def apply_smooth_app_font(app: QApplication, pixel_size: int = 13) -> None:
    """Configure crisp, rounded Inter typography with PreferNoHinting (no bytecode grid stairs)."""
    family = _ensure_bundled_inter_font()
    font = QFont(family)
    if pixel_size and pixel_size > 0:
        font.setPixelSize(int(pixel_size))
    font.setWeight(QFont.Weight.Normal)
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    font.setStyleStrategy(
        QFont.StyleStrategy.PreferAntialias | QFont.StyleStrategy.PreferQuality
    )
    app.setFont(font)


def style_dialog_chrome(dlg: QWidget, is_light: Optional[bool] = None) -> None:
    """Apply matching Win11 dark/light DWM titlebar to QMessageBox / QInputDialog."""
    t = get_active_tokens()
    light = t.is_light if is_light is None else bool(is_light)
    try:
        dlg.winId()
        apply_win11_window_chrome(int(dlg.winId()), is_light=light, border_hex=t.border_default)
    except Exception:
        pass


def apply_win11_window_chrome(hwnd: int, *, is_light: bool = False, border_hex: str = "") -> None:
    """Apply native Windows 11 rounded corners, dark frame shadow, and subtle border via DWM."""
    if not hwnd:
        return
    try:
        dwmapi = ctypes.windll.dwmapi
        # DWMWA_USE_IMMERSIVE_DARK_MODE = 20
        dark = ctypes.c_int(0 if is_light else 1)
        dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd), 20, ctypes.byref(dark), ctypes.sizeof(dark)
        )
        # DWMWA_WINDOW_CORNER_PREFERENCE = 33 -> DWMWCP_ROUND = 2
        corner = ctypes.c_int(2)
        dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd), 33, ctypes.byref(corner), ctypes.sizeof(corner)
        )
        # DWMWA_BORDER_COLOR = 34 (COLORREF = 0x00BBGGRR)
        if border_hex and len(border_hex.lstrip("#")) == 6:
            h = border_hex.lstrip("#")
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
            colorref = ctypes.c_uint32((b << 16) | (g << 8) | r)
            dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd), 34, ctypes.byref(colorref), ctypes.sizeof(colorref)
            )
    except Exception:
        pass


class FramelessResizeFilter(QObject):
    """Enables smooth native 8-edge window resizing on frameless Qt6 windows via startSystemResize."""

    MARGIN = 6

    def __init__(self, window: QMainWindow):
        super().__init__(window)
        self._win = window
        self._win.setMouseTracking(True)
        self._win.installEventFilter(self)

    def _edges_for_pos(self, pos: QPointF) -> Qt.Edge:
        if self._win.isMaximized():
            return Qt.Edge(0)
        x = pos.x()
        y = pos.y()
        w = self._win.width()
        h = self._win.height()
        m = self.MARGIN
        edges = Qt.Edge(0)
        if x <= m:
            edges |= Qt.Edge.LeftEdge
        elif x >= w - m:
            edges |= Qt.Edge.RightEdge
        if y <= m:
            edges |= Qt.Edge.TopEdge
        elif y >= h - m:
            edges |= Qt.Edge.BottomEdge
        return edges

    @staticmethod
    def _cursor_for_edges(edges: Qt.Edge):
        left = bool(edges & Qt.Edge.LeftEdge)
        right = bool(edges & Qt.Edge.RightEdge)
        top = bool(edges & Qt.Edge.TopEdge)
        bottom = bool(edges & Qt.Edge.BottomEdge)
        if (left and top) or (right and bottom):
            return Qt.CursorShape.SizeFDiagCursor
        if (right and top) or (left and bottom):
            return Qt.CursorShape.SizeBDiagCursor
        if left or right:
            return Qt.CursorShape.SizeHorCursor
        if top or bottom:
            return Qt.CursorShape.SizeVerCursor
        return None

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is not self._win:
            return False
        etype = event.type()
        if etype == QEvent.Type.HoverMove:
            edges = self._edges_for_pos(event.position())
            cur = self._cursor_for_edges(edges)
            if cur is not None:
                self._win.setCursor(cur)
            else:
                self._win.unsetCursor()
        elif etype == QEvent.Type.MouseButtonPress and isinstance(event, QMouseEvent):
            if event.button() == Qt.MouseButton.LeftButton:
                edges = self._edges_for_pos(event.position())
                if edges != Qt.Edge(0):
                    wh = self._win.windowHandle()
                    if wh is not None:
                        wh.startSystemResize(edges)
                        return True
        return False


class ModernTitleBar(QWidget):
    """Sleek seamless dark/light titlebar inspired by Antigravity (Screenshot 3)."""

    def __init__(
        self,
        window: QMainWindow,
        title: str = "KokoroVoice",
        nav_items: Optional[list[tuple[str, Callable[[], None]]]] = None,
        on_language_selected: Optional[Callable[[str], None]] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._win = window
        self._nav_buttons: list[QPushButton] = []
        self._on_language_selected = on_language_selected
        self.setObjectName("modernTitleBar")
        self.setFixedHeight(40)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 5, 8, 3)
        layout.setSpacing(4)

        self.logo_lbl = QLabel()
        self.logo_lbl.setFixedSize(18, 18)
        self.logo_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout.addWidget(self.logo_lbl)
        layout.addSpacing(4)

        self.title_lbl = QLabel(title)
        self.title_lbl.setObjectName("titleBarAppTitle")
        self.title_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout.addWidget(self.title_lbl)

        if nav_items:
            layout.addSpacing(12)
            for label, cb in nav_items:
                btn = QPushButton(label)
                btn.setObjectName("titleNavBtn")
                btn.setFixedHeight(26)
                btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn.clicked.connect(cb)
                self._nav_buttons.append(btn)
                layout.addWidget(btn)

        self.btn_lang: Optional[QPushButton] = None
        if on_language_selected is not None:
            layout.addSpacing(4)
            self.btn_lang = QPushButton(get_language_display_name())
            self.btn_lang.setObjectName("titleNavBtn")
            self.btn_lang.setFixedHeight(26)
            self.btn_lang.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.btn_lang.setToolTip("Language / Язык интерфейса")
            self._lang_menu = QMenu(self)
            for code, native_name in LANGUAGES:
                act = self._lang_menu.addAction(native_name)
                act.triggered.connect(lambda checked=False, c=code: self._select_lang(c))
            self.btn_lang.clicked.connect(self._popup_lang_menu)
            layout.addWidget(self.btn_lang)

        layout.addStretch(1)

        from app.i18n import tr

        self.btn_min = QPushButton("")
        self.btn_min.setObjectName("titleWinBtn")
        self.btn_min.setFixedSize(38, 30)
        self.btn_min.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_min.setToolTip(tr("win_minimize"))
        self.btn_min.clicked.connect(self._win.showMinimized)
        layout.addWidget(self.btn_min)

        self.btn_max = QPushButton("")
        self.btn_max.setObjectName("titleWinBtn")
        self.btn_max.setFixedSize(38, 30)
        self.btn_max.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_max.setToolTip(tr("win_maximize"))
        self.btn_max.clicked.connect(self._toggle_maximize)
        layout.addWidget(self.btn_max)

        self.btn_close = QPushButton("")
        self.btn_close.setObjectName("titleCloseBtn")
        self.btn_close.setFixedSize(38, 30)
        self.btn_close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_close.setToolTip(tr("win_close"))
        self.btn_close.clicked.connect(self._win.close)
        layout.addWidget(self.btn_close)

        self.apply_theme(get_active_tokens())

    def _popup_lang_menu(self) -> None:
        if self.btn_lang is not None:
            pos = self.btn_lang.mapToGlobal(self.btn_lang.rect().bottomLeft())
            self._lang_menu.exec(pos)

    def _select_lang(self, code: str) -> None:
        if self.btn_lang is not None:
            self.btn_lang.setText(get_language_display_name(code))
        if self._on_language_selected is not None:
            self._on_language_selected(code)

    def set_nav_labels(self, labels: list[str], lang_code: Optional[str] = None) -> None:
        from app.i18n import tr

        for btn, txt in zip(self._nav_buttons, labels):
            btn.setText(txt)
        if self.btn_lang is not None:
            self.btn_lang.setText(get_language_display_name(lang_code))
        self.btn_min.setToolTip(tr("win_minimize"))
        self.btn_max.setToolTip(tr("win_maximize"))
        self.btn_close.setToolTip(tr("win_close"))

    def _toggle_maximize(self) -> None:
        if self._win.isMaximized():
            self._win.showNormal()
        else:
            self._win.showMaximized()
        self.sync_maximize_icon()

    def sync_maximize_icon(self) -> None:
        t = get_active_tokens()
        glyph = "win_restore" if self._win.isMaximized() else "win_max"
        self.btn_max.setIcon(make_ui_icon(glyph, t.text_secondary, t.text_disabled))
        self.btn_max.setIconSize(QSize(13, 13))

    def apply_theme(self, t: ThemeTokens) -> None:
        logo_icon = make_wave_logo_icon(t.wave_start, t.wave_mid, t.wave_end)
        self.logo_lbl.setPixmap(logo_icon.pixmap(18, 18))
        self.btn_min.setIcon(make_ui_icon("win_min", t.text_secondary, t.text_disabled))
        self.btn_min.setIconSize(QSize(13, 13))
        self.sync_maximize_icon()
        self.btn_close.setIcon(make_ui_icon("win_close", t.text_secondary, t.text_disabled))
        self.btn_close.setIconSize(QSize(13, 13))

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            wh = self._win.windowHandle()
            if wh is not None:
                wh.startSystemMove()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._toggle_maximize()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class LiveAudioWaveWidget(QWidget):
    """Live audio-reactive multi-layer glowing ribbon wave inspired by Screenshot 1.

    Smoothly breathes in idle silence and blooms across purple -> blue -> cyan harmonics
    driven directly by real-time FFT spectrum & peak level from AudioRouter.
    """

    def __init__(self, height: int = 76, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._phase: float = 0.0
        self._energy: float = 0.0
        self._low: float = 0.0
        self._mid: float = 0.0
        self._high: float = 0.0
        self._active: bool = False
        self._caption: str = ""
        self._peak_db: float = -60.0
        self._show_db: bool = False

        self.setFixedHeight(height)
        self.setMinimumWidth(200)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_show_db(self, show: bool) -> None:
        self._show_db = bool(show)
        self.update()

    def set_caption(self, text: str) -> None:
        clean = (text or "").strip()
        if clean != self._caption:
            self._caption = clean
            self.update()

    def update_audio(self, bands: tuple[float, ...], peak_db: float, active: bool) -> None:
        if bands:
            n = len(bands)
            b1 = max(1, n // 3)
            b2 = max(b1 + 1, (2 * n) // 3)
            t_low = sum(bands[:b1]) / float(b1)
            t_mid = sum(bands[b1:b2]) / float(max(1, b2 - b1))
            t_high = sum(bands[b2:]) / float(max(1, n - b2))
            t_energy = max(t_low, t_mid, t_high)
        else:
            t_low = t_mid = t_high = t_energy = 0.0

        if not active:
            t_low *= 0.25
            t_mid *= 0.25
            t_high *= 0.25
            t_energy *= 0.25

        # Fast attack, graceful decay
        def _smooth(cur: float, tgt: float) -> float:
            k = 0.42 if tgt > cur else 0.16
            v = cur + (tgt - cur) * k
            return 0.0 if v < 0.002 else min(1.0, v)

        self._low = _smooth(self._low, t_low)
        self._mid = _smooth(self._mid, t_mid)
        self._high = _smooth(self._high, t_high)
        self._energy = _smooth(self._energy, t_energy)
        self._active = active or self._energy > 0.02
        self._peak_db = peak_db if active else -60.0

        # Continuous fluid phase advance (throttled to ~12 FPS in silence to save CPU, 30 FPS when active)
        is_live = self._active or self._energy > 0.015
        self._phase += 0.045 + self._energy * 0.15
        if self._phase > 1000.0:
            self._phase -= 1000.0

        if self.isVisible():
            if is_live:
                self._idle_skip = 0
                self.update()
            else:
                self._idle_skip = getattr(self, "_idle_skip", 0) + 1
                if self._idle_skip >= 4:
                    self._idle_skip = 0
                    self.update()

    def paintEvent(self, event) -> None:
        if not self.isVisible():
            return
        w = float(self.width())
        h = float(self.height())
        if w < 20.0 or h < 20.0:
            return

        t = get_active_tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Rounded dark/light wave stage container
        stage_rect = QRectF(0.5, 0.5, w - 1.0, h - 1.0)
        clip = QPainterPath()
        clip.addRoundedRect(stage_rect, float(t.radius_xl), float(t.radius_xl))

        bg_col = QColor(t.bg_input)
        bg_col.setAlpha(215 if not t.is_light else 235)
        p.setBrush(bg_col)
        p.setPen(QPen(QColor(t.border_default), 1.0))
        p.drawPath(clip)

        p.save()
        p.setClipPath(clip)

        # Subtle bottom ambient horizon glow
        ambient = QLinearGradient(0.0, h, 0.0, h * 0.20)
        glow_c = QColor(t.wave_mid)
        glow_c.setAlpha(int(22 + self._energy * 42) if not t.is_light else int(14 + self._energy * 26))
        ambient.setColorAt(0.0, glow_c)
        ambient.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(stage_rect, ambient)

        # 4 sculpted silk Gaussian aurora hills matching Screenshot 1 (screen-blended for luminous overlaps!)
        base_y = h * 0.72
        max_h = h * 0.62
        steps = max(48, min(68, int(w / 10.0)))
        if getattr(self, "_cached_steps", None) != (steps, w):
            self._cached_steps = (steps, w)
            self._cached_grid = [
                (i / float(steps), (i / float(steps)) * w, 0.35 + 0.65 * (0.5 * (1.0 - math.cos(2.0 * math.pi * (i / float(steps))))))
                for i in range(steps + 1)
            ]
        grid = self._cached_grid

        # Use Screen blending on dark themes so overlapping purple/blue/cyan hills glow organically
        if not t.is_light:
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Screen)

        # (center_u, sigma_u, base_height, audio_band, drift_speed, drift_amp, fill_top, fill_mid, rim_color, fill_alpha, rim_alpha)
        hills = (
            (0.24, 0.115, 0.48, self._low, 0.55, 0.018, t.wave_start, t.wave_mid, "#C4B5FD" if not t.is_light else t.wave_start, 118, 165),
            (0.76, 0.140, 0.44, self._high, -0.48, 0.022, t.wave_end, t.wave_mid, "#67E8F9" if not t.is_light else t.wave_end, 108, 170),
            (0.58, 0.115, 0.36, self._mid, 0.65, 0.020, t.wave_mid, t.wave_end, "#93C5FD" if not t.is_light else t.wave_mid, 98, 150),
            (0.43, 0.105, 0.74, (self._low * 0.45 + self._mid * 0.55), -0.40, 0.015, t.wave_mid, t.wave_start, "#93C5FD" if not t.is_light else t.accent, 148, 225),
        )

        # Draw soft horizontal silk horizon line first
        hz = QLinearGradient(0.0, 0.0, w, 0.0)
        hz_col = QColor(t.wave_mid)
        hz.setColorAt(0.0, QColor(hz_col.red(), hz_col.green(), hz_col.blue(), 0))
        hz.setColorAt(0.25, QColor(hz_col.red(), hz_col.green(), hz_col.blue(), 48))
        hz.setColorAt(0.50, QColor(hz_col.red(), hz_col.green(), hz_col.blue(), 75))
        hz.setColorAt(0.75, QColor(hz_col.red(), hz_col.green(), hz_col.blue(), 48))
        hz.setColorAt(1.0, QColor(hz_col.red(), hz_col.green(), hz_col.blue(), 0))
        p.setPen(QPen(hz, 1.2))
        p.drawLine(QPointF(0.0, base_y), QPointF(w, base_y))

        for cu, sig, bh, bval, dspd, damp, c_top, c_mid, c_rim, fa, ra in hills:
            # Smooth living motion: subtle breathing when silent, expressive bloom when audio plays
            cx = cu + damp * math.sin(self._phase * dspd + cu * 9.0)
            breath = 0.92 + 0.08 * math.sin(self._phase * 0.65 + cu * 11.0)
            amp = max_h * min(1.06, bh * (0.40 * breath + 0.88 * bval))
            eff_sig = sig * (1.0 + 0.14 * bval)

            crest = QPainterPath()
            fill_path = QPainterPath()
            fill_path.moveTo(0.0, base_y + 14.0)
            min_y = base_y

            for i, (u, x, edge_w) in enumerate(grid):
                # Smooth edge window + sculpted Gaussian hill + subtle secondary ripple
                d = (u - cx) / eff_sig
                g = math.exp(-0.5 * d * d)
                ripple = 1.0 + 0.06 * math.sin(u * 14.0 + self._phase * 1.1) * (0.3 + bval)
                y = base_y - amp * g * edge_w * ripple
                if y < min_y:
                    min_y = y
                if i == 0:
                    crest.moveTo(x, y)
                else:
                    crest.lineTo(x, y)
                fill_path.lineTo(x, y)

            fill_path.lineTo(w, base_y + 14.0)
            fill_path.closeSubpath()

            # Silky vertical fade from luminous crest down into transparent darkness
            fg = QLinearGradient(0.0, max(2.0, min_y), 0.0, min(h, base_y + 12.0))
            ct = QColor(c_top)
            cm = QColor(c_mid)
            cb = QColor(c_mid)
            eff_fa = min(195, int(fa + self._energy * 36))
            ct.setAlpha(eff_fa)
            cm.setAlpha(int(eff_fa * 0.42))
            cb.setAlpha(0)
            fg.setColorAt(0.0, ct)
            fg.setColorAt(0.55, cm)
            fg.setColorAt(1.0, cb)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(fg)
            p.drawPath(fill_path)

            # Soft backlit halo along crest (only concentrated over the hill itself!)
            rim_g = QLinearGradient(max(0.0, (cx - eff_sig * 2.2) * w), 0.0, min(w, (cx + eff_sig * 2.2) * w), 0.0)
            rc = QColor(c_rim)
            rc_halo = QColor(c_top)
            rim_a = min(245, int(ra + self._energy * 40))
            rim_g.setColorAt(0.0, QColor(rc.red(), rc.green(), rc.blue(), 0))
            rim_g.setColorAt(0.28, QColor(rc_halo.red(), rc_halo.green(), rc_halo.blue(), int(rim_a * 0.55)))
            rim_g.setColorAt(0.50, QColor(rc.red(), rc.green(), rc.blue(), rim_a))
            rim_g.setColorAt(0.72, QColor(rc_halo.red(), rc_halo.green(), rc_halo.blue(), int(rim_a * 0.55)))
            rim_g.setColorAt(1.0, QColor(rc.red(), rc.green(), rc.blue(), 0))

            p.setBrush(Qt.BrushStyle.NoBrush)
            # Soft wide bloom + delicate luminous 1.4px silk edge
            halo_g = QLinearGradient(max(0.0, (cx - eff_sig * 2.0) * w), 0.0, min(w, (cx + eff_sig * 2.0) * w), 0.0)
            halo_a = int(rim_a * 0.30)
            halo_g.setColorAt(0.0, QColor(rc_halo.red(), rc_halo.green(), rc_halo.blue(), 0))
            halo_g.setColorAt(0.50, QColor(rc_halo.red(), rc_halo.green(), rc_halo.blue(), halo_a))
            halo_g.setColorAt(1.0, QColor(rc_halo.red(), rc_halo.green(), rc_halo.blue(), 0))
            p.setPen(QPen(halo_g, 5.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawPath(crest)
            p.setPen(QPen(rim_g, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawPath(crest)

        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

        # Soft side vignette so wave edges dissolve into cosmic darkness seamlessly
        edge_bg = QColor(t.bg_input)
        left_vig = QLinearGradient(0.0, 0.0, w * 0.14, 0.0)
        left_vig.setColorAt(0.0, edge_bg)
        left_vig.setColorAt(1.0, QColor(edge_bg.red(), edge_bg.green(), edge_bg.blue(), 0))
        p.fillRect(QRectF(0.0, 0.0, w * 0.14, h), left_vig)
        right_vig = QLinearGradient(w, 0.0, w * 0.86, 0.0)
        right_vig.setColorAt(0.0, edge_bg)
        right_vig.setColorAt(1.0, QColor(edge_bg.red(), edge_bg.green(), edge_bg.blue(), 0))
        p.fillRect(QRectF(w * 0.86, 0.0, w * 0.14, h), right_vig)

        # Quiet subtle caption (e.g. last spoken phrase in overlay)
        if self._caption:
            font = p.font()
            font.setPointSize(8)
            font.setWeight(font.Weight.Medium)
            p.setFont(font)
            cap_col = QColor(t.text_secondary)
            cap_col.setAlpha(185)
            p.setPen(cap_col)
            cap_rect = QRectF(12.0, 6.0, w - (82.0 if self._show_db else 24.0), 18.0)
            elided = p.fontMetrics().elidedText(self._caption, Qt.TextElideMode.ElideRight, int(cap_rect.width()))
            p.drawText(cap_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided)

        if self._show_db:
            font = p.font()
            font.setPointSize(8)
            font.setBold(self._active)
            p.setFont(font)
            if self._active and self._peak_db > -55.0:
                txt = f"{self._peak_db:.0f} {tr('unit_db')}"
                col = QColor(t.warn if self._peak_db > -3.0 else t.ok)
            else:
                txt = tr("meter_silence")
                col = QColor(t.text_muted)
            p.setPen(col)
            p.drawText(
                QRectF(w - 74.0, 6.0, 62.0, 18.0),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                txt,
            )

        p.restore()
        p.end()


_CPU_GPU_TOKEN_RE = re.compile(r"(CPU|GPU|RECOMMENDED)")


def _draw_colored_model_text(
    painter: QPainter,
    rect: QRect,
    text: str,
    base_font: QFont,
    base_color: QColor,
    is_light: bool = False,
) -> None:
    """Draw combo text highlighting `CPU` (blue), `GPU` (green), and `RECOMMENDED` (amber/gold)."""
    painter.save()
    painter.setClipRect(rect)
    draw_base = QFont(base_font)
    draw_base.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    if _CPU_GPU_TOKEN_RE.search(text) is None:
        painter.setFont(draw_base)
        painter.setPen(base_color)
        fm_fast = QFontMetricsF(draw_base)
        if fm_fast.horizontalAdvance(text) > rect.width() - 4:
            text = fm_fast.elidedText(text, Qt.TextElideMode.ElideRight, max(20.0, rect.width() - 4.0))
        painter.drawText(
            rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            text,
        )
        painter.restore()
        return

    cpu_col = QColor("#0284C7" if is_light else "#38BDF8")
    gpu_col = QColor("#059669" if is_light else "#34D399")
    rec_col = QColor("#B45309" if is_light else "#FBBF24")
    bold_font = QFont(draw_base)
    bold_font.setWeight(QFont.Weight.DemiBold)
    rec_font = QFont(draw_base)
    rec_font.setWeight(QFont.Weight.Bold)

    fm_base = QFontMetricsF(draw_base)
    fm_bold = QFontMetricsF(bold_font)
    fm_rec = QFontMetricsF(rec_font)
    # Elide gracefully only if text exceeds available width
    if fm_base.horizontalAdvance(text) > rect.width() - 4:
        text = fm_base.elidedText(text, Qt.TextElideMode.ElideRight, max(20.0, rect.width() - 4.0))

    x = float(rect.left())
    y = float(rect.top()) + (float(rect.height()) + fm_base.ascent() - fm_base.descent()) * 0.5
    for part in _CPU_GPU_TOKEN_RE.split(text):
        if not part:
            continue
        if part == "CPU":
            painter.setFont(bold_font)
            painter.setPen(cpu_col)
            painter.drawText(QPointF(x, y), part)
            x += fm_bold.horizontalAdvance(part)
        elif part == "GPU":
            painter.setFont(bold_font)
            painter.setPen(gpu_col)
            painter.drawText(QPointF(x, y), part)
            x += fm_bold.horizontalAdvance(part)
        elif part == "RECOMMENDED":
            painter.setFont(rec_font)
            painter.setPen(rec_col)
            painter.drawText(QPointF(x, y), part)
            x += fm_rec.horizontalAdvance(part)
        else:
            painter.setFont(draw_base)
            painter.setPen(base_color)
            painter.drawText(QPointF(x, y), part)
            x += fm_base.horizontalAdvance(part)
    painter.restore()


class ModelComboDelegate(QStyledItemDelegate):
    """Highlights `CPU` (blue), `GPU` (green), and `RECOMMENDED` (gold) inside the dropdown list."""

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        text = opt.text
        opt.text = ""
        style = opt.widget.style() if opt.widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)

        t = get_active_tokens()
        selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        base_col = QColor("#FFFFFF") if (selected and not t.is_light) else QColor(t.text_primary)
        draw_font = QFont(QApplication.font())
        draw_font.setPixelSize(int(t.font_size))
        text_rect = opt.rect.adjusted(10, 0, -10, 0)
        _draw_colored_model_text(painter, text_rect, text, draw_font, base_col, is_light=t.is_light)

    def sizeHint(self, option: QStyleOptionViewItem, index) -> QSize:
        sh = super().sizeHint(option, index)
        return QSize(sh.width() + 28, max(32, sh.height()))


class ModelSelectorComboBox(QComboBox):
    """QComboBox that highlights `CPU` in blue and `GPU` in green both closed and open."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setItemDelegate(ModelComboDelegate(self))

    def paintEvent(self, event) -> None:
        painter = QStylePainter(self)
        opt = QStyleOptionComboBox()
        self.initStyleOption(opt)
        text = opt.currentText
        opt.currentText = ""
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, opt)

        t = get_active_tokens()
        base_col = QColor(t.text_primary if self.isEnabled() else t.text_disabled)
        edit_rect = self.style().subControlRect(
            QStyle.ComplexControl.CC_ComboBox, opt, QStyle.SubControl.SC_ComboBoxEditField, self
        )
        text_rect = edit_rect.adjusted(4, 0, -4, 0)
        _draw_colored_model_text(painter, text_rect, text, self.font(), base_col, is_light=t.is_light)


class SmoothPillButton(QPushButton):
    """Anti-aliased rounded pill button for overlay soundboard slots.

    Bypasses Qt QSS non-antialiased rounded border rasterization and 1px bottom clipping.
    """

    def __init__(self, text: str = "", parent: Optional[QWidget] = None):
        super().__init__(text, parent)
        self._hovered: bool = False
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        t = get_active_tokens()
        obj = self.objectName()
        w = float(self.width())
        h = float(self.height())
        if w < 8.0 or h < 8.0:
            p.end()
            return

        rect = QRectF(1.0, 1.0, w - 2.0, h - 2.0)
        radius = min(rect.height() * 0.5, float(max(11, t.radius_md)))

        if obj == "ovSfxPillFlash":
            bg = QColor(t.accent)
            border = QColor(t.focus_ring)
            fg = QColor("#FFFFFF")
            weight = QFont.Weight.DemiBold
            pen_style = Qt.PenStyle.SolidLine
        elif obj == "ovSfxPillEmpty":
            bg = QColor(t.bg_subtle)
            border = QColor(t.border_default)
            fg = QColor(t.text_muted)
            weight = QFont.Weight.Medium
            pen_style = Qt.PenStyle.DashLine
        else:
            bg = QColor(t.accent_soft_bg if self._hovered else t.bg_elevated)
            border = QColor(t.focus_ring if self._hovered else t.border_strong)
            fg = QColor(t.text_primary)
            weight = QFont.Weight.Medium
            pen_style = Qt.PenStyle.SolidLine

        p.setBrush(bg)
        p.setPen(QPen(border, 1.25, pen_style))
        p.drawRoundedRect(rect, radius, radius)

        font = QFont(self.font())
        font.setPixelSize(12)
        font.setWeight(weight)
        p.setFont(font)
        p.setPen(fg)
        fm = QFontMetricsF(font)
        text_rect = QRectF(12.0, 0.0, max(10.0, w - 24.0), h)
        elided = fm.elidedText(self.text(), Qt.TextElideMode.ElideRight, text_rect.width())
        p.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided)
        p.end()


class ScrollWheelGuard(QObject):
    """Prevent unfocused QComboBox/QSlider controls inside QScrollArea from hijacking page scroll."""

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Wheel:
            if isinstance(obj, QComboBox):
                view = obj.view()
                if view is None or not view.isVisible():
                    event.ignore()
                    return True
            elif isinstance(obj, QSlider):
                if not obj.hasFocus():
                    event.ignore()
                    return True
        return super().eventFilter(obj, event)


def install_scroll_wheel_guard(root: QWidget) -> ScrollWheelGuard:
    """Install ScrollWheelGuard on every QComboBox and QSlider inside `root`."""
    guard = ScrollWheelGuard(root)
    for combo in root.findChildren(QComboBox):
        combo.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        combo.installEventFilter(guard)
    for slider in root.findChildren(QSlider):
        slider.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        slider.installEventFilter(guard)
    return guard
