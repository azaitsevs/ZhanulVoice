"""Native Windows 10/11 per-application WASAPI Process Loopback capture.

Uses mmdevapi.ActivateAudioInterfaceAsync with VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK
(INCLUDE_TARGET_PROCESS_TREE) so ONLY the chosen window/app audio is captured —
zero echo, zero Discord voices, zero admin privileges, zero extra drivers.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Set

import comtypes
from comtypes import COMMETHOD, GUID, HRESULT, IUnknown
import numpy as np
import psutil

MIXER_SR = 48000

VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK = "VAD\\Process_Loopback"
AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK = 1
PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE = 0

AUDCLNT_SHAREMODE_SHARED = 0
AUDCLNT_STREAMFLAGS_LOOPBACK = 0x00020000
AUDCLNT_STREAMFLAGS_EVENTCALLBACK = 0x00040000
AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM = 0x80000000
AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY = 0x08000000
AUDCLNT_BUFFERFLAGS_SILENT = 0x2
_WAIT_OBJECT_0 = 0
_WAIT_OBJECT_1 = 1

WAVE_FORMAT_IEEE_FLOAT = 3
VT_BLOB = 65

IID_IAudioClient = GUID("{1CB9AD4C-DBFA-4C32-B178-C2F568A703B2}")
IID_IAudioCaptureClient = GUID("{C8ADBD64-E71E-48A0-A4DE-185C395CD317}")
IID_IActivateAudioInterfaceCompletionHandler = GUID(
    "{41D949AB-9862-444A-80F6-C261334DA5EB}"
)
IID_IActivateAudioInterfaceAsyncOperation = GUID(
    "{72A22D78-CDE4-431D-B8CC-843A71199B6D}"
)
IID_IAgileObject = GUID("{94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90}")


class WAVEFORMATEX(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("wFormatTag", wt.WORD),
        ("nChannels", wt.WORD),
        ("nSamplesPerSec", wt.DWORD),
        ("nAvgBytesPerSec", wt.DWORD),
        ("nBlockAlign", wt.WORD),
        ("wBitsPerSample", wt.WORD),
        ("cbSize", wt.WORD),
    ]


class AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS(ctypes.Structure):
    _fields_ = [
        ("TargetProcessId", wt.DWORD),
        ("ProcessLoopbackMode", wt.DWORD),
    ]


class AUDIOCLIENT_ACTIVATION_PARAMS(ctypes.Structure):
    _fields_ = [
        ("ActivationType", wt.DWORD),
        ("ProcessLoopbackParams", AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS),
    ]


class BLOB(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.ULONG),
        ("pBlobData", ctypes.c_void_p),
    ]


class PROPVARIANT_BLOB(ctypes.Structure):
    _fields_ = [
        ("vt", wt.WORD),
        ("wReserved1", wt.WORD),
        ("wReserved2", wt.WORD),
        ("wReserved3", wt.WORD),
        ("blob", BLOB),
    ]


class IAgileObject(IUnknown):
    _iid_ = IID_IAgileObject
    _methods_ = []


class IActivateAudioInterfaceAsyncOperation(IUnknown):
    _iid_ = IID_IActivateAudioInterfaceAsyncOperation
    _methods_ = [
        COMMETHOD(
            [],
            HRESULT,
            "GetActivateResult",
            (["out"], ctypes.POINTER(HRESULT), "activateResult"),
            (["out"], ctypes.POINTER(ctypes.POINTER(IUnknown)), "activatedInterface"),
        ),
    ]


class IActivateAudioInterfaceCompletionHandler(IUnknown):
    _iid_ = IID_IActivateAudioInterfaceCompletionHandler
    _methods_ = [
        COMMETHOD(
            [],
            HRESULT,
            "ActivateCompleted",
            (
                ["in"],
                ctypes.POINTER(IActivateAudioInterfaceAsyncOperation),
                "activateOperation",
            ),
        ),
    ]


class IAudioClient(IUnknown):
    _iid_ = IID_IAudioClient
    _methods_ = [
        COMMETHOD(
            [],
            HRESULT,
            "Initialize",
            (["in"], wt.DWORD, "ShareMode"),
            (["in"], wt.DWORD, "StreamFlags"),
            (["in"], ctypes.c_longlong, "hnsBufferDuration"),
            (["in"], ctypes.c_longlong, "hnsPeriodicity"),
            (["in"], ctypes.POINTER(WAVEFORMATEX), "pFormat"),
            (["in"], ctypes.c_void_p, "AudioSessionGuid"),
        ),
        COMMETHOD(
            [],
            HRESULT,
            "GetBufferSize",
            (["out"], ctypes.POINTER(wt.UINT), "pNumBufferFrames"),
        ),
        COMMETHOD(
            [],
            HRESULT,
            "GetStreamLatency",
            (["out"], ctypes.POINTER(ctypes.c_longlong), "phnsLatency"),
        ),
        COMMETHOD(
            [],
            HRESULT,
            "GetCurrentPadding",
            (["out"], ctypes.POINTER(wt.UINT), "pNumPaddingFrames"),
        ),
        COMMETHOD(
            [],
            HRESULT,
            "IsFormatSupported",
            (["in"], wt.DWORD, "ShareMode"),
            (["in"], ctypes.POINTER(WAVEFORMATEX), "pFormat"),
            (["out"], ctypes.POINTER(ctypes.POINTER(WAVEFORMATEX)), "ppClosestMatch"),
        ),
        COMMETHOD(
            [],
            HRESULT,
            "GetMixFormat",
            (["out"], ctypes.POINTER(ctypes.POINTER(WAVEFORMATEX)), "ppDeviceFormat"),
        ),
        COMMETHOD(
            [],
            HRESULT,
            "GetDevicePeriod",
            (["out"], ctypes.POINTER(ctypes.c_longlong), "phnsDefaultDevicePeriod"),
            (["out"], ctypes.POINTER(ctypes.c_longlong), "phnsMinimumDevicePeriod"),
        ),
        COMMETHOD([], HRESULT, "Start"),
        COMMETHOD([], HRESULT, "Stop"),
        COMMETHOD([], HRESULT, "Reset"),
        COMMETHOD(
            [],
            HRESULT,
            "SetEventHandle",
            (["in"], wt.HANDLE, "eventHandle"),
        ),
        COMMETHOD(
            [],
            HRESULT,
            "GetService",
            (["in"], ctypes.POINTER(GUID), "riid"),
            (["out"], ctypes.POINTER(ctypes.c_void_p), "ppv"),
        ),
    ]


class IAudioCaptureClient(IUnknown):
    _iid_ = IID_IAudioCaptureClient
    _methods_ = [
        COMMETHOD(
            [],
            HRESULT,
            "GetBuffer",
            (["out"], ctypes.POINTER(ctypes.POINTER(ctypes.c_ubyte)), "ppData"),
            (["out"], ctypes.POINTER(wt.UINT), "pNumFramesToRead"),
            (["out"], ctypes.POINTER(wt.DWORD), "pdwFlags"),
            (["out"], ctypes.POINTER(ctypes.c_ulonglong), "pu64DevicePosition"),
            (["out"], ctypes.POINTER(ctypes.c_ulonglong), "pu64QPCPosition"),
        ),
        COMMETHOD(
            [],
            HRESULT,
            "ReleaseBuffer",
            (["in"], wt.UINT, "NumFramesRead"),
        ),
        COMMETHOD(
            [],
            HRESULT,
            "GetNextPacketSize",
            (["out"], ctypes.POINTER(wt.UINT), "pNumFramesInNextPacket"),
        ),
    ]


class _CompletionHandler(comtypes.COMObject):
    _com_interfaces_ = [IActivateAudioInterfaceCompletionHandler, IAgileObject]

    def __init__(self) -> None:
        super().__init__()
        self.event = threading.Event()
        self.hr: int = -1
        self.audio_client: Optional[ctypes.POINTER(IAudioClient)] = None

    def ActivateCompleted(self, this, activateOperation):  # noqa: N802
        try:
            hr_res, unk = activateOperation.GetActivateResult()
            self.hr = int(hr_res)
            if self.hr == 0 and unk:
                self.audio_client = unk.QueryInterface(IAudioClient)
        except Exception as exc:
            self.hr = -1
            print(f"[AppLoopback] ActivateCompleted error: {exc}")
        finally:
            self.event.set()
        return 0


_mmdevapi = ctypes.WinDLL("mmdevapi", use_last_error=True)
_mmdevapi.ActivateAudioInterfaceAsync.argtypes = [
    wt.LPCWSTR,
    ctypes.POINTER(GUID),
    ctypes.POINTER(PROPVARIANT_BLOB),
    ctypes.POINTER(IActivateAudioInterfaceCompletionHandler),
    ctypes.POINTER(ctypes.POINTER(IActivateAudioInterfaceAsyncOperation)),
]
_mmdevapi.ActivateAudioInterfaceAsync.restype = HRESULT

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
_user32.EnumWindows.argtypes = [_WNDENUMPROC, wt.LPARAM]
_user32.EnumWindows.restype = wt.BOOL
_user32.IsWindowVisible.argtypes = [wt.HWND]
_user32.IsWindowVisible.restype = wt.BOOL
_user32.GetWindowTextLengthW.argtypes = [wt.HWND]
_user32.GetWindowTextLengthW.restype = ctypes.c_int
_user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
_user32.GetWindowTextW.restype = ctypes.c_int
_user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
_user32.GetWindowThreadProcessId.restype = wt.DWORD
_user32.GetShellWindow.argtypes = []
_user32.GetShellWindow.restype = wt.HWND

_THREAD_PRIORITY_ABOVE_NORMAL = 1
_kernel32_prio = None
if os.name == "nt":
    try:
        _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        _k32.GetCurrentThread.argtypes = []
        _k32.GetCurrentThread.restype = wt.HANDLE
        _k32.SetThreadPriority.argtypes = [wt.HANDLE, ctypes.c_int]
        _k32.SetThreadPriority.restype = wt.BOOL
        _k32.CreateEventW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.BOOL, wt.LPCWSTR]
        _k32.CreateEventW.restype = wt.HANDLE
        _k32.SetEvent.argtypes = [wt.HANDLE]
        _k32.SetEvent.restype = wt.BOOL
        _k32.CloseHandle.argtypes = [wt.HANDLE]
        _k32.CloseHandle.restype = wt.BOOL
        _k32.WaitForMultipleObjects.argtypes = [wt.DWORD, ctypes.POINTER(wt.HANDLE), wt.BOOL, wt.DWORD]
        _k32.WaitForMultipleObjects.restype = wt.DWORD
        _kernel32_prio = _k32
    except Exception:
        _kernel32_prio = None

_SKIP_TITLES = {
    "program manager",
    "windows input experience",
    "microsoft text input application",
    "settings",
}
_SKIP_PROCS = {
    "explorer.exe",
    "applicationframehost.exe",
    "textinputhost.exe",
    "shellexperiencehost.exe",
    "searchhost.exe",
    "startmenuexperiencehost.exe",
    "lockapp.exe",
}


@dataclass(frozen=True)
class CapturableWindow:
    hwnd: int
    pid: int
    root_pid: int
    process_name: str
    title: str
    has_audio_session: bool

    @property
    def label(self) -> str:
        prefix = "● " if self.has_audio_session else ""
        t = self.title if len(self.title) <= 52 else self.title[:51] + "…"
        if t.lower() == self.process_name.lower():
            return f"{prefix}{self.process_name} (PID {self.root_pid})"
        return f"{prefix}{t} — {self.process_name}"


def _find_root_same_exe_pid(
    pid: int, cache: Optional[dict[int, tuple[int, str]]] = None
) -> tuple[int, str]:
    """Walk up parent processes with the same executable name so multi-process apps
    like Chrome/Edge/Telegram capture their audio utility child processes too."""
    if cache is not None and pid in cache:
        return cache[pid]
    try:
        proc = psutil.Process(pid)
        exe_name = proc.name()
        low_exe = exe_name.lower()
        cur = proc
        visited: list[int] = [int(pid)]
        while True:
            parent = cur.parent()
            if parent is None or parent.pid == cur.pid:
                break
            try:
                if parent.name().lower() == low_exe:
                    cur = parent
                    visited.append(int(cur.pid))
                    continue
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                break
            break
        res = (int(cur.pid), exe_name)
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        res = (int(pid), "")
        visited = [int(pid)]
    if cache is not None:
        for vp in visited:
            cache[vp] = res
    return res


def _get_active_audio_root_pids(
    pid_cache: Optional[dict[int, tuple[int, str]]] = None,
) -> dict[int, str]:
    """Return {root_pid: exe_name} for processes that currently own a Windows audio session."""
    own_pid = os.getpid()
    raw_pids: Set[int] = set()
    from app.audio_router import COM_PYCAW_LOCK

    with COM_PYCAW_LOCK:
        try:
            from pycaw.pycaw import AudioUtilities

            comtypes.CoInitialize()
            sessions = ses = None
            try:
                sessions = AudioUtilities.GetAllSessions()
                for ses in sessions:
                    pid = int(ses.ProcessId or 0)
                    if pid > 0 and pid != own_pid:
                        raw_pids.add(pid)
            finally:
                ses = sessions = None
                comtypes.CoUninitialize()
        except Exception:
            pass

    active: dict[int, str] = {}
    for pid in raw_pids:
        rpid, name = _find_root_same_exe_pid(pid, cache=pid_cache)
        if rpid and name:
            active[rpid] = name
    return active


def get_root_pid_for_hwnd(hwnd: int) -> int:
    """Resolve the root process PID (same executable) owning a given Win32 window handle."""
    if not hwnd:
        return 0
    try:
        pid_val = wt.DWORD(0)
        _user32.GetWindowThreadProcessId(wt.HWND(hwnd), ctypes.byref(pid_val))
        pid = int(pid_val.value)
        if pid <= 0:
            return 0
        root_pid, _ = _find_root_same_exe_pid(pid)
        return root_pid
    except Exception:
        return 0


def list_capturable_windows() -> List[CapturableWindow]:
    """List visible user windows + background audio apps, sorted with active-audio apps first."""
    pid_cache: dict[int, tuple[int, str]] = {}
    own_pid = os.getpid()
    own_root, _ = _find_root_same_exe_pid(own_pid, cache=pid_cache)
    shell_hwnd = _user32.GetShellWindow()
    audio_roots = _get_active_audio_root_pids(pid_cache=pid_cache)

    found: List[CapturableWindow] = []
    seen_roots: Set[int] = set()

    def _cb(hwnd: int, _lparam: int) -> bool:
        if hwnd == shell_hwnd or not _user32.IsWindowVisible(hwnd):
            return True
        length = _user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        _user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if not title or title.lower() in _SKIP_TITLES:
            return True
        pid_val = wt.DWORD(0)
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_val))
        pid = int(pid_val.value)
        if pid <= 0 or pid == own_pid:
            return True
        root_pid, proc_name = _find_root_same_exe_pid(pid, cache=pid_cache)
        if not proc_name or root_pid == own_root or proc_name.lower() in _SKIP_PROCS:
            return True
        if root_pid in seen_roots:
            return True
        seen_roots.add(root_pid)
        found.append(
            CapturableWindow(
                hwnd=int(hwnd),
                pid=pid,
                root_pid=root_pid,
                process_name=proc_name,
                title=title,
                has_audio_session=(root_pid in audio_roots),
            )
        )
        return True

    cb_ref = _WNDENUMPROC(_cb)
    _user32.EnumWindows(cb_ref, 0)

    # Also include audio-producing apps currently minimized to tray (no visible window)
    for rpid, pname in audio_roots.items():
        if rpid in seen_roots or rpid == own_root or pname.lower() in _SKIP_PROCS:
            continue
        seen_roots.add(rpid)
        found.append(
            CapturableWindow(
                hwnd=0,
                pid=rpid,
                root_pid=rpid,
                process_name=pname,
                title=Path(pname).stem,
                has_audio_session=True,
            )
        )

    found.sort(key=lambda w: (not w.has_audio_session, w.title.lower()))
    return found


class ProcessLoopbackCapturer:
    """Streams 48 kHz mono float32 audio from a single Windows process tree via WASAPI Process Loopback."""

    def __init__(
        self,
        on_audio: Callable[[np.ndarray], None],
        on_error: Optional[Callable[[str], None]] = None,
    ):
        self._on_audio = on_audio
        self._on_error = on_error
        self._stop_event = threading.Event()
        self._h_stop_evt = None
        self._thread: Optional[threading.Thread] = None
        self._target_pid: int = 0
        self._target_label: str = ""
        self._lock = threading.Lock()
        self._running: bool = False

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._running

    @property
    def target_pid(self) -> int:
        with self._lock:
            return self._target_pid

    @property
    def target_label(self) -> str:
        with self._lock:
            return self._target_label

    def start(self, target_pid: int, label: str = "") -> None:
        self.stop()
        if target_pid <= 0:
            raise ValueError("Некорректный PID окна для захвата.")
        if not psutil.pid_exists(target_pid):
            raise RuntimeError("Выбранное окно уже закрыто. Обновите список окон.")

        ready_ev = threading.Event()
        start_err: list[str] = []

        self._stop_event.clear()
        with self._lock:
            self._target_pid = int(target_pid)
            self._target_label = label or f"PID {target_pid}"
            self._running = True

        self._thread = threading.Thread(
            target=self._capture_loop,
            args=(int(target_pid), ready_ev, start_err),
            daemon=True,
        )
        self._thread.start()
        ready = ready_ev.wait(timeout=3.0)
        if start_err:
            self.stop()
            raise RuntimeError(start_err[0])
        if not ready:
            self.stop()
            raise RuntimeError("Таймаут запуска захвата аудио окна (3 с). Попробуйте ещё раз.")

    def stop(self) -> None:
        self._stop_event.set()
        h_stop = self._h_stop_evt
        if h_stop and _kernel32_prio is not None:
            try:
                _kernel32_prio.SetEvent(h_stop)
            except Exception:
                pass
        t = self._thread
        if t is not None and t is not threading.current_thread() and t.is_alive():
            t.join(timeout=1.5)
        self._thread = None
        with self._lock:
            self._running = False
            self._target_pid = 0
            self._target_label = ""

    def _capture_loop(
        self,
        target_pid: int,
        ready_ev: threading.Event,
        start_err: list[str],
    ) -> None:
        try:
            from app.cpu_scheduler import get_cpu_scheduler
            get_cpu_scheduler().register_protected_current_thread()
        except Exception:
            pass
        if os.name == "nt" and _kernel32_prio is not None:
            try:
                _kernel32_prio.SetThreadPriority(
                    _kernel32_prio.GetCurrentThread(), _THREAD_PRIORITY_ABOVE_NORMAL
                )
            except Exception:
                pass
        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        audio_client = None
        capture_client = None
        started = False
        h_audio = None
        h_stop = None
        try:
            params = AUDIOCLIENT_ACTIVATION_PARAMS()
            params.ActivationType = AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK
            params.ProcessLoopbackParams.TargetProcessId = wt.DWORD(target_pid)
            params.ProcessLoopbackParams.ProcessLoopbackMode = (
                PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE
            )

            prop = PROPVARIANT_BLOB()
            prop.vt = VT_BLOB
            prop.blob.cbSize = ctypes.sizeof(params)
            prop.blob.pBlobData = ctypes.addressof(params)

            handler = _CompletionHandler()
            handler_ptr = handler.QueryInterface(IActivateAudioInterfaceCompletionHandler)
            op_ptr = ctypes.POINTER(IActivateAudioInterfaceAsyncOperation)()

            hr = _mmdevapi.ActivateAudioInterfaceAsync(
                VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK,
                ctypes.byref(IID_IAudioClient),
                ctypes.byref(prop),
                handler_ptr,
                ctypes.byref(op_ptr),
            )
            if hr != 0:
                raise OSError(f"ActivateAudioInterfaceAsync failed (HRESULT=0x{hr & 0xFFFFFFFF:08X})")

            if not handler.event.wait(timeout=2.5):
                raise TimeoutError("Таймаут активации WASAPI Process Loopback.")
            if handler.hr != 0 or handler.audio_client is None:
                raise OSError(
                    f"Process Loopback не активировался (HRESULT=0x{handler.hr & 0xFFFFFFFF:08X}). "
                    "Требуется Windows 10 (2004+) или Windows 11."
                )

            audio_client = handler.audio_client

            wfx = WAVEFORMATEX()
            wfx.wFormatTag = WAVE_FORMAT_IEEE_FLOAT
            wfx.nChannels = 2
            wfx.nSamplesPerSec = MIXER_SR
            wfx.wBitsPerSample = 32
            wfx.nBlockAlign = wfx.nChannels * (wfx.wBitsPerSample // 8)
            wfx.nAvgBytesPerSec = wfx.nSamplesPerSec * wfx.nBlockAlign
            wfx.cbSize = 0

            base_flags = (
                AUDCLNT_STREAMFLAGS_LOOPBACK
                | AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM
                | AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY
            )
            use_events = False
            if os.name == "nt" and _kernel32_prio is not None:
                try:
                    h_audio = _kernel32_prio.CreateEventW(None, False, False, None)
                    h_stop = _kernel32_prio.CreateEventW(None, True, False, None)
                    if h_audio and h_stop:
                        audio_client.Initialize(
                            AUDCLNT_SHAREMODE_SHARED,
                            base_flags | AUDCLNT_STREAMFLAGS_EVENTCALLBACK,
                            400_000,
                            0,
                            ctypes.byref(wfx),
                            None,
                        )
                        audio_client.SetEventHandle(h_audio)
                        self._h_stop_evt = h_stop
                        if self._stop_event.is_set():
                            _kernel32_prio.SetEvent(h_stop)
                        use_events = True
                except Exception:
                    use_events = False
                    self._h_stop_evt = None
                    if h_audio:
                        _kernel32_prio.CloseHandle(h_audio)
                        h_audio = None
                    if h_stop:
                        _kernel32_prio.CloseHandle(h_stop)
                        h_stop = None

            if not use_events:
                # Fallback: 40ms buffer duration in 100-ns units with stoppable wait
                audio_client.Initialize(
                    AUDCLNT_SHAREMODE_SHARED,
                    base_flags,
                    400_000,
                    0,
                    ctypes.byref(wfx),
                    None,
                )

            cap_void = audio_client.GetService(ctypes.byref(IID_IAudioCaptureClient))
            capture_client = ctypes.cast(cap_void, ctypes.POINTER(IAudioCaptureClient))

            audio_client.Start()
            started = True
            ready_ev.set()

            wait_handles = (wt.HANDLE * 2)(h_stop, h_audio) if use_events else None
            last_pid_check = time.monotonic()
            while not self._stop_event.is_set():
                pkt_frames = capture_client.GetNextPacketSize()
                if pkt_frames == 0:
                    now_t = time.monotonic()
                    if (now_t - last_pid_check) >= 1.5:
                        last_pid_check = now_t
                        if not psutil.pid_exists(target_pid):
                            with self._lock:
                                self._running = False
                            if self._on_error:
                                self._on_error("Выбранное окно было закрыто — трансляция остановлена.")
                            break
                    if use_events and wait_handles is not None:
                        res = _kernel32_prio.WaitForMultipleObjects(2, wait_handles, False, 500)
                        if res == _WAIT_OBJECT_0:
                            break
                    else:
                        self._stop_event.wait(0.010)
                    continue

                while pkt_frames > 0 and not self._stop_event.is_set():
                    data_ptr, num_frames, flags, _, _ = capture_client.GetBuffer()
                    mono: Optional[np.ndarray] = None
                    try:
                        if num_frames > 0 and not (flags & AUDCLNT_BUFFERFLAGS_SILENT):
                            f_ptr = ctypes.cast(data_ptr, ctypes.POINTER(ctypes.c_float))
                            stereo = np.ctypeslib.as_array(f_ptr, shape=(num_frames, 2))
                            mono = np.empty(num_frames, dtype=np.float32)
                            np.add(stereo[:, 0], stereo[:, 1], out=mono)
                            mono *= 0.5
                    finally:
                        capture_client.ReleaseBuffer(num_frames)
                    if mono is not None:
                        self._on_audio(mono)
                    pkt_frames = capture_client.GetNextPacketSize()
        except Exception as exc:
            msg = str(exc)
            if not ready_ev.is_set():
                start_err.append(msg)
                ready_ev.set()
            elif self._on_error and not self._stop_event.is_set():
                with self._lock:
                    self._running = False
                self._on_error(msg)
        finally:
            if started and audio_client is not None:
                try:
                    audio_client.Stop()
                except Exception:
                    pass
            self._h_stop_evt = None
            if _kernel32_prio is not None:
                if h_audio:
                    try:
                        _kernel32_prio.CloseHandle(h_audio)
                    except Exception:
                        pass
                if h_stop:
                    try:
                        _kernel32_prio.CloseHandle(h_stop)
                    except Exception:
                        pass
            # Release COM interfaces explicitly BEFORE CoUninitialize to prevent apartment crash on GC
            capture_client = None
            audio_client = None
            handler_ptr = None
            op_ptr = None
            handler = None
            with self._lock:
                self._running = False
            comtypes.CoUninitialize()
