"""Shared design tokens, presets, custom accent generator, and glass/wallpaper QSS for KokoroVoice.

Single source of truth for palette, surface elevation, typography, spacing,
focus rings, semantic statuses, and custom wallpaper transparency across
the main window, game overlay, and Voice Cloner.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Optional


@dataclass(frozen=True)
class ThemeTokens:
    # Surface hierarchy (Screenshot 1 deep cosmic navy & glass pills)
    bg_canvas: str = "#090C16"       # Main window backdrop
    bg_surface: str = "#0F1423"      # Primary section cards / tab surface
    bg_elevated: str = "#141B2E"     # Hero composer bar / interactive cards / menus
    bg_control: str = "#171F35"      # Secondary buttons & pills
    bg_control_hover: str = "#1F2A46"
    bg_control_pressed: str = "#111728"
    bg_input: str = "#0A0E1A"        # Inset fields
    bg_subtle: str = "#0C111E"       # Empty state / subtle inset panels

    # Borders
    border_subtle: str = "#1B243B"
    border_default: str = "#263352"
    border_strong: str = "#384B78"

    # Typography hierarchy
    text_primary: str = "#F1F5F9"
    text_secondary: str = "#B4C2DC"
    text_muted: str = "#7C8CAB"
    text_disabled: str = "#505F7D"

    # Single Accent + Signature Neon Wave / CTA Gradient (Screenshot 1)
    accent: str = "#2563EB"
    accent_hover: str = "#3B82F6"
    accent_pressed: str = "#1D4ED8"
    accent_soft_bg: str = "#142447"
    accent_soft_border: str = "#2B59B8"
    focus_ring: str = "#38BDF8"
    wave_start: str = "#8B5CF6"
    wave_mid: str = "#3B82F6"
    wave_end: str = "#06B6D4"

    # Restrained Semantic Statuses
    ok: str = "#34D399"
    ok_bg: str = "#0E221B"
    ok_border: str = "#1E4D3C"

    warn: str = "#F59E0B"
    warn_bg: str = "#241B0D"
    warn_border: str = "#6B4B19"
    warn_text: str = "#FDE68A"

    danger: str = "#F87171"
    danger_hover: str = "#DC2626"
    danger_bg: str = "#2F1520"
    danger_border: str = "#A83A4E"
    danger_text: str = "#FEE2E2"

    # Type & geometry scale (crisp Segoe UI on FreeType + Screenshot 1 soft pill radii)
    font_family: str = '"Segoe UI", sans-serif'
    font_size: int = 13
    radius_sm: int = 8
    radius_md: int = 12
    radius_lg: int = 14
    radius_xl: int = 16
    is_light: bool = False


TOKENS = ThemeTokens()

# Curated theme presets (ordered for Appearance tab grid)
THEME_PRESETS: dict[str, tuple[str, ThemeTokens]] = {
    "midnight_blue": (
        "Неоновая волна",
        TOKENS,
    ),
    "emerald_night": (
        "Ночной изумруд",
        ThemeTokens(
            bg_canvas="#08100E",
            bg_surface="#0E1A17",
            bg_elevated="#132420",
            bg_control="#182C27",
            bg_control_hover="#203932",
            bg_control_pressed="#11201C",
            bg_input="#070C0A",
            bg_subtle="#0B1512",
            border_subtle="#192B26",
            border_default="#233C35",
            border_strong="#345A4F",
            text_primary="#ECFDF5",
            text_secondary="#A7C4BA",
            text_muted="#739388",
            text_disabled="#4A645B",
            accent="#059669",
            accent_hover="#10B981",
            accent_pressed="#047857",
            accent_soft_bg="#0F2D24",
            accent_soft_border="#1F6651",
            focus_ring="#34D399",
            wave_start="#0D9488",
            wave_mid="#10B981",
            wave_end="#38BDF8",
        ),
    ),
    "cyber_violet": (
        "Кибер-фиолет",
        ThemeTokens(
            bg_canvas="#0B0915",
            bg_surface="#120F22",
            bg_elevated="#1A1630",
            bg_control="#211C3D",
            bg_control_hover="#2B254F",
            bg_control_pressed="#161229",
            bg_input="#080711",
            bg_subtle="#0F0C1D",
            border_subtle="#211B3A",
            border_default="#312954",
            border_strong="#4A3E7D",
            text_primary="#F5F3FF",
            text_secondary="#BEB5D9",
            text_muted="#887DA8",
            text_disabled="#595073",
            accent="#7C3AED",
            accent_hover="#8B5CF6",
            accent_pressed="#6D28D9",
            accent_soft_bg="#231642",
            accent_soft_border="#523199",
            focus_ring="#A78BFA",
            wave_start="#EC4899",
            wave_mid="#8B5CF6",
            wave_end="#38BDF8",
        ),
    ),
    "warm_amber": (
        "Тёплый янтарь",
        ThemeTokens(
            bg_canvas="#100D0A",
            bg_surface="#191410",
            bg_elevated="#231C16",
            bg_control="#2B231C",
            bg_control_hover="#372D24",
            bg_control_pressed="#1E1813",
            bg_input="#0C0907",
            bg_subtle="#14100D",
            border_subtle="#29211A",
            border_default="#3C3127",
            border_strong="#574738",
            text_primary="#FAF6F0",
            text_secondary="#CFC2B3",
            text_muted="#998A7A",
            text_disabled="#665A4E",
            accent="#D97706",
            accent_hover="#F59E0B",
            accent_pressed="#B45309",
            accent_soft_bg="#33230F",
            accent_soft_border="#805318",
            focus_ring="#FBBF24",
            wave_start="#EA580C",
            wave_mid="#F59E0B",
            wave_end="#FDE047",
        ),
    ),
    "ruby_obsidian": (
        "Рубиновый тёмный",
        ThemeTokens(
            bg_canvas="#110A0D",
            bg_surface="#1A1014",
            bg_elevated="#24161C",
            bg_control="#2D1C23",
            bg_control_hover="#3A242D",
            bg_control_pressed="#1F1318",
            bg_input="#0C0709",
            bg_subtle="#150D10",
            border_subtle="#2C1B21",
            border_default="#422831",
            border_strong="#5E3946",
            text_primary="#FDF2F4",
            text_secondary="#D4B8C0",
            text_muted="#9C7D87",
            text_disabled="#664E56",
            accent="#DC2626",
            accent_hover="#EF4444",
            accent_pressed="#B91C1C",
            accent_soft_bg="#361419",
            accent_soft_border="#872631",
            focus_ring="#F87171",
            wave_start="#9333EA",
            wave_mid="#EF4444",
            wave_end="#FB7185",
        ),
    ),
    "graphite": (
        "Графит минимал",
        ThemeTokens(
            bg_canvas="#0D0E12",
            bg_surface="#14161C",
            bg_elevated="#1C1F27",
            bg_control="#232730",
            bg_control_hover="#2C313D",
            bg_control_pressed="#171A21",
            bg_input="#0A0B0E",
            bg_subtle="#111318",
            border_subtle="#222630",
            border_default="#313745",
            border_strong="#475063",
            text_primary="#F4F5F7",
            text_secondary="#B8BEC9",
            text_muted="#828A99",
            text_disabled="#555C69",
            accent="#3B82F6",
            accent_hover="#60A5FA",
            accent_pressed="#2563EB",
            accent_soft_bg="#1A263A",
            accent_soft_border="#34568C",
            focus_ring="#93C5FD",
            wave_start="#6366F1",
            wave_mid="#3B82F6",
            wave_end="#38BDF8",
        ),
    ),
    "studio_paper": (
        "Студийная бумага",
        ThemeTokens(
            bg_canvas="#F4EFE4",
            bg_surface="#FFFAF1",
            bg_elevated="#F9F1E3",
            bg_control="#F0E3D0",
            bg_control_hover="#EAD5BB",
            bg_control_pressed="#DEC5AB",
            bg_input="#FFFDF8",
            bg_subtle="#F6EDDE",
            border_subtle="#DDCFBB",
            border_default="#C8B89F",
            border_strong="#8D7565",
            text_primary="#25223C",
            text_secondary="#524956",
            text_muted="#6E605D",
            text_disabled="#827466",
            accent="#9F452B",
            accent_hover="#883A25",
            accent_pressed="#71311E",
            accent_soft_bg="#FFE0C9",
            accent_soft_border="#C87D56",
            focus_ring="#4B4781",
            wave_start="#393568",
            wave_mid="#874358",
            wave_end="#A54829",
            ok="#236747",
            ok_bg="#E7EFDD",
            ok_border="#89AA92",
            warn="#805517",
            warn_bg="#FBE9C6",
            warn_border="#BE8F49",
            warn_text="#654410",
            danger="#AA3C37",
            danger_hover="#8D302F",
            danger_bg="#FBE2D8",
            danger_border="#C97E74",
            danger_text="#712A29",
            is_light=True,
        ),
    ),
    "daylight": (
        "Светлая",
        ThemeTokens(
            bg_canvas="#EEF2F7",
            bg_surface="#FFFFFF",
            bg_elevated="#F8FAFC",
            bg_control="#E8EEF6",
            bg_control_hover="#DCE5F2",
            bg_control_pressed="#CFDCEB",
            bg_input="#FFFFFF",
            bg_subtle="#F4F7FB",
            border_subtle="#DDE4EE",
            border_default="#CBD5E1",
            border_strong="#94A3B8",
            text_primary="#0F172A",
            text_secondary="#334155",
            text_muted="#64748B",
            text_disabled="#94A3B8",
            accent="#2563EB",
            accent_hover="#1D4ED8",
            accent_pressed="#1E40AF",
            accent_soft_bg="#DBEAFE",
            accent_soft_border="#60A5FA",
            focus_ring="#2563EB",
            wave_start="#7C3AED",
            wave_mid="#2563EB",
            wave_end="#0284C7",
            ok="#059669",
            ok_bg="#ECFDF5",
            ok_border="#6EE7B7",
            warn="#B45309",
            warn_bg="#FEF3C7",
            warn_border="#F59E0B",
            warn_text="#92400E",
            danger="#DC2626",
            danger_hover="#B91C1C",
            danger_bg="#FEE2E2",
            danger_border="#FCA5A5",
            danger_text="#991B1B",
            is_light=True,
        ),
    ),
}

_ACTIVE_TOKENS: ThemeTokens = TOKENS


def get_active_tokens() -> ThemeTokens:
    return _ACTIVE_TOKENS


def set_active_tokens(tokens: ThemeTokens) -> None:
    global _ACTIVE_TOKENS
    _ACTIVE_TOKENS = tokens


def _parse_hex(hex_color: str) -> Optional[tuple[int, int, int]]:
    s = (hex_color or "").strip().lstrip("#")
    if len(s) != 6:
        return None
    try:
        return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except ValueError:
        return None


def _rgb_to_hex(r: int, g: int, b: int) -> str:
    return f"#{max(0, min(255, r)):02X}{max(0, min(255, g)):02X}{max(0, min(255, b)):02X}"


def _blend_hex(hex_a: str, hex_b: str, weight_b: float) -> str:
    a = _parse_hex(hex_a)
    b = _parse_hex(hex_b)
    if not a or not b:
        return hex_a
    w = max(0.0, min(1.0, float(weight_b)))
    return _rgb_to_hex(
        int(round(a[0] * (1.0 - w) + b[0] * w)),
        int(round(a[1] * (1.0 - w) + b[1] * w)),
        int(round(a[2] * (1.0 - w) + b[2] * w)),
    )


def _hex_to_rgba(hex_color: str, alpha: float) -> str:
    rgb = _parse_hex(hex_color)
    if not rgb:
        return hex_color
    a = max(0.0, min(1.0, float(alpha)))
    return f"rgba({rgb[0]}, {rgb[1]}, {rgb[2]}, {a:.2f})"


def _derive_accent_fields(base: ThemeTokens, accent_hex: str) -> dict[str, str]:
    rgb = _parse_hex(accent_hex)
    if not rgb:
        return {}
    clean = _rgb_to_hex(*rgb)
    if base.is_light:
        return {
            "accent": clean,
            "accent_hover": _blend_hex(clean, "#000000", 0.14),
            "accent_pressed": _blend_hex(clean, "#000000", 0.26),
            "accent_soft_bg": _blend_hex(base.bg_surface, clean, 0.14),
            "accent_soft_border": _blend_hex(base.border_default, clean, 0.55),
            "focus_ring": clean,
            "wave_start": _blend_hex(clean, "#7C3AED", 0.35),
            "wave_mid": clean,
            "wave_end": _blend_hex(clean, "#06B6D4", 0.40),
        }
    return {
        "accent": clean,
        "accent_hover": _blend_hex(clean, "#FFFFFF", 0.18),
        "accent_pressed": _blend_hex(clean, "#000000", 0.18),
        "accent_soft_bg": _blend_hex(base.bg_surface, clean, 0.20),
        "accent_soft_border": _blend_hex(base.border_default, clean, 0.52),
        "focus_ring": _blend_hex(clean, "#FFFFFF", 0.34),
        "wave_start": _blend_hex(clean, "#8B5CF6", 0.38),
        "wave_mid": clean,
        "wave_end": _blend_hex(clean, "#06B6D4", 0.45),
    }


def resolve_theme_tokens(
    theme_id: str = "midnight_blue",
    custom_accent: str = "",
    font_size: int = 13,
    radius_scale: str = "normal",
) -> ThemeTokens:
    """Resolve complete ThemeTokens from preset + optional custom accent, font size, and radii."""
    _, base = THEME_PRESETS.get(theme_id, THEME_PRESETS["midnight_blue"])
    updates: dict = {}

    if custom_accent:
        updates.update(_derive_accent_fields(base, custom_accent))

    fs = max(11, min(16, int(font_size or 13)))
    updates["font_size"] = fs

    if radius_scale == "sharp":
        updates.update(radius_sm=4, radius_md=6, radius_lg=8, radius_xl=10)
    elif radius_scale == "rounded":
        updates.update(radius_sm=10, radius_md=14, radius_lg=16, radius_xl=20)
    else:
        updates.update(radius_sm=8, radius_md=12, radius_lg=14, radius_xl=16)

    return replace(base, **updates)


def status_dot_style(kind: str, t: Optional[ThemeTokens] = None) -> str:
    """Return stylesheet for a compact status indicator dot (ok | warn | danger | speaking | muted)."""
    tok = t or _ACTIVE_TOKENS
    color_map = {
        "ok": tok.ok,
        "warn": tok.warn,
        "danger": tok.danger,
        "speaking": tok.accent_hover,
        "muted": tok.text_muted,
    }
    c = color_map.get(kind, tok.text_muted)
    return f"color: {c}; font-size: 11px; font-weight: 700; background: transparent;"


def status_text_style(kind: str, t: Optional[ThemeTokens] = None) -> str:
    """Return stylesheet for semantic status text labels."""
    tok = t or _ACTIVE_TOKENS
    color_map = {
        "ok": tok.ok,
        "warn": tok.warn,
        "danger": tok.danger,
        "speaking": tok.focus_ring,
        "secondary": tok.text_secondary,
        "muted": tok.text_muted,
    }
    c = color_map.get(kind, tok.text_muted)
    return f"color: {c}; font-weight: 600; font-size: {max(11, tok.font_size - 1)}px; background: transparent;"


def build_main_stylesheet(
    t: ThemeTokens = TOKENS,
    arrow_png_path: str = "",
    *,
    has_wallpaper: bool = False,
    card_opacity: int = 84,
) -> str:
    arrow_rule = (
        f'image: url("{arrow_png_path}"); width: 12px; height: 12px;'
        if arrow_png_path
        else "width: 10px; height: 10px;"
    )
    up_arrow_rule = (
        f'image: url("{arrow_png_path.replace("chevron_down.png", "chevron_up.png")}"); width: 10px; height: 10px;'
        if arrow_png_path
        else "width: 0px; height: 0px;"
    )
    down_spin_rule = (
        f'image: url("{arrow_png_path}"); width: 10px; height: 10px;'
        if arrow_png_path
        else "width: 0px; height: 0px;"
    )
    check_png = arrow_png_path.replace("chevron_down.png", "checkmark.png") if arrow_png_path else ""
    check_img_rule = f'image: url("{check_png}");' if check_png else ""

    # Signature Screenshot 1 gradient for primary CTA
    cta_grad = f"qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.wave_start}, stop:0.52 {t.accent}, stop:1 {t.wave_end})"
    cta_grad_hover = f"qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.wave_start}, stop:0.45 {t.accent_hover}, stop:1 {t.wave_end})"
    titlebar_bg = _hex_to_rgba(t.bg_canvas, 0.72) if has_wallpaper else t.bg_canvas

    # Glass surface alphas when custom wallpaper is active
    alpha = max(0.40, min(1.0, float(card_opacity) / 100.0)) if has_wallpaper else 1.0
    input_alpha = min(1.0, alpha + 0.08) if has_wallpaper else 1.0
    subtle_alpha = max(0.35, alpha - 0.08) if has_wallpaper else 1.0

    root_bg = "transparent" if has_wallpaper else t.bg_canvas
    surf_bg = _hex_to_rgba(t.bg_surface, alpha) if has_wallpaper else t.bg_surface
    elev_bg = _hex_to_rgba(t.bg_elevated, min(1.0, alpha + 0.04)) if has_wallpaper else t.bg_elevated
    subtle_bg = _hex_to_rgba(t.bg_subtle, subtle_alpha) if has_wallpaper else t.bg_subtle
    input_bg = _hex_to_rgba(t.bg_input, input_alpha) if has_wallpaper else t.bg_input
    ctrl_bg = _hex_to_rgba(t.bg_control, min(1.0, alpha + 0.05)) if has_wallpaper else t.bg_control
    footer_bg = _hex_to_rgba(t.bg_canvas, min(1.0, alpha + 0.06)) if has_wallpaper else t.bg_canvas
    warn_bar_bg = _hex_to_rgba(t.warn_bg, min(1.0, alpha + 0.06)) if has_wallpaper else t.warn_bg

    # Adaptive contrast text colors for light vs dark themes
    soft_accent_fg = t.accent if t.is_light else "#dbeafe"
    selected_item_fg = t.text_primary if t.is_light else "#ffffff"
    checkbox_focus_fg = t.text_primary if t.is_light else "#ffffff"
    slider_handle_bg = "#ffffff" if t.is_light else t.text_primary
    warn_hover_bg = "#fde68a" if t.is_light else "#3a2a12"
    warn_hover_fg = t.text_primary if t.is_light else "#ffffff"

    fs = t.font_size
    fs_sm = max(11, fs - 1)
    fs_lg = fs + 1
    fs_hero = fs + 2

    return f"""
