from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import threading
import time
from pathlib import Path
from typing import Callable, Optional, Set

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
WM_APP_SYNC_HOTKEY = 0x8001
HOTKEY_ID_MAIN = 0x5A01
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000
THREAD_PRIORITY_HIGHEST = 2

VK_BACK = 0x08
VK_TAB = 0x09
VK_RETURN = 0x0D
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_PAUSE = 0x13
VK_CAPITAL = 0x14
VK_ESCAPE = 0x1B
VK_SPACE = 0x20
VK_PRIOR = 0x21
VK_NEXT = 0x22
VK_END = 0x23
VK_HOME = 0x24
VK_LEFT = 0x25
VK_UP = 0x26
VK_RIGHT = 0x27
VK_DOWN = 0x28
VK_SNAPSHOT = 0x2C
VK_INSERT = 0x2D
VK_DELETE = 0x2E
VK_A = 0x41
VK_C = 0x43
VK_V = 0x56
VK_X = 0x58
VK_Z = 0x5A
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_F4 = 0x73
VK_NUMLOCK = 0x90
VK_SCROLL = 0x91
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
VK_RMENU = 0xA5
VK_OEM_3 = 0xC0  # ` / ~ / ё key under Esc

PURE_MODIFIER_VKS: Set[int] = {
    VK_SHIFT,
    VK_LSHIFT,
    VK_RSHIFT,
    VK_CONTROL,
    VK_LCONTROL,
    VK_RCONTROL,
    VK_MENU,
    VK_LMENU,
    VK_RMENU,
    VK_LWIN,
    VK_RWIN,
}

MODIFIER_VKS: Set[int] = PURE_MODIFIER_VKS | {
    VK_CAPITAL,
    VK_NUMLOCK,
    VK_SCROLL,
}

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
CF_UNICODETEXT = 13

LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wt.WPARAM, wt.LPARAM)


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wt.DWORD),
        ("scanCode", wt.DWORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


# Explicit 64-bit safe Win32 signatures
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD]
user32.SetWindowsHookExW.restype = wt.HHOOK
user32.CallNextHookEx.argtypes = [wt.HHOOK, ctypes.c_int, wt.WPARAM, wt.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = [wt.HHOOK]
user32.UnhookWindowsHookEx.restype = wt.BOOL
user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
user32.GetMessageW.restype = wt.BOOL
user32.PeekMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT]
user32.PeekMessageW.restype = wt.BOOL
user32.IsClipboardFormatAvailable.argtypes = [wt.UINT]
user32.IsClipboardFormatAvailable.restype = wt.BOOL
user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.PostThreadMessageW.restype = wt.BOOL
user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wt.HWND
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.SetForegroundWindow.restype = wt.BOOL
user32.BringWindowToTop.argtypes = [wt.HWND]
user32.BringWindowToTop.restype = wt.BOOL
user32.SetActiveWindow.argtypes = [wt.HWND]
user32.SetActiveWindow.restype = wt.HWND
user32.SetFocus.argtypes = [wt.HWND]
user32.SetFocus.restype = wt.HWND
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.ShowWindow.restype = wt.BOOL
user32.IsIconic.argtypes = [wt.HWND]
user32.IsIconic.restype = wt.BOOL
user32.AllowSetForegroundWindow.argtypes = [wt.DWORD]
user32.AllowSetForegroundWindow.restype = wt.BOOL
user32.AttachThreadInput.argtypes = [wt.DWORD, wt.DWORD, wt.BOOL]
user32.AttachThreadInput.restype = wt.BOOL
user32.SetWindowPos.argtypes = [
    wt.HWND,
    wt.HWND,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wt.UINT,
]
user32.SetWindowPos.restype = wt.BOOL
user32.keybd_event.argtypes = [wt.BYTE, wt.BYTE, wt.DWORD, ctypes.c_size_t]
user32.keybd_event.restype = None
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.GetWindowTextLengthW.argtypes = [wt.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetKeyboardLayout.argtypes = [wt.DWORD]
user32.GetKeyboardLayout.restype = wt.HKL
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetKeyState.argtypes = [ctypes.c_int]
user32.GetKeyState.restype = ctypes.c_short
user32.MapVirtualKeyW.argtypes = [wt.UINT, wt.UINT]
user32.MapVirtualKeyW.restype = wt.UINT
user32.GetKeyNameTextW.argtypes = [wt.LONG, wt.LPWSTR, ctypes.c_int]
user32.GetKeyNameTextW.restype = ctypes.c_int
user32.ToUnicodeEx.argtypes = [
    wt.UINT,
    wt.UINT,
    ctypes.POINTER(ctypes.c_ubyte),
    wt.LPWSTR,
    ctypes.c_int,
    wt.UINT,
    wt.HKL,
]
user32.ToUnicodeEx.restype = ctypes.c_int
user32.OpenClipboard.argtypes = [wt.HWND]
user32.OpenClipboard.restype = wt.BOOL
user32.CloseClipboard.argtypes = []
user32.CloseClipboard.restype = wt.BOOL
user32.GetClipboardData.argtypes = [wt.UINT]
user32.GetClipboardData.restype = wt.HANDLE
user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
user32.RegisterHotKey.restype = wt.BOOL
user32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
user32.UnregisterHotKey.restype = wt.BOOL

kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.CloseHandle.argtypes = [wt.HANDLE]
kernel32.CloseHandle.restype = wt.BOOL
kernel32.QueryFullProcessImageNameW.argtypes = [
    wt.HANDLE,
    wt.DWORD,
    wt.LPWSTR,
    ctypes.POINTER(wt.DWORD),
]
kernel32.QueryFullProcessImageNameW.restype = wt.BOOL
kernel32.GetCurrentThreadId.argtypes = []
kernel32.GetCurrentThreadId.restype = wt.DWORD
kernel32.GetCurrentThread.argtypes = []
kernel32.GetCurrentThread.restype = wt.HANDLE
kernel32.SetThreadPriority.argtypes = [wt.HANDLE, ctypes.c_int]
kernel32.SetThreadPriority.restype = wt.BOOL
kernel32.GlobalLock.argtypes = [wt.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wt.HGLOBAL]
kernel32.GlobalUnlock.restype = wt.BOOL


def _get_process_name(pid: int) -> str:
    if not pid:
        return ""
    hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not hproc:
        return ""
    try:
        size = wt.DWORD(512)
        buf = ctypes.create_unicode_buffer(512)
        if kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(size)):
            return Path(buf.value).name.lower()
        return ""
    finally:
        kernel32.CloseHandle(hproc)


