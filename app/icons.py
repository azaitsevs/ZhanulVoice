from __future__ import annotations

import struct
import sys
import tempfile
from pathlib import Path
from typing import Literal, Optional

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)

ICON_PATH = Path(__file__).resolve().parent / "zhanulvoice.ico"
LEGACY_ICON_PATH = Path(__file__).resolve().parent / "kokoro.ico"
CLONER_ICON_PATH = Path(__file__).resolve().parent / "cloner.ico"

# Writable cache dir for runtime-generated UI arrow/checkmark PNGs (works cleanly in PyInstaller onefile!)
_UI_ASSET_CACHE_DIR = Path(tempfile.gettempdir()) / "ZhanulVoice_ui_assets"
COMBO_ARROW_PATH = _UI_ASSET_CACHE_DIR / "chevron_down.png"
SPIN_UP_ARROW_PATH = _UI_ASSET_CACHE_DIR / "chevron_up.png"
CHECKMARK_PATH = _UI_ASSET_CACHE_DIR / "checkmark.png"


def _find_custom_app_icon_png() -> Optional[Path]:
    """Locate user's custom icon/icon.png (works both in dev repo and PyInstaller bundle)."""
    candidates = [
        Path(__file__).resolve().parent.parent / "icon" / "icon.png",
    ]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.insert(0, Path(meipass) / "icon" / "icon.png")
    for p in candidates:
        if p.is_file():
            return p
    return None


_CUSTOM_APP_ICON_IMAGE: Optional[QImage] = None


def _get_custom_app_icon_image() -> Optional[QImage]:
    global _CUSTOM_APP_ICON_IMAGE
    if _CUSTOM_APP_ICON_IMAGE is not None:
        return None if _CUSTOM_APP_ICON_IMAGE.isNull() else _CUSTOM_APP_ICON_IMAGE
    p = _find_custom_app_icon_png()
    if p is not None:
        img = QImage(str(p))
        _CUSTOM_APP_ICON_IMAGE = img
        return None if img.isNull() else img
    _CUSTOM_APP_ICON_IMAGE = QImage()
    return None

IconState = Literal["active", "speaking", "paused", "cloner"]
UiGlyph = Literal[
    "play",
    "play_outline",
    "stop",
    "refresh",
    "edit",
    "close",
    "headphones",
    "window",
    "music",
    "folder",
    "plus",
    "trash",
    "chevron_down",
    "chevron_up",
    "user",
    "sparkle",
    "checkmark",
    "win_min",
    "win_max",
    "win_restore",
    "win_close",
]