QMainWindow {{
    background-color: {t.bg_canvas};
    color: {t.text_primary};
    font-size: {fs}px;
}}
QDialog, QMessageBox, QInputDialog {{
    background-color: {t.bg_surface};
    color: {t.text_primary};
    font-size: {fs}px;
}}
QMessageBox QLabel, QInputDialog QLabel {{
    color: {t.text_primary};
    background-color: transparent;
}}
QWidget#centralRoot {{
    background-color: {root_bg};
    color: {t.text_primary};
    font-size: {fs}px;
}}
QWidget {{
    color: {t.text_primary};
    font-size: {fs}px;
}}
QLabel, QCheckBox {{
    background-color: transparent;
}}

/* Modern Antigravity-style Seamless Titlebar */
QWidget#modernTitleBar {{
    background-color: {titlebar_bg};
    border-bottom: 1px solid {t.border_subtle};
}}
QLabel#titleBarAppTitle {{
    color: {t.text_primary};
    font-size: 12px;
    font-weight: 700;
}}
QPushButton#titleNavBtn {{
    background-color: transparent;
    border: none;
    border-radius: 6px;
    padding: 3px 9px;
    min-height: 18px;
    color: {t.text_muted};
    font-size: 12px;
    font-weight: 500;
}}
QPushButton#titleNavBtn:hover {{
    background-color: {ctrl_bg};
    color: {t.text_primary};
}}
QPushButton#titleWinBtn {{
    background-color: transparent;
    border: none;
    border-radius: 6px;
    padding: 0px;
    min-height: 20px;
}}
QPushButton#titleWinBtn:hover {{
    background-color: {ctrl_bg};
}}
QPushButton#titleCloseBtn {{
    background-color: transparent;
    border: none;
    border-radius: 6px;
    padding: 0px;
    min-height: 20px;
}}
QPushButton#titleCloseBtn:hover {{
    background-color: #E81123;
}}
QLabel#sectionTitle {{
    color: {t.text_primary};
    font-size: {fs}px;
    font-weight: 700;
}}
QLabel#sectionMeta {{
    color: {t.text_muted};
    font-size: {fs_sm}px;
    font-weight: 400;
}}
QLabel#fieldLabel {{
    color: {t.text_secondary};
    font-size: {fs}px;
    font-weight: 500;
}}
QLabel#valueLabel {{
    color: {t.text_primary};
    font-size: {fs_sm}px;
    font-weight: 600;
}}
QLabel#emptyTitle {{
    color: {t.text_secondary};
    font-size: {fs}px;
    font-weight: 600;
}}
QLabel#emptyBody {{
    color: {t.text_muted};
    font-size: {fs_sm}px;
}}