def _get_window_title(hwnd: int) -> str:
    if not hwnd:
        return ""
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


_HOOK_MOD_HINT: Optional[tuple[bool, bool, bool]] = None


def _read_clipboard_text() -> str:
    if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
        return ""
    if not user32.OpenClipboard(None):
        return ""
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return ""
        try:
            return ctypes.wstring_at(ptr) or ""
        finally:
            kernel32.GlobalUnlock(handle)
    except Exception:
        return ""
    finally:
        user32.CloseClipboard()


def _is_key_down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def _vk_to_unicode(vk: int, scan: int, tid: int) -> str:
    state = (ctypes.c_ubyte * 256)()
    hint = _HOOK_MOD_HINT
    if hint is not None:
        ctrl, shift, alt = hint
    else:
        ctrl = _is_key_down(VK_CONTROL) or _is_key_down(VK_LCONTROL) or _is_key_down(VK_RCONTROL)
        shift = _is_key_down(VK_SHIFT) or _is_key_down(VK_LSHIFT) or _is_key_down(VK_RSHIFT)
        alt = _is_key_down(VK_MENU) or _is_key_down(VK_LMENU) or _is_key_down(VK_RMENU)
    if shift:
        state[VK_SHIFT] = 0x80
    if ctrl:
        state[VK_CONTROL] = 0x80
    if alt:
        state[VK_MENU] = 0x80
    if user32.GetKeyState(VK_CAPITAL) & 0x0001:
        state[VK_CAPITAL] = 0x01

    hkl = user32.GetKeyboardLayout(tid)
    buf = ctypes.create_unicode_buffer(8)
    # Flag 0x4: do not disturb keyboard dead-key state of the target window
    count = user32.ToUnicodeEx(vk, scan, state, buf, 8, 0x4, hkl)
    if count > 0:
        return buf.value[:count]
    return ""


STEAM_PROCESSES: Set[str] = {"steamwebhelper.exe", "steam.exe"}


SW_SHOWNOACTIVATE = 4
SW_SHOW = 5
SW_RESTORE = 9
HWND_TOPMOST = wt.HWND(-1)
HWND_NOTOPMOST = wt.HWND(-2)
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOREDRAW = 0x0008
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040
SWP_NOOWNERZORDER = 0x0200
GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
ASFW_ANY = 0xFFFFFFFF

_GetWindowLongPtr = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
_GetWindowLongPtr.argtypes = [wt.HWND, ctypes.c_int]
_GetWindowLongPtr.restype = ctypes.c_ssize_t
_SetWindowLongPtr = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
_SetWindowLongPtr.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]
_SetWindowLongPtr.restype = ctypes.c_ssize_t


def show_overlay_no_activate(hwnd: int, *, cycle_topmost: bool = True) -> None:
    """Show overlay topmost WITHOUT stealing Windows focus from fullscreen/borderless games."""
    if not hwnd:
        return
    try:
        target = wt.HWND(hwnd)
        ex_style = _GetWindowLongPtr(target, GWL_EXSTYLE)
        new_style = ex_style | WS_EX_NOACTIVATE | WS_EX_TOPMOST | WS_EX_TOOLWINDOW
        if new_style != ex_style:
            _SetWindowLongPtr(target, GWL_EXSTYLE, new_style)
            user32.SetWindowPos(
                target,
                None,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
            )
        user32.ShowWindow(target, SW_SHOWNOACTIVATE)
        if cycle_topmost:
            # Force Windows DWM to re-promote the overlay above borderless WS_POPUP DX12 games.
            user32.SetWindowPos(
                target,
                HWND_NOTOPMOST,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER | SWP_NOREDRAW,
            )
        user32.SetWindowPos(
            target,
            HWND_TOPMOST,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER | SWP_SHOWWINDOW,
        )
    except Exception:
        pass


def raise_overlay_topmost(hwnd: int) -> None:
    """Gently re-assert topmost Z-order without cycling/flicker or focus steal."""
    if not hwnd:
        return
    try:
        target = wt.HWND(hwnd)
        user32.SetWindowPos(
            target,
            HWND_TOPMOST,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER,
        )
    except Exception:
        pass