def _render_ui_glyph_pixmap(glyph: UiGlyph, color: str, size: int, dpr: float = 2.0) -> QPixmap:
    """Render a Retina-crisp, optically aligned vector UI icon at `size` logical px (supersampled 2x)."""
    px_size = max(16, int(round(size * dpr)))
    pix = QPixmap(px_size, px_size)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    s = float(px_size)
    c = QColor(color)
    # Clean, refined stroke matching Figma / Screenshot 1 thin outline weight
    stroke = max(1.6, s * 0.082)
    pen = QPen(c, stroke, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)

    if glyph == "play":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        path = QPainterPath()
        path.moveTo(s * 0.30, s * 0.20)
        path.lineTo(s * 0.80, s * 0.50)
        path.lineTo(s * 0.30, s * 0.80)
        path.closeSubpath()
        p.drawPath(path)
    elif glyph == "stop":
        # Soft rounded square matching Screenshot 1 coral-red stop icon
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        m = s * 0.22
        p.drawRoundedRect(QRectF(m, m, s - 2 * m, s - 2 * m), s * 0.14, s * 0.14)
    elif glyph == "refresh":
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        m = s * 0.21
        p.drawArc(QRectF(m, m, s - 2 * m, s - 2 * m), 35 * 16, 295 * 16)
        p.drawLine(QPointF(s * 0.72, s * 0.18), QPointF(s * 0.76, s * 0.34))
        p.drawLine(QPointF(s * 0.60, s * 0.31), QPointF(s * 0.76, s * 0.34))
    elif glyph == "edit":
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawLine(QPointF(s * 0.24, s * 0.76), QPointF(s * 0.72, s * 0.28))
        p.drawLine(QPointF(s * 0.60, s * 0.22), QPointF(s * 0.78, s * 0.40))
        p.drawLine(QPointF(s * 0.20, s * 0.80), QPointF(s * 0.35, s * 0.75))
        p.drawLine(QPointF(s * 0.20, s * 0.80), QPointF(s * 0.25, s * 0.65))
    elif glyph == "close":
        p.setPen(pen)
        m = s * 0.28
        p.drawLine(QPointF(m, m), QPointF(s - m, s - m))
        p.drawLine(QPointF(s - m, m), QPointF(m, s - m))
    elif glyph == "plus":
        p.setPen(pen)
        m = s * 0.24
        p.drawLine(QPointF(s * 0.5, m), QPointF(s * 0.5, s - m))
        p.drawLine(QPointF(m, s * 0.5), QPointF(s - m, s * 0.5))
    elif glyph == "headphones":
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(s * 0.19, s * 0.19, s * 0.62, s * 0.62), 0, 180 * 16)
        p.drawRoundedRect(QRectF(s * 0.16, s * 0.49, s * 0.16, s * 0.28), s * 0.06, s * 0.06)
        p.drawRoundedRect(QRectF(s * 0.68, s * 0.49, s * 0.16, s * 0.28), s * 0.06, s * 0.06)
    elif glyph == "window":
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        path = QPainterPath()
        path.moveTo(s * 0.16, s * 0.28)
        path.lineTo(s * 0.42, s * 0.28)
        path.lineTo(s * 0.50, s * 0.37)
        path.lineTo(s * 0.84, s * 0.37)
        path.lineTo(s * 0.84, s * 0.77)
        path.lineTo(s * 0.16, s * 0.77)
        path.closeSubpath()
        p.drawPath(path)
    elif glyph == "music":
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawLine(QPointF(s * 0.38, s * 0.70), QPointF(s * 0.38, s * 0.24))
        p.drawLine(QPointF(s * 0.72, s * 0.64), QPointF(s * 0.72, s * 0.19))
        p.drawLine(QPointF(s * 0.38, s * 0.24), QPointF(s * 0.72, s * 0.19))
        p.setBrush(c)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(s * 0.23, s * 0.62, s * 0.20, s * 0.18))
        p.drawEllipse(QRectF(s * 0.57, s * 0.56, s * 0.20, s * 0.18))
    elif glyph == "folder":
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        path = QPainterPath()
        path.moveTo(s * 0.16, s * 0.30)
        path.lineTo(s * 0.42, s * 0.30)
        path.lineTo(s * 0.50, s * 0.38)
        path.lineTo(s * 0.84, s * 0.38)
        path.lineTo(s * 0.84, s * 0.78)
        path.lineTo(s * 0.16, s * 0.78)
        path.closeSubpath()
        p.drawPath(path)
    elif glyph == "trash":
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawLine(QPointF(s * 0.20, s * 0.28), QPointF(s * 0.80, s * 0.28))
        p.drawLine(QPointF(s * 0.38, s * 0.18), QPointF(s * 0.62, s * 0.18))
        p.drawRoundedRect(QRectF(s * 0.27, s * 0.28, s * 0.46, s * 0.52), s * 0.06, s * 0.06)
    elif glyph == "chevron_down":
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawLine(QPointF(s * 0.25, s * 0.39), QPointF(s * 0.50, s * 0.64))
        p.drawLine(QPointF(s * 0.50, s * 0.64), QPointF(s * 0.75, s * 0.39))
    elif glyph == "play_outline":
        # Clean refined hollow play triangle matching Screenshot 1 "▷ Бит"
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        path = QPainterPath()
        path.moveTo(s * 0.28, s * 0.20)
        path.lineTo(s * 0.78, s * 0.50)
        path.lineTo(s * 0.28, s * 0.80)
        path.closeSubpath()
        p.drawPath(path)
    elif glyph == "user":
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QRectF(s * 0.35, s * 0.17, s * 0.30, s * 0.30))
        arc_path = QPainterPath()
        arc_path.moveTo(s * 0.20, s * 0.81)
        arc_path.quadTo(s * 0.23, s * 0.56, s * 0.50, s * 0.56)
        arc_path.quadTo(s * 0.77, s * 0.56, s * 0.80, s * 0.81)
        p.drawPath(arc_path)
    elif glyph == "sparkle":
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        path = QPainterPath()
        cx, cy = s * 0.50, s * 0.50
        r_out = s * 0.35
        r_in = s * 0.09
        path.moveTo(cx, cy - r_out)
        path.quadTo(cx + r_in * 0.4, cy - r_in * 0.4, cx + r_out, cy)
        path.quadTo(cx + r_in * 0.4, cy + r_in * 0.4, cx, cy + r_out)
        path.quadTo(cx - r_in * 0.4, cy + r_in * 0.4, cx - r_out, cy)
        path.quadTo(cx - r_in * 0.4, cy - r_in * 0.4, cx, cy - r_out)
        path.closeSubpath()
        p.drawPath(path)
    elif glyph == "checkmark":
        cpen = QPen(c, max(2.2, s * 0.115), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(cpen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawLine(QPointF(s * 0.23, s * 0.52), QPointF(s * 0.42, s * 0.72))
        p.drawLine(QPointF(s * 0.42, s * 0.72), QPointF(s * 0.77, s * 0.30))
    elif glyph == "win_min":
        wpen = QPen(c, max(1.6, s * 0.075), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(wpen)
        p.drawLine(QPointF(s * 0.24, s * 0.52), QPointF(s * 0.76, s * 0.52))
    elif glyph == "win_max":
        wpen = QPen(c, max(1.6, s * 0.075), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(wpen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(s * 0.24, s * 0.24, s * 0.52, s * 0.52), s * 0.09, s * 0.09)
    elif glyph == "win_restore":
        wpen = QPen(c, max(1.6, s * 0.075), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(wpen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(s * 0.20, s * 0.32, s * 0.46, s * 0.46), s * 0.08, s * 0.08)
        path = QPainterPath()
        path.moveTo(s * 0.34, s * 0.32)
        path.lineTo(s * 0.34, s * 0.22)
        path.lineTo(s * 0.78, s * 0.22)
        path.lineTo(s * 0.78, s * 0.66)
        path.lineTo(s * 0.66, s * 0.66)
        p.drawPath(path)
    elif glyph == "win_close":
        wpen = QPen(c, max(1.7, s * 0.08), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(wpen)
        p.drawLine(QPointF(s * 0.26, s * 0.26), QPointF(s * 0.74, s * 0.74))
        p.drawLine(QPointF(s * 0.74, s * 0.26), QPointF(s * 0.26, s * 0.74))
    elif glyph == "chevron_up":
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawLine(QPointF(s * 0.25, s * 0.61), QPointF(s * 0.50, s * 0.36))
        p.drawLine(QPointF(s * 0.50, s * 0.36), QPointF(s * 0.75, s * 0.61))

    p.end()
    pix.setDevicePixelRatio(dpr)
    return pix


_UI_ICON_CACHE: dict[tuple[str, str], QIcon] = {}
_ARROW_PNG_CACHE: dict[str, str] = {}
_CHECKMARK_PNG_READY: bool = False


def make_wave_logo_icon(
    accent_start: str = "#8B5CF6",
    accent_mid: str = "#3B82F6",
    accent_end: str = "#06B6D4",
) -> QIcon:
    """Render the signature neon audio-bars logo icon from Screenshot 1."""
    key = ("wave_logo", f"{accent_start}|{accent_mid}|{accent_end}")
    cached = _UI_ICON_CACHE.get(key)
    if cached is not None:
        return cached
    icon = QIcon()
    heights = (0.22, 0.48, 0.84, 0.56, 0.30)
    for sz in (18, 24):
        px = sz * 2
        pix = QPixmap(px, px)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        s = float(px)
        grad = QLinearGradient(0.0, s * 0.5, s, s * 0.5)
        grad.setColorAt(0.0, QColor(accent_start))
        grad.setColorAt(0.5, QColor(accent_mid))
        grad.setColorAt(1.0, QColor(accent_end))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(grad)
        n = len(heights)
        bar_w = s * 0.115
        gap = (s * 0.84 - n * bar_w) / float(n - 1)
        x0 = s * 0.08
        for idx, hf in enumerate(heights):
            bh = max(bar_w, s * hf)
            bx = x0 + idx * (bar_w + gap)
            by = (s - bh) * 0.5
            p.drawRoundedRect(QRectF(bx, by, bar_w, bh), bar_w * 0.5, bar_w * 0.5)
        p.end()
        pix.setDevicePixelRatio(2.0)
        icon.addPixmap(pix)
    _UI_ICON_CACHE[key] = icon
    return icon


def make_ui_icon(glyph: UiGlyph, color: str = "#CBD5E1", disabled_color: str = "#52607A") -> QIcon:
    """Create a multi-resolution HiDPI QIcon with normal + disabled states."""
    key = (glyph, f"{color}|{disabled_color}")
    cached = _UI_ICON_CACHE.get(key)
    if cached is not None:
        return cached
    if len(_UI_ICON_CACHE) >= 128:
        _UI_ICON_CACHE.clear()
    icon = QIcon()
    for sz in (16, 24):
        icon.addPixmap(_render_ui_glyph_pixmap(glyph, color, sz), QIcon.Mode.Normal)
        icon.addPixmap(_render_ui_glyph_pixmap(glyph, disabled_color, sz), QIcon.Mode.Disabled)
    _UI_ICON_CACHE[key] = icon
    return icon


def ensure_combo_arrow_png(color: str = "#94A3B8") -> str:
    """Generate (with in-memory cache) crisp 24x24 chevrons & checkbox checkmark PNGs."""
    global _CHECKMARK_PNG_READY
    try:
        _UI_ASSET_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    if not _CHECKMARK_PNG_READY or not CHECKMARK_PATH.exists():
        try:
            chk = _render_ui_glyph_pixmap("checkmark", "#FFFFFF", 20)
            chk.save(str(CHECKMARK_PATH), "PNG")
            _CHECKMARK_PNG_READY = True
        except Exception:
            pass

    cached = _ARROW_PNG_CACHE.get(color)
    if cached and COMBO_ARROW_PATH.exists() and SPIN_UP_ARROW_PATH.exists():
        return cached
    try:
        pix_dn = _render_ui_glyph_pixmap("chevron_down", color, 24)
        pix_dn.save(str(COMBO_ARROW_PATH), "PNG")
        pix_up = _render_ui_glyph_pixmap("chevron_up", color, 24)
        pix_up.save(str(SPIN_UP_ARROW_PATH), "PNG")
        posix = COMBO_ARROW_PATH.as_posix()
        _ARROW_PNG_CACHE.clear()
        _ARROW_PNG_CACHE[color] = posix
        return posix
    except Exception:
        return ""


def render_kokoro_pixmap(size: int = 64, state: IconState = "active") -> QPixmap:
    """Render app icon for Windows taskbar, tray, Task Manager, and shortcuts.

    Uses the user's custom `icon/icon.png` when present (clean, untouched artwork);
    falls back to the procedural vector badge only if `icon/icon.png` is missing.
    """
    custom_img = _get_custom_app_icon_image()
    if custom_img is not None:
        scaled = custom_img.scaled(
            size,
            size,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        pix = QPixmap(size, size)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        ox = (size - scaled.width()) // 2
        oy = (size - scaled.height()) // 2
        p.drawImage(ox, oy, scaled)
        p.end()
        return pix

    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)

    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    s = float(size)
    margin = s * 0.05
    rect = QRectF(margin, margin, s - 2 * margin, s - 2 * margin)
    radius = s * 0.24

    # Background gradient
    grad = QLinearGradient(0, 0, s, s)
    if state == "paused":
        grad.setColorAt(0.0, QColor("#363d4f"))
        grad.setColorAt(1.0, QColor("#202533"))
    elif state == "speaking":
        grad.setColorAt(0.0, QColor("#ff9b26"))
        grad.setColorAt(1.0, QColor("#d94c26"))
    elif state == "cloner":
        grad.setColorAt(0.0, QColor("#a855f7"))
        grad.setColorAt(1.0, QColor("#5b21b6"))
    else:
        grad.setColorAt(0.0, QColor("#4d82ff"))
        grad.setColorAt(1.0, QColor("#2344b8"))

    p.setBrush(grad)
    p.setPen(QPen(QColor(255, 255, 255, 45), max(1.0, s * 0.025)))
    p.drawRoundedRect(rect, radius, radius)

    # White stylized microphone capsule
    mic_color = QColor("#ffffff") if state != "paused" else QColor("#b8c0d4")
    p.setBrush(mic_color)
    p.setPen(Qt.PenStyle.NoPen)

    mic_w = s * 0.23
    mic_h = s * 0.36
    mic_x = (s - mic_w) * 0.5
    mic_y = s * 0.19
    p.drawRoundedRect(QRectF(mic_x, mic_y, mic_w, mic_h), mic_w * 0.5, mic_w * 0.5)

    # Microphone U-cradle & stand
    stroke = max(1.6, s * 0.068)
    pen = QPen(mic_color, stroke, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    arc_w = s * 0.40
    arc_h = s * 0.34
    arc_x = (s - arc_w) * 0.5
    arc_y = s * 0.30
    p.drawArc(QRectF(arc_x, arc_y, arc_w, arc_h), 195 * 16, 150 * 16)

    # Stand stem and base
    cx = s * 0.5
    stem_top = arc_y + arc_h * 0.96
    stem_bot = s * 0.78
    p.drawLine(QPointF(cx, stem_top), QPointF(cx, stem_bot))
    p.drawLine(QPointF(cx - s * 0.14, stem_bot), QPointF(cx + s * 0.14, stem_bot))

    # Sound waves on left & right (subtle when active/speaking)
    if state != "paused":
        wave_pen = QPen(
            QColor(255, 255, 255, 185),
            max(1.2, s * 0.05),
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
        )
        p.setPen(wave_pen)
        # Left wave
        p.drawArc(QRectF(s * 0.14, s * 0.26, s * 0.22, s * 0.28), 135 * 16, 90 * 16)
        # Right wave
        p.drawArc(QRectF(s * 0.64, s * 0.26, s * 0.22, s * 0.28), -45 * 16, 90 * 16)
    else:
        # Red diagonal mute slash when paused
        slash_pen = QPen(
            QColor("#ff5967"),
            max(2.0, s * 0.075),
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
        )
        p.setPen(slash_pen)
        p.drawLine(QPointF(s * 0.22, s * 0.78), QPointF(s * 0.78, s * 0.22))

    # Status indicator dot in bottom-right corner
    dot_d = s * 0.24
    dot_x = s - dot_d - s * 0.07
    dot_y = s - dot_d - s * 0.07
    dot_color = (
        QColor("#2ce88a")
        if state == "active"
        else QColor("#ffdf4d")
        if state == "speaking"
        else QColor("#ff5263")
    )
    p.setPen(QPen(QColor("#11131a"), max(1.2, s * 0.04)))
    p.setBrush(dot_color)
    p.drawEllipse(QRectF(dot_x, dot_y, dot_d, dot_d))

    p.end()
    return pix


def make_qicon(state: IconState = "active") -> QIcon:
    icon = QIcon()
    for sz in (16, 24, 32, 48, 64, 128):
        icon.addPixmap(render_kokoro_pixmap(sz, state=state))
    return icon


def save_windows_ico(path: Path = ICON_PATH, state: IconState = "active") -> Path:
    """Write a standard multi-size PNG-compressed Windows .ico file."""
    sizes = [16, 24, 32, 48, 64, 128, 256]
    images: list[tuple[int, bytes]] = []
    for sz in sizes:
        pix = render_kokoro_pixmap(sz, state=state)
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        pix.save(buf, "PNG")
        buf.close()
        images.append((sz, bytes(ba)))

    # ICO header: reserved=0, type=1 (ICO), count=len(images)
    header = struct.pack("<HHH", 0, 1, len(images))
    entries = bytearray()
    offset = 6 + 16 * len(images)
    payload = bytearray()

    for sz, png_bytes in images:
        dim = 0 if sz >= 256 else sz
        entries += struct.pack(
            "<BBBBHHII",
            dim,
            dim,
            0,
            0,
            1,
            32,
            len(png_bytes),
            offset,
        )
        payload += png_bytes
        offset += len(png_bytes)

    path.write_bytes(header + bytes(entries) + bytes(payload))
    return path