/* Scroll areas stay visually invisible so wallpaper shows through cleanly */
QScrollArea, QScrollArea > QWidget > QWidget {{
    background-color: transparent;
    border: none;
}}

/* Compact Top Microphone Status Bar */
QFrame#micBarOk {{
    background-color: {surf_bg};
    border: 1px solid {t.border_subtle};
    border-radius: {t.radius_lg}px;
}}
QFrame#micBarWarn {{
    background-color: {warn_bar_bg};
    border: 1px solid {t.warn_border};
    border-radius: {t.radius_lg}px;
}}
QLabel#micInstruction {{
    color: {t.text_secondary};
    font-size: {fs_sm}px;
    padding-top: 4px;
}}

/* Hero Speak Composer (Primary Visual Focal Point) */
QFrame#speakHero {{
    background-color: {elev_bg};
    border: 1px solid {t.border_default};
    border-radius: {t.radius_xl}px;
}}

/* Clean Single-Layer Section Cards */
QFrame#sectionCard {{
    background-color: {surf_bg};
    border: 1px solid {t.border_subtle};
    border-radius: {t.radius_lg}px;
}}
QFrame#insetPanel {{
    background-color: {subtle_bg};
    border: 1px solid {t.border_subtle};
    border-radius: {t.radius_md}px;
}}
QFrame#hDivider {{
    background-color: {t.border_subtle};
    max-height: 1px;
    min-height: 1px;
}}