def force_foreground_window(hwnd: int, topmost: bool = False) -> bool:
    """Reliably give Windows keyboard focus to `hwnd` even when triggered by a global hotkey."""
    if not hwnd:
        return False
    try:
        target = wt.HWND(hwnd)
        if user32.IsIconic(target):
            user32.ShowWindow(target, SW_RESTORE)
        else:
            user32.ShowWindow(target, SW_SHOW)

        if topmost:
            user32.SetWindowPos(
                target,
                HWND_TOPMOST,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW,
            )

        fg = user32.GetForegroundWindow()
        if fg == hwnd:
            user32.SetActiveWindow(target)
            user32.SetFocus(target)
            return True

        cur_tid = kernel32.GetCurrentThreadId()
        fg_pid = wt.DWORD(0)
        fg_tid = user32.GetWindowThreadProcessId(fg, ctypes.byref(fg_pid)) if fg else 0
        tgt_pid = wt.DWORD(0)
        tgt_tid = user32.GetWindowThreadProcessId(target, ctypes.byref(tgt_pid))

        user32.AllowSetForegroundWindow(ASFW_ANY)

        attached_fg = False
        attached_tgt = False
        try:
            if fg_tid and fg_tid != cur_tid:
                attached_fg = bool(user32.AttachThreadInput(fg_tid, cur_tid, True))
            if tgt_tid and tgt_tid != cur_tid and tgt_tid != fg_tid:
                attached_tgt = bool(user32.AttachThreadInput(tgt_tid, cur_tid, True))

            user32.BringWindowToTop(target)
            user32.SetForegroundWindow(target)
            user32.SetActiveWindow(target)
            user32.SetFocus(target)
        finally:
            if attached_tgt:
                user32.AttachThreadInput(tgt_tid, cur_tid, False)
            if attached_fg:
                user32.AttachThreadInput(fg_tid, cur_tid, False)

        # Fallback if Windows foreground lock still held focus in another app:
        # a brief synthetic Alt press+release unlocks SetForegroundWindow on Windows 10/11.
        if user32.GetForegroundWindow() != hwnd:
            user32.keybd_event(VK_MENU, 0, KEYEVENTF_EXTENDEDKEY, 0)
            user32.keybd_event(VK_MENU, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0)
            user32.BringWindowToTop(target)
            user32.SetForegroundWindow(target)
            user32.SetActiveWindow(target)
            user32.SetFocus(target)

        return user32.GetForegroundWindow() == hwnd
    except Exception:
        return False


_EXTENDED_KEY_VKS: Set[int] = {
    VK_PRIOR,
    VK_NEXT,
    VK_END,
    VK_HOME,
    VK_LEFT,
    VK_UP,
    VK_RIGHT,
    VK_DOWN,
    VK_INSERT,
    VK_DELETE,
    VK_SNAPSHOT,
    VK_NUMLOCK,
    0x6F,  # Numpad /
}

_VK_LABEL_MAP: dict[int, str] = {
    VK_TAB: "Tab",
    VK_PAUSE: "Pause",
    VK_CAPITAL: "CapsLock",
    VK_SPACE: "Space",
    VK_PRIOR: "PgUp",
    VK_NEXT: "PgDn",
    VK_END: "End",
    VK_HOME: "Home",
    VK_LEFT: "Left",
    VK_UP: "Up",
    VK_RIGHT: "Right",
    VK_DOWN: "Down",
    VK_SNAPSHOT: "PrtSc",
    VK_INSERT: "Insert",
    VK_DELETE: "Delete",
    VK_NUMLOCK: "NumLock",
    VK_SCROLL: "ScrollLock",
    0x6A: "Num *",
    0x6B: "Num +",
    0x6D: "Num -",
    0x6E: "Num .",
    0x6F: "Num /",
    0xBA: ";",
    0xBB: "=",
    0xBC: ",",
    0xBD: "-",
    0xBE: ".",
    0xBF: "/",
    0xDB: "[",
    0xDC: "\\",
    0xDD: "]",
    0xDE: "'",
    0xE2: "\\",
}


def normalize_hotkey_mods(mods: str) -> str:
    """Normalize modifier string into canonical order: Ctrl+Alt+Shift."""
    if not mods:
        return ""
    tokens = {t.strip().lower() for t in str(mods).split("+") if t.strip()}
    ordered = []
    for canon in ("Ctrl", "Alt", "Shift"):
        if canon.lower() in tokens:
            ordered.append(canon)
    return "+".join(ordered)


def is_printable_overlay_vk(vk: int) -> bool:
    """Return True if a plain VK code normally produces text in the overlay input."""
    return (
        vk == VK_OEM_3
        or (0x30 <= vk <= 0x39)
        or (0x41 <= vk <= 0x5A)
        or (0xBA <= vk <= 0xDF)
        or vk == 0xE2
        or vk == VK_SPACE
    )


def is_safe_inside_own_app(vk: int, mods: str) -> bool:
    """Return True if this hotkey won't collide with normal typing/editing inside ZhanulVoice."""
    norm = normalize_hotkey_mods(mods)
    parts = set(norm.split("+")) if norm else set()
    if "Alt" in parts:
        return True
    if "Ctrl" in parts and vk not in (
        VK_A,
        VK_C,
        VK_V,
        VK_X,
        VK_Z,
        VK_BACK,
        VK_LEFT,
        VK_RIGHT,
        VK_HOME,
        VK_END,
    ):
        return True
    if 0x70 <= vk <= 0x87:  # F1..F24
        return True
    if vk in (VK_INSERT, VK_PRIOR, VK_NEXT, VK_PAUSE, VK_CAPITAL, VK_SCROLL):
        return True
    if 0x6A <= vk <= 0x6F:  # Numpad math ops
        return True
    return False


