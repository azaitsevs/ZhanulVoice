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
WM_QUIT = 0x0012

VK_BACK = 0x08
VK_TAB = 0x09
VK_RETURN = 0x0D
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_CAPITAL = 0x14
VK_ESCAPE = 0x1B
VK_SPACE = 0x20
VK_END = 0x23
VK_HOME = 0x24
VK_LEFT = 0x25
VK_UP = 0x26
VK_RIGHT = 0x27
VK_DOWN = 0x28
VK_SNAPSHOT = 0x2C
VK_DELETE = 0x2E
VK_A = 0x41
VK_C = 0x43
VK_V = 0x56
VK_X = 0x58
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_NUMLOCK = 0x90
VK_SCROLL = 0x91
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
VK_RMENU = 0xA5
VK_OEM_3 = 0xC0  # ` / ~ / ё key under Esc

MODIFIER_VKS: Set[int] = {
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


def _read_clipboard_text() -> str:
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
    if _is_key_down(VK_SHIFT) or _is_key_down(VK_LSHIFT) or _is_key_down(VK_RSHIFT):
        state[VK_SHIFT] = 0x80
    if _is_key_down(VK_CONTROL) or _is_key_down(VK_LCONTROL) or _is_key_down(VK_RCONTROL):
        state[VK_CONTROL] = 0x80
    if _is_key_down(VK_MENU) or _is_key_down(VK_LMENU) or _is_key_down(VK_RMENU):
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
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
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


def show_overlay_no_activate(hwnd: int) -> None:
    """Show overlay topmost WITHOUT stealing Windows focus from fullscreen/borderless games (e.g. Minecraft)."""
    if not hwnd:
        return
    try:
        target = wt.HWND(hwnd)
        ex_style = _GetWindowLongPtr(target, GWL_EXSTYLE)
        new_style = ex_style | WS_EX_NOACTIVATE | WS_EX_TOPMOST | WS_EX_TOOLWINDOW
        if new_style != ex_style:
            _SetWindowLongPtr(target, GWL_EXSTYLE, new_style)
        user32.ShowWindow(target, SW_SHOWNOACTIVATE)
        user32.SetWindowPos(
            target,
            HWND_TOPMOST,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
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


def restore_foreground_window(hwnd: int) -> None:
    """Return Windows focus to the previously active window/game."""
    if hwnd:
        force_foreground_window(hwnd, topmost=False)


class SteamChatWatcher:
    """Watches text typed into Steam Chat windows and emits complete messages on Enter.

    Also supports global quick-speak overlay hotkeys:
      - ` (ё / tilde, VK_OEM_3) when KokoroVoice is not currently focused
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
        self.tilde_overlay_enabled: bool = True
        self.ignore_slash_commands: bool = True
        self._own_pid: int = os.getpid()

        self._thread: Optional[threading.Thread] = None
        self._thread_id: Optional[int] = None
        self._hook_id: Optional[int] = None
        self._hook_proc: Optional[HOOKPROC] = None

        self._overlay_capture: bool = False
        self._suppressed_vks: Set[int] = set()

        # Configurable global "reset all mic audio" hotkey: [mod/letter/`] + [0..9]
        self._stop_mod_key: str = "Alt"
        self._stop_digit_vk: int = 0x30
        self._stop_numpad_vk: int = 0x60
        self._last_stop_ts: float = 0.0

        self._buffer: str = ""
        self._select_all: bool = False
        self._last_hwnd: int = 0
        self._last_hotkey_ts: float = 0.0

    def set_overlay_capture(self, active: bool) -> None:
        """Enable/disable zero-focus-steal keyboard interception while the overlay is open."""
        self._overlay_capture = bool(active)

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
        self._hook_proc = HOOKPROC(self._low_level_handler)
        self._hook_id = user32.SetWindowsHookExW(
            WH_KEYBOARD_LL, self._hook_proc, None, 0
        )
        msg = wt.MSG()
        # Ensure thread message queue exists before signaling ready so PostThreadMessageW never races
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        if hasattr(self, "_ready_ev"):
            self._ready_ev.set()
        if not self._hook_id:
            err = ctypes.get_last_error()
            print(f"[SteamWatcher] Failed to install keyboard hook (err={err})")
            return

        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                pass
        finally:
            if self._hook_id:
                user32.UnhookWindowsHookEx(self._hook_id)
                self._hook_id = None

    def _low_level_handler(self, n_code: int, w_param: int, l_param: int) -> int:
        if n_code >= 0:
            try:
                kbd = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                vk = int(kbd.vkCode)
                flags = int(kbd.flags)
                if w_param in (WM_KEYUP, WM_SYSKEYUP):
                    # Eat key-up ONLY for keys whose key-down we suppressed (prevents stuck game movement keys!)
                    if not (flags & 0x10) and vk in self._suppressed_vks:
                        self._suppressed_vks.discard(vk)
                        return 1
                elif w_param in (WM_KEYDOWN, WM_SYSKEYDOWN):
                    suppress = self._handle_keydown(vk, int(kbd.scanCode), flags)
                    if suppress:
                        self._suppressed_vks.add(vk)
                        return 1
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
            self._overlay_capture = False
            self._emit_overlay_key("dismiss", "")
            return False

        # Escape closes overlay immediately and NEVER reaches the game (no Minecraft pause menu!)
        if vk == VK_ESCAPE:
            self._overlay_capture = False
            self._emit_overlay_key("dismiss", "")
            return True

        # Enter submits typed TTS text
        if vk == VK_RETURN:
            self._emit_overlay_key("submit", "")
            return True

        # ` / ё key while overlay is already open:
        # If input is empty -> toggle-close; if typing -> insert ё/Ё
        if vk == VK_OEM_3 and not ctrl and not alt:
            ch = _vk_to_unicode(vk, scan, tid)
            if shift:
                if ch:
                    self._emit_overlay_key("char", ch)
            else:
                self._emit_overlay_key("tilde", ch)
            return True

        # Top-row 0-9 and Numpad 0-9 (no modifiers):
        # Soundboard hotkeys (1-9 play, 0 stop) when input is empty, or normal digits when typing!
        if not ctrl and not alt and not shift and not win:
            if 0x30 <= vk <= 0x39:
                self._emit_overlay_key("digit", str(vk - 0x30))
                return True
            if 0x60 <= vk <= 0x69:
                self._emit_overlay_key("digit", str(vk - 0x60))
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
        # Ignore injected synthetic keystrokes
        if flags & 0x10:
            return False

        ctrl = _is_key_down(VK_CONTROL) or _is_key_down(VK_LCONTROL) or _is_key_down(VK_RCONTROL)
        shift = _is_key_down(VK_SHIFT) or _is_key_down(VK_LSHIFT) or _is_key_down(VK_RSHIFT)
        alt = _is_key_down(VK_MENU) or _is_key_down(VK_LMENU) or _is_key_down(VK_RMENU)
        win = _is_key_down(VK_LWIN) or _is_key_down(VK_RWIN)

        # Global Stop-All-Mic-Audio Hotkey ([Alt/Ctrl/Letter/`] + [0..9]) — works anywhere without breaking typing!
        if (
            self._stop_digit_vk
            and vk in (self._stop_digit_vk, self._stop_numpad_vk)
            and self._is_stop_mod_held(ctrl, shift, alt)
        ):
            is_letter_mod = len(self._stop_mod_key) == 1 and "A" <= self._stop_mod_key.upper() <= "Z"
            hwnd_check = user32.GetForegroundWindow()
            pid_check = wt.DWORD(0)
            if hwnd_check:
                user32.GetWindowThreadProcessId(hwnd_check, ctypes.byref(pid_check))
            # Avoid stealing letter+digit combos while user is typing inside KokoroVoice itself
            if not (is_letter_mod and int(pid_check.value) == self._own_pid and not self._overlay_capture):
                now = time.monotonic()
                if now - self._last_stop_ts > 0.15:
                    self._last_stop_ts = now
                    if self._overlay_capture:
                        self._overlay_capture = False
                        self._emit_overlay_key("dismiss", "")
                    if self._on_stop_all_hotkey:
                        self._on_stop_all_hotkey()
                return True

        hwnd = user32.GetForegroundWindow()
        pid = wt.DWORD(0)
        tid = user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)) if hwnd else 0
        fg_pid = int(pid.value)

        # Active non-focus-stealing overlay capture: route keys to overlay & block them from game
        if self._overlay_capture:
            return self._handle_overlay_keydown(vk, scan, tid, ctrl, shift, alt, win)

        # Global Overlay Hotkey #1: ` (ё / tilde) when outside KokoroVoice itself
        if (
            self.tilde_overlay_enabled
            and vk == VK_OEM_3
            and not ctrl
            and not alt
            and not shift
            and not win
            and fg_pid != self._own_pid
        ):
            now = time.monotonic()
            if now - self._last_hotkey_ts > 0.20:
                self._last_hotkey_ts = now
                # Arm capture synchronously right now so fast combos like ` -> 1 NEVER leak into the game!
                self._overlay_capture = True
                if self._on_quick_hotkey:
                    self._on_quick_hotkey(int(hwnd or 0))
            return True  # Suppress stray ` / ё in underlying window

        # Global Overlay Hotkey #2: Ctrl + Shift + Space
        if vk == VK_SPACE and ctrl and shift and not alt and not win:
            now = time.monotonic()
            if now - self._last_hotkey_ts > 0.30:
                self._last_hotkey_ts = now
                self._overlay_capture = True
                if self._on_quick_hotkey:
                    self._on_quick_hotkey(int(hwnd or 0))
            return True

        if not self.enabled or not hwnd:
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
        # Skip the main Steam Library/Store window itself if title is exactly "Steam"
        # (Steam Friends & Chat windows have titles like "Список друзей", "Friends List",
        # friend nickname, or chat group name).
        if title.strip().lower() == "steam":
            if self._buffer:
                self.clear_buffer()
            self._last_hwnd = hwnd
            return

        if hwnd != self._last_hwnd:
            self._buffer = ""
            self._select_all = False
            self._last_hwnd = hwnd

        # Control shortcuts inside Steam Chat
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
                # Shift+Enter inserts a newline in Steam chat without sending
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
                threading.Thread(
                    target=self._on_message, args=(msg, title), daemon=True
                ).start()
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
            # Cap runaway buffer
            if len(self._buffer) > 1000:
                self._buffer = self._buffer[-1000:]
            self._notify_buf(title)

    def _notify_buf(self, title: str) -> None:
        if self._on_buffer_changed:
            self._on_buffer_changed(self._buffer, title)