/* Tabs */
QTabWidget::pane {{
    border: none;
    border-top: 1px solid {t.border_subtle};
    background-color: transparent;
    top: -1px;
}}
QTabBar {{
    qproperty-drawBase: 0;
}}
QTabBar::tab {{
    background-color: transparent;
    border: none;
    border-bottom: 2px solid transparent;
    padding: 8px 13px;
    margin-right: 2px;
    color: {t.text_muted};
    font-weight: 600;
    font-size: {fs}px;
}}
QTabBar::tab:selected {{
    color: {t.text_primary};
    border-bottom: 2px solid {t.accent};
}}
QTabBar::tab:hover:!selected {{
    color: {t.text_secondary};
    background-color: {surf_bg};
    border-top-left-radius: {t.radius_sm}px;
    border-top-right-radius: {t.radius_sm}px;
}}
QTabBar::tab:focus {{
    color: {t.text_primary};
    border-bottom: 2px solid {t.focus_ring};
}}

/* Inputs */
QLineEdit {{
    background-color: {input_bg};
    border: 1px solid {t.border_default};
    border-radius: {t.radius_md}px;
    padding: 6px 12px;
    min-height: 24px;
    color: {t.text_primary};
    font-size: {fs_lg}px;
    selection-background-color: {t.accent};
}}
QLineEdit#heroInput {{
    background-color: {input_bg};
    border: 1px solid {t.border_strong};
    border-radius: {t.radius_md}px;
    padding: 8px 14px;
    min-height: 26px;
    color: {t.text_primary};
    font-size: {fs_hero}px;
}}
QLineEdit:hover {{
    border-color: {t.border_strong};
}}
QLineEdit:focus, QLineEdit#heroInput:focus {{
    border: 2px solid {t.focus_ring};
    padding: 7px 13px;
}}
QTextEdit, QPlainTextEdit {{
    background-color: {input_bg};
    border: 1px solid {t.border_default};
    border-radius: {t.radius_md}px;
    padding: 8px 10px;
    color: {t.text_primary};
    font-size: {fs_lg}px;
    selection-background-color: {t.accent};
}}
QTextEdit:hover, QPlainTextEdit:hover {{
    border-color: {t.border_strong};
}}
QTextEdit:focus, QPlainTextEdit:focus {{
    border: 2px solid {t.focus_ring};
}}
QDoubleSpinBox, QSpinBox {{
    background-color: {input_bg};
    border: 1px solid {t.border_default};
    border-radius: {t.radius_md}px;
    padding: 4px 24px 4px 8px;
    min-height: 26px;
    color: {t.text_primary};
}}
QDoubleSpinBox:hover, QSpinBox:hover {{
    border-color: {t.border_strong};
}}
QDoubleSpinBox:focus, QSpinBox:focus {{
    border: 2px solid {t.focus_ring};
}}
QDoubleSpinBox::up-button, QSpinBox::up-button {{
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 22px;
    border-left: 1px solid {t.border_subtle};
    border-bottom: 1px solid {t.border_subtle};
    border-top-right-radius: {max(2, t.radius_md - 1)}px;
    background-color: {surf_bg};
}}
QDoubleSpinBox::down-button, QSpinBox::down-button {{
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 22px;
    border-left: 1px solid {t.border_subtle};
    border-bottom-right-radius: {max(2, t.radius_md - 1)}px;
    background-color: {surf_bg};
}}
QDoubleSpinBox::up-button:hover, QSpinBox::up-button:hover,
QDoubleSpinBox::down-button:hover, QSpinBox::down-button:hover {{
    background-color: {t.bg_control_hover};
}}
QDoubleSpinBox::up-arrow, QSpinBox::up-arrow {{
    {up_arrow_rule}
}}
QDoubleSpinBox::down-arrow, QSpinBox::down-arrow {{
    {down_spin_rule}
}}