def format_hotkey_label(vk: int, mods: str = "", lang: str = "ru") -> str:
    """Format a Win32 VK + modifiers string into a concise human-readable key badge."""
    try:
        vk_int = int(vk)
    except Exception:
        vk_int = VK_OEM_3
    if not (1 <= vk_int <= 0xFE):
        vk_int = VK_OEM_3
    if vk_int == VK_OEM_3:
        key_name = "` (ё)" if lang == "ru" else "`"
    elif 0x70 <= vk_int <= 0x87:
        key_name = f"F{vk_int - 0x6F}"
    elif 0x30 <= vk_int <= 0x39:
        key_name = chr(vk_int)
    elif 0x41 <= vk_int <= 0x5A:
        key_name = chr(vk_int)
    elif 0x60 <= vk_int <= 0x69:
        key_name = f"Num {vk_int - 0x60}"
    elif vk_int in _VK_LABEL_MAP:
        key_name = _VK_LABEL_MAP[vk_int]
    else:
        key_name = ""
        try:
            scan = int(user32.MapVirtualKeyW(vk_int, 0))
            if scan:
                lparam = scan << 16
                if vk_int in _EXTENDED_KEY_VKS:
                    lparam |= 1 << 24
                buf = ctypes.create_unicode_buffer(64)
                n = int(user32.GetKeyNameTextW(lparam, buf, 64))
                if n > 0:
                    key_name = buf.value.strip()
        except Exception:
            key_name = ""
        if not key_name:
            key_name = f"Key 0x{vk_int:02X}"

    norm = normalize_hotkey_mods(mods)
    if not norm:
        return key_name
    return f"{norm.replace('+', ' + ')} + {key_name}"