/* ComboBoxes */
QComboBox {{
    background-color: {input_bg};
    border: 1px solid {t.border_default};
    border-radius: {t.radius_md}px;
    padding: 4px 28px 4px 10px;
    min-height: 26px;
    color: {t.text_primary};
}}
QComboBox:hover {{
    border-color: {t.border_strong};
}}
QComboBox:focus {{
    border: 2px solid {t.focus_ring};
}}
QComboBox:disabled {{
    color: {t.text_disabled};
    border-color: {t.border_subtle};
}}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 26px;
    border-left: 1px solid {t.border_subtle};
    border-top-right-radius: {max(2, t.radius_md - 1)}px;
    border-bottom-right-radius: {max(2, t.radius_md - 1)}px;
    background-color: {surf_bg};
}}
QComboBox::down-arrow {{
    {arrow_rule}
}}
QComboBox QAbstractItemView {{
    background-color: {t.bg_elevated};
    border: 1px solid {t.border_strong};
    selection-background-color: {t.accent};
    selection-color: #ffffff;
    color: {t.text_primary};
    padding: 4px;
    outline: none;
}}

/* Buttons */
QPushButton {{
    background-color: {ctrl_bg};
    border: 1px solid {t.border_default};
    border-radius: {t.radius_md}px;
    padding: 6px 12px;
    min-height: 20px;
    color: {t.text_primary};
    font-weight: 600;
}}
QPushButton:hover {{
    background-color: {t.bg_control_hover};
    border-color: {t.border_strong};
}}
QPushButton:pressed {{
    background-color: {t.bg_control_pressed};
}}
QPushButton:focus {{
    border: 2px solid {t.focus_ring};
}}
QPushButton:checked {{
    background-color: {t.accent_soft_bg};
    border: 1px solid {t.accent};
    color: {t.text_primary};
}}
QPushButton:checked:focus {{
    border: 2px solid {t.focus_ring};
}}
QPushButton:disabled {{
    background-color: {surf_bg};
    border: 1px solid {t.border_subtle};
    color: {t.text_disabled};
}}

/* Primary CTA (Screenshot 1 neon gradient) */
QPushButton#primaryBtn {{
    background-color: {cta_grad};
    border: 1px solid {t.focus_ring};
    color: #ffffff;
    padding: 6px 18px;
    font-weight: 700;
}}
QPushButton#primaryBtn:hover {{
    background-color: {cta_grad_hover};
    border-color: #ffffff;
}}
QPushButton#primaryBtn:pressed {{
    background-color: {t.accent_pressed};
}}
QPushButton#primaryBtn:focus {{
    border: 2px solid #ffffff;
}}
QPushButton#primaryBtn:disabled {{
    background-color: {ctrl_bg};
    border-color: {t.border_subtle};
    color: {t.text_disabled};
}}

/* Stop action */
QPushButton#stopBtn {{
    background-color: {t.danger_bg};
    border: 1px solid {t.danger_border};
    color: {t.danger_text};
    padding: 6px 14px;
    font-weight: 600;
}}
QPushButton#stopBtn:hover {{
    background-color: {t.danger_hover};
    border-color: {t.danger};
    color: #ffffff;
}}
QPushButton#stopBtn:pressed {{
    background-color: #991b1b;
    color: #ffffff;
}}
QPushButton#stopBtn:focus {{
    border: 2px solid {t.focus_ring};
}}
QPushButton#stopBtn:disabled {{
    background-color: {surf_bg};
    border: 1px solid {t.border_subtle};
    color: {t.text_disabled};
}}

/* Warning CTA */
QPushButton#warnBtn {{
    background-color: {t.warn_bg};
    border: 1px solid {t.warn};
    color: {t.warn_text};
    font-weight: 600;
}}
QPushButton#warnBtn:hover {{
    background-color: {warn_hover_bg};
    color: {warn_hover_fg};
}}
QPushButton#warnBtn:focus {{
    border: 2px solid {t.focus_ring};
}}

/* Ghost / Disclosure buttons */
QPushButton#ghostBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: {t.radius_sm}px;
    padding: 4px 8px;
    min-height: 20px;
    color: {t.text_secondary};
    font-weight: 600;
    font-size: {fs_sm}px;
}}
QPushButton#ghostBtn:hover {{
    background-color: {ctrl_bg};
    color: {t.text_primary};
}}
QPushButton#ghostBtn:focus {{
    border: 2px solid {t.focus_ring};
}}

QPushButton#disclosureBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: {t.radius_sm}px;
    padding: 4px 6px;
    min-height: 22px;
    color: {t.text_secondary};
    font-weight: 600;
    font-size: {fs}px;
    text-align: left;
}}
QPushButton#disclosureBtn:hover {{
    color: {t.text_primary};
    background-color: {elev_bg};
}}
QPushButton#disclosureBtn:focus {{
    border: 2px solid {t.focus_ring};
}}

/* Compact Icon Buttons */
QPushButton#iconBtn {{
    background-color: {ctrl_bg};
    border: 1px solid {t.border_default};
    border-radius: {t.radius_md}px;
    padding: 0px;
    min-height: 20px;
    font-size: {fs_lg}px;
}}
QPushButton#iconBtn:hover {{
    background-color: {t.bg_control_hover};
    border-color: {t.border_strong};
}}
QPushButton#iconBtn:focus {{
    border: 2px solid {t.focus_ring};
}}
QPushButton#iconBtn:disabled {{
    background-color: {surf_bg};
    border-color: {t.border_subtle};
    color: {t.text_disabled};
}}

/* Interactive Hotkey Binder Button */
QPushButton#hotkeyBindBtn {{
    background-color: {elev_bg};
    border: 1px solid {t.border_strong};
    border-radius: {t.radius_md}px;
    padding: 4px 12px;
    min-height: 22px;
    color: {t.text_primary};
    font-weight: 700;
    font-size: {fs_sm}px;
}}
QPushButton#hotkeyBindBtn:hover {{
    background-color: {t.bg_control_hover};
    border-color: {t.accent};
}}
QPushButton#hotkeyBindBtn:focus {{
    border: 2px solid {t.focus_ring};
}}
QPushButton#hotkeyBindBtn:disabled {{
    background-color: {surf_bg};
    border-color: {t.border_subtle};
    color: {t.text_disabled};
}}
QPushButton#hotkeyBindBtn[recording="true"] {{
    background-color: {t.accent_soft_bg};
    border: 2px solid {t.accent};
    color: {t.text_primary};
}}

/* Theme Preset Swatch Buttons */
QPushButton#themePresetBtn {{
    background-color: {elev_bg};
    border: 1px solid {t.border_default};
    border-radius: {t.radius_md}px;
    padding: 6px 10px;
    color: {t.text_primary};
    font-weight: 600;
    font-size: {fs_sm}px;
    text-align: left;
}}
QPushButton#themePresetBtn:hover {{
    border-color: {t.border_strong};
    background-color: {t.bg_control_hover};
}}
QPushButton#themePresetBtnActive {{
    background-color: {t.accent_soft_bg};
    border: 2px solid {t.accent};
    border-radius: {t.radius_md}px;
    padding: 5px 9px;
    color: {t.text_primary};
    font-weight: 700;
    font-size: {fs_sm}px;
    text-align: left;
}}

/* Quick Phrase Chips */
QPushButton#phraseBtn {{
    background-color: {elev_bg};
    border: 1px solid {t.border_default};
    border-radius: {t.radius_md}px;
    padding: 5px 6px;
    color: {t.text_primary};
    font-weight: 500;
    font-size: {fs_sm}px;
}}
QPushButton#phraseBtn:hover {{
    background-color: {t.accent_soft_bg};
    border-color: {t.accent};
}}
QPushButton#phraseBtn:pressed {{
    background-color: {t.bg_control_pressed};
}}
QPushButton#phraseBtn:focus {{
    border: 2px solid {t.focus_ring};
}}

/* Soundboard Slot Cards */
QFrame#sfxCard {{
    background-color: {subtle_bg};
    border: 1px dashed {t.border_default};
    border-radius: {t.radius_lg}px;
}}
QFrame#sfxCardLoaded {{
    background-color: {elev_bg};
    border: 1px solid {t.border_strong};
    border-radius: {t.radius_lg}px;
}}
QFrame#sfxCardActive {{
    background-color: {t.accent_soft_bg};
    border: 1px solid {t.focus_ring};
    border-radius: {t.radius_lg}px;
}}
QLabel#sfxKeyBadge {{
    background-color: {t.accent_soft_bg};
    border: 1px solid {t.accent_soft_border};
    border-radius: {t.radius_sm}px;
    color: {soft_accent_fg};
    font-weight: 700;
    font-size: {fs_sm}px;
    padding: 2px 6px;
}}
QPushButton#sfxPlayBtn {{
    background-color: {t.accent_soft_bg};
    border: 1px solid {t.accent_soft_border};
    border-radius: {t.radius_md}px;
    color: {soft_accent_fg};
    padding: 0px;
    min-height: 20px;
}}
QPushButton#sfxPlayBtn:hover {{
    background-color: {t.accent};
    border-color: {t.accent_hover};
    color: #ffffff;
}}
QPushButton#sfxPlayBtn:focus {{
    border: 2px solid {t.focus_ring};
}}
QPushButton#sfxPlayBtn:disabled {{
    background-color: {surf_bg};
    border-color: {t.border_subtle};
    color: {t.text_disabled};
}}