class SteamChatWatcher:
    """Watches text typed into Steam Chat windows and emits complete messages on Enter.

    Also supports global quick-speak overlay hotkeys:
      - Customizable main overlay key/combo (default ` / ё, VK_OEM_3)
      - Ctrl+Shift+Space anytime
    """

    def __init__(
        self,
        on_message: Callable[[str, str], None],
        on_buffer_changed: Optional[Callable[[str, str], None]] = None,
        on_quick_hotkey: Optional[Callable[[int], None]] = None,
        on_overlay_key: Optional[Callable[[str, str], None]] = None,
        on_stop_all_hotkey: Optional[Callable[[], None]] = None,
    ):
        self._on_message = on_message
        self._on_buffer_changed = on_buffer_changed
        self._on_quick_hotkey = on_quick_hotkey
        self._on_overlay_key = on_overlay_key
        self._on_stop_all_hotkey = on_stop_all_hotkey

        self.enabled: bool = True
        self._tilde_overlay_enabled: bool = True
        self.ignore_slash_commands: bool = True
        self._own_pid: int = os.getpid()

        self._thread: Optional[threading.Thread] = None
        self._thread_id: Optional[int] = None
        self._hook_id: Optional[int] = None
        self._hook_proc: Optional[HOOKPROC] = None
        self._registered_hotkey: bool = False
        self._last_ll_event_ts: float = 0.0

        self._overlay_capture: bool = False
        self._suppressed_vks: Set[int] = set()
        self._passed_down_vks: Set[int] = set()
        self._pre_overlay_held_vks: Set[int] = set()

        # Configurable main overlay hotkey (default: ` / ё, no modifiers)
        self._overlay_vk: int = VK_OEM_3
        self._overlay_mods: str = ""
        self._overlay_req_ctrl: bool = False
        self._overlay_req_alt: bool = False
        self._overlay_req_shift: bool = False
        self._key_capture_cb: Optional[Callable[[int, str], None]] = None

        # Configurable global "reset all mic audio" hotkey: [mod/letter/`] + [0..9]
        self._stop_mod_key: str = "Alt"
        self._stop_digit_vk: int = 0x30
        self._stop_numpad_vk: int = 0x60
        self._last_stop_ts: float = 0.0

        self._buffer: str = ""
        self._select_all: bool = False
        self._last_hwnd: int = 0
        self._last_hotkey_ts: float = 0.0

    @property
    def tilde_overlay_enabled(self) -> bool:
        return self._tilde_overlay_enabled

    @tilde_overlay_enabled.setter
    def tilde_overlay_enabled(self, value: bool) -> None:
        new_val = bool(value)
        if new_val != self._tilde_overlay_enabled:
            self._tilde_overlay_enabled = new_val
            self._request_hotkey_sync()

    def _request_hotkey_sync(self) -> None:
        tid = self._thread_id
        if tid:
            user32.PostThreadMessageW(tid, WM_APP_SYNC_HOTKEY, 0, 0)

    def _sync_kernel_hotkey(self) -> None:
        """Keep kernel-level RegisterHotKey fallback synced (non-printable / Ctrl / Alt binds only)."""
        if self._registered_hotkey:
            try:
                user32.UnregisterHotKey(None, HOTKEY_ID_MAIN)
            except Exception:
                pass
            self._registered_hotkey = False

        if not self._tilde_overlay_enabled or self._key_capture_cb is not None or not self._overlay_vk:
            return
        if not is_safe_inside_own_app(self._overlay_vk, self._overlay_mods):
            return

        fs_mods = MOD_NOREPEAT
        if self._overlay_req_ctrl:
            fs_mods |= MOD_CONTROL
        if self._overlay_req_alt:
            fs_mods |= MOD_ALT
        if self._overlay_req_shift:
            fs_mods |= MOD_SHIFT
        try:
            ok = user32.RegisterHotKey(None, HOTKEY_ID_MAIN, fs_mods, self._overlay_vk)
            self._registered_hotkey = bool(ok)
        except Exception:
            self._registered_hotkey = False

    def _reinstall_hook(self) -> None:
        if self._hook_id:
            try:
                user32.UnhookWindowsHookEx(self._hook_id)
            except Exception:
                pass
            self._hook_id = None
        if self._hook_proc is not None:
            self._hook_id = user32.SetWindowsHookExW(
                WH_KEYBOARD_LL, self._hook_proc, None, 0
            )

    def _set_overlay_capture_state(self, active: bool) -> None:
        new_val = bool(active)
        if new_val and not self._overlay_capture:
            self._pre_overlay_held_vks = {
                vk for vk in list(self._passed_down_vks) if _is_key_down(vk)
            }
        elif not new_val:
            self._pre_overlay_held_vks.clear()
        self._overlay_capture = new_val

    def set_overlay_capture(self, active: bool) -> None:
        """Enable/disable zero-focus-steal keyboard interception while the overlay is open."""
        self._set_overlay_capture_state(active)

    def set_overlay_hotkey(self, vk: int, mods: str = "") -> None:
        """Configure the global main overlay hotkey (Win32 VK + optional Ctrl/Alt/Shift)."""
        try:
            vk_int = int(vk)
        except Exception:
            vk_int = VK_OEM_3
        if not (1 <= vk_int <= 0xFE):
            vk_int = VK_OEM_3
            norm = ""
        else:
            norm = normalize_hotkey_mods(mods)
        parts = set(norm.split("+")) if norm else set()
        self._overlay_vk = vk_int
        self._overlay_mods = norm
        self._overlay_req_ctrl = "Ctrl" in parts
        self._overlay_req_alt = "Alt" in parts
        self._overlay_req_shift = "Shift" in parts
        self._request_hotkey_sync()

    def start_key_capture(self, on_captured: Callable[[int, str], None]) -> None:
        """Arm one-shot global key recording for rebinding the main overlay hotkey."""
        self._set_overlay_capture_state(False)
        self._key_capture_cb = on_captured
        self._request_hotkey_sync()

    def cancel_key_capture(self) -> None:
        """Cancel active one-shot key recording if any."""
        self._key_capture_cb = None
        self._request_hotkey_sync()

    def set_stop_hotkey(self, mod_key: str, digit: str) -> None:
        """Configure global stop-all-mic-audio combo: mod_key in {'','Alt','Ctrl','Shift','`','A'..'Z'} + digit '0'..'9'."""
        mod = (mod_key or "").strip()
        dig = (digit or "").strip()
        if not mod or len(dig) != 1 or dig not in "0123456789":
            self._stop_mod_key = ""
            self._stop_digit_vk = 0
            self._stop_numpad_vk = 0
            return
        d_int = int(dig)
        self._stop_mod_key = mod
        self._stop_digit_vk = 0x30 + d_int
        self._stop_numpad_vk = 0x60 + d_int

    def _is_stop_mod_held(self, ctrl: bool, shift: bool, alt: bool) -> bool:
        mod = self._stop_mod_key
        if not mod:
            return False
        if mod == "Alt":
            return alt
        if mod == "Ctrl":
            return ctrl
        if mod == "Shift":
            return shift
        if mod == "`":
            return _is_key_down(VK_OEM_3)
        if len(mod) == 1 and "A" <= mod.upper() <= "Z":
            return _is_key_down(ord(mod.upper()))
        return False

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._ready_ev = threading.Event()
        self._proc_cache: tuple[int, int, str] = (0, 0, "")
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()
        self._ready_ev.wait(timeout=1.0)

    def stop(self) -> None:
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        if self._thread:
            self._thread.join(timeout=1.5)
        self._thread = None
        self._thread_id = None

    def clear_buffer(self) -> None:
        self._buffer = ""
        self._select_all = False
        if self._on_buffer_changed:
            self._on_buffer_changed("", "")

    def _run_loop(self) -> None:
        self._thread_id = kernel32.GetCurrentThreadId()
        # Shield the global keyboard hook thread from SmartCpuScheduler throttling & elevate it
        # so Windows's 300ms LowLevelHooksTimeout never silently kills WH_KEYBOARD_LL under game load.
        try:
            from app.cpu_scheduler import get_cpu_scheduler

            get_cpu_scheduler().register_protected_current_thread()
        except Exception:
            pass
        try:
            kernel32.SetThreadPriority(kernel32.GetCurrentThread(), THREAD_PRIORITY_HIGHEST)
        except Exception:
            pass

        self._hook_proc = HOOKPROC(self._low_level_handler)
        self._hook_id = user32.SetWindowsHookExW(
            WH_KEYBOARD_LL, self._hook_proc, None, 0
        )
        msg = wt.MSG()
        # Ensure thread message queue exists before signaling ready so PostThreadMessageW never races
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        self._sync_kernel_hotkey()
        if hasattr(self, "_ready_ev"):
            self._ready_ev.set()
        if not self._hook_id:
            err = ctypes.get_last_error()
            print(f"[SteamWatcher] Failed to install keyboard hook (err={err})")

        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                m = int(msg.message)
                if m == WM_APP_SYNC_HOTKEY:
                    self._sync_kernel_hotkey()
                elif m == WM_HOTKEY and int(msg.wParam) == HOTKEY_ID_MAIN:
                    if self._key_capture_cb is not None or not self._tilde_overlay_enabled:
                        continue
                    now = time.monotonic()
                    if now - self._last_ll_event_ts > 0.25:
                        self._reinstall_hook()
                    if now - self._last_hotkey_ts > 0.20:
                        self._last_hotkey_ts = now
                        if self._overlay_capture:
                            self._set_overlay_capture_state(False)
                            self._emit_overlay_key("dismiss", "")
                        else:
                            hwnd = int(user32.GetForegroundWindow() or 0)
                            fg_pid = 0
                            if hwnd:
                                pid_buf = wt.DWORD(0)
                                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_buf))
                                fg_pid = int(pid_buf.value)
                            if fg_pid == self._own_pid and not is_safe_inside_own_app(
                                self._overlay_vk, self._overlay_mods
                            ):
                                continue
                            self._set_overlay_capture_state(True)
                            if self._on_quick_hotkey:
                                self._on_quick_hotkey(hwnd)
        finally:
            if self._registered_hotkey:
                try:
                    user32.UnregisterHotKey(None, HOTKEY_ID_MAIN)
                except Exception:
                    pass
                self._registered_hotkey = False
            if self._hook_id:
                user32.UnhookWindowsHookEx(self._hook_id)
                self._hook_id = None

    def _low_level_handler(self, n_code: int, w_param: int, l_param: int) -> int:
        if n_code >= 0:
            self._last_ll_event_ts = time.monotonic()
            try:
                kbd = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                vk = int(kbd.vkCode)
                flags = int(kbd.flags)
                if w_param in (WM_KEYUP, WM_SYSKEYUP):
                    if not (flags & 0x10):
                        self._passed_down_vks.discard(vk)
                        self._pre_overlay_held_vks.discard(vk)
                        # Eat key-up ONLY for keys whose key-down we suppressed (prevents stuck game movement keys!)
                        if vk in self._suppressed_vks:
                            self._suppressed_vks.discard(vk)
                            return 1
                elif w_param in (WM_KEYDOWN, WM_SYSKEYDOWN):
                    if (
                        not (flags & 0x10)
                        and self._overlay_capture
                        and vk in self._pre_overlay_held_vks
                        and vk != self._overlay_vk
                        and vk != VK_ESCAPE
                        and vk not in MODIFIER_VKS
                    ):
                        # Swallow auto-repeat of keys held before overlay opened without adding to _suppressed_vks,
                        # so KEYUP still reaches the game (no stuck W/A/S/D) and no repeat chars leak into input.
                        return 1
                    suppress = self._handle_keydown(vk, int(kbd.scanCode), flags)
                    if suppress:
                        self._suppressed_vks.add(vk)
                        return 1
                    elif not (flags & 0x10) and vk not in MODIFIER_VKS:
                        self._suppressed_vks.discard(vk)
                        self._passed_down_vks.add(vk)
            except Exception as exc:
                print(f"[SteamWatcher] Hook handler error: {exc}")
        return user32.CallNextHookEx(self._hook_id, n_code, w_param, l_param)

    def _emit_overlay_key(self, action: str, payload: str = "") -> None:
        cb = self._on_overlay_key
        if cb is not None:
            cb(action, payload)

    def _handle_overlay_keydown(
        self, vk: int, scan: int, tid: int, ctrl: bool, shift: bool, alt: bool, win: bool
    ) -> bool:
        # Handle the bound overlay hotkey BEFORE MODIFIER_VKS so CapsLock / ScrollLock toggle cleanly!
        if self._overlay_vk and vk == self._overlay_vk and not win:
            if (
                ctrl == self._overlay_req_ctrl
                and alt == self._overlay_req_alt
                and shift == self._overlay_req_shift
            ):
                now = time.monotonic()
                if now - self._last_hotkey_ts <= 0.20:
                    return True
                self._last_hotkey_ts = now
                if (
                    not self._overlay_req_ctrl
                    and not self._overlay_req_alt
                    and is_printable_overlay_vk(vk)
                ):
                    ch = _vk_to_unicode(vk, scan, tid)
                    self._emit_overlay_key("tilde", ch)
                else:
                    self._set_overlay_capture_state(False)
                    self._emit_overlay_key("dismiss", "")
                return True
            if (
                not self._overlay_req_ctrl
                and not self._overlay_req_alt
                and not self._overlay_req_shift
                and not ctrl
                and not alt
                and shift
                and is_printable_overlay_vk(vk)
            ):
                ch = _vk_to_unicode(vk, scan, tid)
                if ch:
                    self._emit_overlay_key("char", ch)
                return True

        # Secondary overlay hotkey (Ctrl + Shift + Space) toggles overlay off symmetrically
        if vk == VK_SPACE and ctrl and shift and not alt and not win:
            now = time.monotonic()
            if now - self._last_hotkey_ts > 0.20:
                self._last_hotkey_ts = now
                self._set_overlay_capture_state(False)
                self._emit_overlay_key("dismiss", "")
            return True

        # Never swallow modifier keys themselves so layout switching (Alt+Shift, Ctrl+Shift) & Shift/Caps work
        if vk in MODIFIER_VKS:
            return False
        # Allow system media keys and PrintScreen
        if (0xAD <= vk <= 0xB3) or vk == VK_SNAPSHOT:
            return False
        # Allow Win+Space (Windows language switch)
        if win and vk == VK_SPACE:
            return False
        # Allow Alt+Tab and cleanly dismiss overlay if user switches apps
        if alt and vk == VK_TAB:
            self._set_overlay_capture_state(False)
            self._emit_overlay_key("dismiss", "")
            return False

        # Escape closes overlay immediately and NEVER reaches the game (no Minecraft pause menu!)
        if vk == VK_ESCAPE:
            self._set_overlay_capture_state(False)
            self._emit_overlay_key("dismiss", "")
            return True

        # Enter submits typed TTS text
        if vk == VK_RETURN:
            self._emit_overlay_key("submit", "")
            return True

        # Top-row 0-9 and Numpad 0-9 (no modifiers):
        # Soundboard hotkeys (1-9 play, 0 stop) when input is empty, or normal digits when typing!
        if not ctrl and not alt and not shift and not win:
            if 0x30 <= vk <= 0x39:
                self._emit_overlay_key("digit", str(vk - 0x30))
                return True
            if 0x60 <= vk <= 0x69:
                self._emit_overlay_key("numpad_digit", str(vk - 0x60))
                return True

        # Ctrl editing shortcuts inside overlay
        if ctrl and not alt:
            if vk == VK_A:
                self._emit_overlay_key("select_all", "")
            elif vk == VK_V:
                self._emit_overlay_key("paste", "")
            elif vk == VK_X:
                self._emit_overlay_key("cut", "")
            elif vk == VK_C:
                self._emit_overlay_key("copy", "")
            elif vk == VK_BACK:
                self._emit_overlay_key("ctrl_backspace", "")
            return True

        if vk == VK_BACK:
            self._emit_overlay_key("backspace", "")
            return True
        if vk == VK_DELETE:
            self._emit_overlay_key("delete", "")
            return True
        if vk == VK_LEFT:
            self._emit_overlay_key("left", "shift" if shift else "")
            return True
        if vk == VK_RIGHT:
            self._emit_overlay_key("right", "shift" if shift else "")
            return True
        if vk == VK_HOME:
            self._emit_overlay_key("home", "shift" if shift else "")
            return True
        if vk == VK_END:
            self._emit_overlay_key("end", "shift" if shift else "")
            return True

        if (not ctrl and not alt) or (ctrl and alt):
            ch = _vk_to_unicode(vk, scan, tid)
            if ch and ch.isprintable():
                self._emit_overlay_key("char", ch)

        # Swallow all other non-system keys while overlay is open so nothing leaks into the game
        return True

    def _handle_keydown(self, vk: int, scan: int, flags: int) -> bool:
        global _HOOK_MOD_HINT
        # Ignore injected synthetic keystrokes
        if flags & 0x10:
            return False

        # Ultra-fast path: when overlay is closed, not recording, and Steam watcher is off,
        # avoid 11 Win32 GetAsyncKeyState calls on every regular keystroke PC-wide!
        if (
            self._key_capture_cb is None
            and not self._overlay_capture
            and not self.enabled
            and vk != self._overlay_vk
            and vk != VK_SPACE
            and vk != self._stop_digit_vk
            and vk != self._stop_numpad_vk
        ):
            return False

        ctrl = _is_key_down(VK_CONTROL) or _is_key_down(VK_LCONTROL) or _is_key_down(VK_RCONTROL)
        shift = _is_key_down(VK_SHIFT) or _is_key_down(VK_LSHIFT) or _is_key_down(VK_RSHIFT)
        alt = _is_key_down(VK_MENU) or _is_key_down(VK_LMENU) or _is_key_down(VK_RMENU)
        win = _is_key_down(VK_LWIN) or _is_key_down(VK_RWIN)

        _HOOK_MOD_HINT = (ctrl, shift, alt)
        try:
            # One-shot interactive hotkey binder recording mode
            if self._key_capture_cb is not None:
                if vk in PURE_MODIFIER_VKS:
                    return False
                if vk == VK_ESCAPE and not ctrl and not alt and not shift:
                    cb = self._key_capture_cb
                    self._key_capture_cb = None
                    self._request_hotkey_sync()
                    cb(0, "")
                    return True
                if win or (alt and vk in (VK_TAB, VK_F4)):
                    return False
                if vk in (VK_RETURN, VK_BACK, VK_SPACE) and not ctrl and not alt:
                    return True
                mods = normalize_hotkey_mods(
                    "+".join(m for m, on in (("Ctrl", ctrl), ("Alt", alt), ("Shift", shift)) if on)
                )
                cb = self._key_capture_cb
                self._key_capture_cb = None
                cb(vk, mods)
                return True

            hwnd = 0
            tid = 0
            fg_pid = -1

            def _ensure_fg() -> tuple[int, int, int]:
                nonlocal hwnd, tid, fg_pid
                if fg_pid < 0:
                    hwnd = user32.GetForegroundWindow()
                    pid = wt.DWORD(0)
                    tid = user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)) if hwnd else 0
                    fg_pid = int(pid.value)
                return hwnd, tid, fg_pid

            # Global Stop-All-Mic-Audio Hotkey ([Alt/Ctrl/Letter/`] + [0..9]) — works anywhere without breaking typing!
            if (
                self._stop_digit_vk
                and vk in (self._stop_digit_vk, self._stop_numpad_vk)
                and self._is_stop_mod_held(ctrl, shift, alt)
            ):
                is_letter_mod = len(self._stop_mod_key) == 1 and "A" <= self._stop_mod_key.upper() <= "Z"
                blocked_in_own = False
                if is_letter_mod and not self._overlay_capture:
                    _, _, fg_check = _ensure_fg()
                    blocked_in_own = fg_check == self._own_pid
                if not blocked_in_own:
                    now = time.monotonic()
                    if now - self._last_stop_ts > 0.15:
                        self._last_stop_ts = now
                        if self._overlay_capture:
                            self._set_overlay_capture_state(False)
                            self._emit_overlay_key("dismiss", "")
                        if self._on_stop_all_hotkey:
                            self._on_stop_all_hotkey()
                    return True

            # Active non-focus-stealing overlay capture: route keys to overlay & block them from game
            if self._overlay_capture:
                _, tid_ov, _ = _ensure_fg()
                return self._handle_overlay_keydown(vk, scan, tid_ov, ctrl, shift, alt, win)

            # Global Overlay Hotkey #1: customizable main overlay hotkey (default ` / ё)
            if (
                self.tilde_overlay_enabled
                and self._overlay_vk
                and vk == self._overlay_vk
                and ctrl == self._overlay_req_ctrl
                and alt == self._overlay_req_alt
                and shift == self._overlay_req_shift
                and not win
            ):
                hwnd_hk, _, fg_hk = _ensure_fg()
                if fg_hk != self._own_pid or is_safe_inside_own_app(self._overlay_vk, self._overlay_mods):
                    now = time.monotonic()
                    if now - self._last_hotkey_ts > 0.20:
                        self._last_hotkey_ts = now
                        self._set_overlay_capture_state(True)
                        if self._on_quick_hotkey:
                            self._on_quick_hotkey(int(hwnd_hk or 0))
                    return True  # Suppress bound hotkey in underlying window

            # Global Overlay Hotkey #2: Ctrl + Shift + Space
            if vk == VK_SPACE and ctrl and shift and not alt and not win:
                hwnd_sp, _, _ = _ensure_fg()
                now = time.monotonic()
                if now - self._last_hotkey_ts > 0.30:
                    self._last_hotkey_ts = now
                    self._set_overlay_capture_state(True)
                    if self._on_quick_hotkey:
                        self._on_quick_hotkey(int(hwnd_sp or 0))
                return True

            if not self.enabled:
                return False
            hwnd, tid, fg_pid = _ensure_fg()
            if not hwnd:
                return False

            # Cache (hwnd, fg_pid) -> proc_name so OpenProcess only runs on window switch, not every keystroke
            c_hwnd, c_pid, c_proc = getattr(self, "_proc_cache", (0, 0, ""))
            if hwnd == c_hwnd and fg_pid == c_pid:
                proc_name = c_proc
            else:
                proc_name = _get_process_name(fg_pid)
                self._proc_cache = (hwnd, fg_pid, proc_name)

            if proc_name not in STEAM_PROCESSES:
                if self._buffer:
                    self.clear_buffer()
                self._last_hwnd = hwnd
                return False

            title = _get_window_title(hwnd)
            if title.strip().lower() == "steam":
                if self._buffer:
                    self.clear_buffer()
                self._last_hwnd = hwnd
                return

            if hwnd != self._last_hwnd:
                self._buffer = ""
                self._select_all = False
                self._last_hwnd = hwnd

            if ctrl and not alt:
                if vk == VK_A:
                    self._select_all = True
                    return
                if vk == VK_X:
                    if self._select_all:
                        self._buffer = ""
                        self._select_all = False
                        self._notify_buf(title)
                    return
                if vk == VK_V:
                    pasted = _read_clipboard_text().replace("\r\n", " ").replace("\n", " ")
                    if pasted:
                        if self._select_all:
                            self._buffer = pasted
                            self._select_all = False
                        else:
                            self._buffer += pasted
                        self._notify_buf(title)
                    return
                if vk == VK_BACK:
                    if self._select_all:
                        self._buffer = ""
                        self._select_all = False
                    else:
                        self._buffer = self._buffer.rstrip()
                        idx = self._buffer.rfind(" ")
                        self._buffer = self._buffer[: idx + 1] if idx >= 0 else ""
                    self._notify_buf(title)
                    return
                return

            if alt and not ctrl:
                return

            if vk == VK_ESCAPE:
                self.clear_buffer()
                return

            if vk == VK_BACK:
                if self._select_all:
                    self._buffer = ""
                    self._select_all = False
                elif self._buffer:
                    self._buffer = self._buffer[:-1]
                self._notify_buf(title)
                return

            if vk == VK_RETURN:
                if shift:
                    self._buffer += " "
                    self._select_all = False
                    self._notify_buf(title)
                    return
                msg = self._buffer.strip()
                self._buffer = ""
                self._select_all = False
                self._notify_buf(title)
                if msg:
                    if self.ignore_slash_commands and msg.startswith("/"):
                        return
                    if self._on_message:
                        self._on_message(msg, title)
                return

            if vk in (VK_TAB, VK_LEFT, VK_RIGHT, VK_UP, VK_DOWN):
                self._select_all = False
                return

            ch = _vk_to_unicode(vk, scan, tid)
            if ch and ch.isprintable():
                if self._select_all:
                    self._buffer = ch
                    self._select_all = False
                else:
                    self._buffer += ch
                if len(self._buffer) > 1000:
                    self._buffer = self._buffer[-1000:]
                self._notify_buf(title)
        finally:
            _HOOK_MOD_HINT = None

    def _notify_buf(self, title: str) -> None:
        if self._on_buffer_changed:
            self._on_buffer_changed(self._buffer, title)