/* History & Clones Lists */
QListWidget {{
    background-color: {subtle_bg};
    border: 1px solid {t.border_subtle};
    border-radius: {t.radius_md}px;
    padding: 4px;
    color: {t.text_primary};
    outline: none;
}}
QListWidget:focus {{
    border: 2px solid {t.focus_ring};
}}
QListWidget::item {{
    padding: 6px 10px;
    border-radius: {t.radius_sm}px;
    color: {t.text_primary};
}}
QListWidget::item:hover {{
    background-color: {elev_bg};
}}
QListWidget::item:selected {{
    background-color: {t.accent_soft_bg};
    color: {selected_item_fg};
}}

/* CheckBoxes */
QCheckBox {{
    spacing: 8px;
    color: {t.text_primary};
    font-weight: 500;
    padding: 3px 2px;
}}
QCheckBox:focus {{
    color: {checkbox_focus_fg};
}}
QCheckBox::indicator {{
    width: 17px;
    height: 17px;
    border-radius: 4px;
    border: 1px solid {t.border_strong};
    background-color: {input_bg};
}}
QCheckBox::indicator:hover {{
    border-color: {t.accent_hover};
}}
QCheckBox::indicator:focus {{
    border: 2px solid {t.focus_ring};
}}
QCheckBox::indicator:checked {{
    background-color: {t.accent};
    border-color: {t.accent_hover};
    {check_img_rule}
}}

/* Sliders */
QSlider {{
    min-height: 24px;
}}
QSlider::groove:horizontal {{
    height: 5px;
    background: {t.border_default};
    border-radius: 3px;
}}
QSlider::sub-page:horizontal {{
    background: {t.accent};
    border-radius: 3px;
}}
QSlider::handle:horizontal {{
    background: {slider_handle_bg};
    border: 2px solid {t.accent};
    width: 14px;
    height: 14px;
    margin: -6px 0;
    border-radius: 8px;
}}
QSlider::handle:horizontal:hover {{
    background: #ffffff;
    border-color: {t.focus_ring};
}}
QSlider:focus {{
    border: 1px solid {t.focus_ring};
    border-radius: 4px;
}}

/* Footer Status Strip */
QFrame#footerBar {{
    background-color: {footer_bg};
    border-top: 1px solid {t.border_subtle};
    border-radius: {t.radius_md if has_wallpaper else 0}px;
}}
QPushButton::menu-indicator {{
    subcontrol-origin: padding;
    subcontrol-position: right center;
    right: 6px;
    width: 10px;
}}

/* Sleek Modern ScrollBars (no Windows 95 checkerboard track!) */
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 4px 2px 4px 2px;
    border: none;
}}
QScrollBar::handle:vertical {{
    background: {_hex_to_rgba(t.text_muted, 0.32)};
    border-radius: 3px;
    min-height: 36px;
}}
QScrollBar::handle:vertical:hover {{
    background: {_hex_to_rgba(t.accent_hover, 0.78)};
}}
QScrollBar::handle:vertical:pressed {{
    background: {t.accent};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
    width: 0px;
    background: none;
    border: none;
}}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: none;
    border: none;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 2px 4px 2px 4px;
    border: none;
}}
QScrollBar::handle:horizontal {{
    background: {_hex_to_rgba(t.text_muted, 0.32)};
    border-radius: 3px;
    min-width: 36px;
}}
QScrollBar::handle:horizontal:hover {{
    background: {_hex_to_rgba(t.accent_hover, 0.78)};
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    width: 0px;
    height: 0px;
    background: none;
    border: none;
}}

/* Menus */
QMenu {{
    background-color: {t.bg_elevated};
    border: 1px solid {t.border_strong};
    border-radius: {t.radius_md}px;
    padding: 5px;
    color: {t.text_primary};
}}
QMenu::item {{
    padding: 7px 24px 7px 12px;
    border-radius: {t.radius_sm}px;
    background-color: transparent;
    color: {t.text_primary};
}}
QMenu::item:selected {{
    background-color: {t.accent};
    color: #ffffff;
}}
QMenu::item:disabled {{
    color: {t.text_disabled};
}}
QMenu::separator {{
    height: 1px;
    background: {t.border_subtle};
    margin: 5px 8px;
}}
QMenu::indicator {{
    width: 14px;
    height: 14px;
    margin-left: 4px;
}}
"""


def build_overlay_stylesheet(
    t: ThemeTokens = TOKENS,
    arrow_png_path: str = "",
    *,
    has_wallpaper: bool = False,
    card_opacity: int = 84,
) -> str:
    arrow_rule = (
        f'image: url("{arrow_png_path}"); width: 12px; height: 12px;'
        if arrow_png_path
        else "width: 9px; height: 9px;"
    )
    check_png = arrow_png_path.replace("chevron_down.png", "checkmark.png") if arrow_png_path else ""
    check_img_rule = f'image: url("{check_png}");' if check_png else ""

    alpha = max(0.45, min(1.0, float(card_opacity) / 100.0)) if has_wallpaper else 1.0
    ov_bg = "transparent" if has_wallpaper else (t.bg_surface if t.is_light else t.bg_canvas)
    ov_input = _hex_to_rgba(t.bg_input, min(1.0, alpha + 0.08)) if has_wallpaper else t.bg_input
    ov_elev = _hex_to_rgba(t.bg_elevated, min(1.0, alpha + 0.05)) if has_wallpaper else t.bg_elevated
    ov_ctrl = _hex_to_rgba(t.bg_control, min(1.0, alpha + 0.05)) if has_wallpaper else t.bg_control
    soft_accent_fg = t.accent if t.is_light else "#e0f2fe"
    cta_grad = f"qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.wave_start}, stop:0.50 {t.accent}, stop:1 {t.wave_end})"
    cta_grad_hover = f"qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.wave_start}, stop:0.42 {t.accent_hover}, stop:1 {t.wave_end})"

    ov_btn_grad = (
        ov_ctrl
        if (has_wallpaper or t.is_light)
        else f"qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {t.bg_control_hover}, stop:1 {t.bg_elevated})"
    )
    ov_stop_grad = (
        t.danger_bg
        if t.is_light
        else "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(190, 42, 68, 0.42), stop:1 rgba(110, 22, 38, 0.50))"
    )
    pill_r = max(11, t.radius_md)
    combo_r = max(13, t.radius_md + 2)
    ov_r = max(16, t.radius_xl + 2)

    return f"""
QDialog {{
    background-color: {ov_bg};
    border: 1.5px solid {t.border_strong};
    border-radius: {ov_r}px;
}}
QLabel {{
    color: {t.text_secondary};
    font-weight: 500;
    font-size: 12px;
    background: transparent;
}}
QLabel#ovAppTitle {{
    color: {t.text_primary};
    font-weight: 700;
    font-size: 14px;
}}
QLabel#ovSubtitle {{
    color: {t.text_muted};
    font-weight: 500;
    font-size: 12px;
}}
QFrame#ovVDivider {{
    background-color: {t.border_default};
    max-width: 1px;
    min-width: 1px;
    margin: 2px 4px;
}}
QLineEdit {{
    background-color: {ov_input};
    border: 1.5px solid {t.accent_soft_border};
    border-radius: {pill_r}px;
    padding: 7px 15px;
    color: {t.text_primary};
    font-size: 14px;
    selection-background-color: {t.accent};
}}
QLineEdit:focus, QLineEdit[textMode="true"] {{
    border-color: {t.focus_ring};
}}
QComboBox {{
    background-color: {ov_elev};
    border: 1px solid {t.border_default};
    border-radius: {combo_r}px;
    padding: 3px 28px 3px 12px;
    color: {t.text_primary};
    font-size: 12px;
    font-weight: 500;
    min-height: 26px;
}}
QComboBox:hover {{
    border-color: {t.border_strong};
}}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow {{ {arrow_rule} }}
QComboBox QAbstractItemView {{
    background-color: {t.bg_elevated};
    border: 1px solid {t.border_strong};
    selection-background-color: {t.accent};
    selection-color: #ffffff;
    color: {t.text_primary};
    padding: 4px;
    outline: none;
}}
QPushButton {{
    background-color: {ov_btn_grad};
    border: 1px solid {t.border_default};
    border-radius: {pill_r}px;
    padding: 4px 13px;
    color: {t.text_primary};
    font-weight: 600;
    font-size: 12px;
}}
QPushButton:hover {{
    background-color: {t.bg_control_hover};
    border-color: {t.border_strong};
}}
QPushButton:checked {{
    background-color: {t.accent_soft_bg};
    border-color: {t.focus_ring};
    color: {t.text_primary};
}}
QPushButton#ovIconBtn {{
    padding: 0px;
    min-width: 32px;
    border-radius: {pill_r}px;
}}
QPushButton#ovSend {{
    background-color: {cta_grad};
    border: 1px solid {t.focus_ring};
    border-radius: {pill_r}px;
    color: #ffffff;
    font-weight: 700;
    font-size: 13px;
    padding: 6px 20px;
}}
QPushButton#ovSend:hover {{
    background-color: {cta_grad_hover};
    border-color: #ffffff;
}}
QPushButton#ovStop {{
    background-color: {ov_stop_grad};
    border: 1px solid {t.danger_border};
    border-radius: {pill_r}px;
    color: {t.danger_text};
    padding: 4px 14px;
}}
QPushButton#ovStop:hover {{
    background-color: {t.danger_hover};
    border-color: {t.danger};
    color: #ffffff;
}}
QPushButton#ovSfxPill {{
    background-color: {ov_elev};
    border: 1px solid {t.border_default};
    border-radius: {pill_r}px;
    padding: 4px 12px;
    color: {t.text_primary};
    font-size: 12px;
    font-weight: 500;
    text-align: left;
}}
QPushButton#ovSfxPill:hover {{
    background-color: {t.accent_soft_bg};
    border-color: {t.focus_ring};
}}
QPushButton#ovSfxPillEmpty {{
    background-color: {t.bg_subtle};
    border: 1px dashed {t.border_default};
    border-radius: {pill_r}px;
    padding: 4px 12px;
    color: {t.text_muted};
    font-size: 12px;
    font-weight: 500;
    text-align: left;
}}
QPushButton#ovLbStart {{
    background-color: {t.accent_soft_bg};
    border: 1px solid {t.accent_soft_border};
    border-radius: {pill_r}px;
    padding: 4px 13px;
    color: {soft_accent_fg};
    font-weight: 600;
    font-size: 12px;
}}
QPushButton#ovLbStart:hover {{
    background-color: {t.accent};
    border-color: {t.focus_ring};
    color: #ffffff;
}}
QPushButton#ovLbStop {{
    background-color: {ov_stop_grad};
    border: 1px solid {t.danger_border};
    border-radius: {pill_r}px;
    padding: 4px 13px;
    color: {t.danger_text};
    font-weight: 600;
    font-size: 12px;
}}
QPushButton#ovLbStop:hover {{
    background-color: {t.danger_hover};
    color: #ffffff;
}}
QPushButton#ovSfxPillFlash {{
    background-color: {t.accent};
    border: 1px solid {t.focus_ring};
    border-radius: {pill_r}px;
    padding: 4px 12px;
    color: #ffffff;
    font-size: 12px;
    font-weight: 700;
    text-align: left;
}}
QCheckBox {{
    color: {t.text_secondary};
    font-size: 12px;
    font-weight: 500;
    spacing: 7px;
}}
QCheckBox::indicator {{
    width: 18px;
    height: 18px;
    border-radius: 6px;
    border: 1px solid {t.border_strong};
    background-color: {ov_input};
}}
QCheckBox::indicator:checked {{
    background-color: {t.accent};
    border-color: {t.accent_hover};
    {check_img_rule}
}}
"""
