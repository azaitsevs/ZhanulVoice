"""Smart Game-Aware CPU Scheduler for ZhanulVoice (Windows).

When TTS runs on CPU, automatically monitors per-core CPU load, detects CPU topology
(physical cores, SMT/HT siblings, and Intel hybrid P-core / E-core efficiency classes),
selects the least-loaded free cores, and pins ONLY TTS inference compute threads
(PyTorch OpenMP + ONNX Runtime + synthesis worker) to those free cores at
BELOW_NORMAL priority — while keeping UI and WASAPI/PortAudio real-time audio threads
100% untouched.

Zero extra dependencies beyond `psutil` (already installed) + Win32 `ctypes`.
"""
from __future__ import annotations

import contextlib
import ctypes
import ctypes.wintypes as wt
import os
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Dict, Iterator, List, Optional, Set, Tuple

import psutil

# Win32 constants
_TH32CS_SNAPTHREAD = 0x00000004
_THREAD_SET_INFORMATION = 0x0020
_THREAD_QUERY_INFORMATION = 0x0040
_THREAD_SET_LIMITED_INFORMATION = 0x0400
_THREAD_QUERY_LIMITED_INFORMATION = 0x0800
_THREAD_PRIORITY_LOWEST = -2
_THREAD_PRIORITY_BELOW_NORMAL = -1
_THREAD_PRIORITY_NORMAL = 0
_THREAD_PRIORITY_ABOVE_NORMAL = 1
_THREAD_PRIORITY_HIGHEST = 2

_RELATION_PROCESSOR_CORE = 0

# Foreground processes that are NOT games (desktop/browsers/editors/ZhanulVoice itself)
_NON_GAME_EXES = {
    "explorer.exe",
    "dwm.exe",
    "taskmgr.exe",
    "searchhost.exe",
    "shellexperiencehost.exe",
    "applicationframehost.exe",
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
    "opera.exe",
    "brave.exe",
    "vivaldi.exe",
    "yandex.exe",
    "code.exe",
    "cursor.exe",
    "antigravity.exe",
    "claude.exe",
    "chatgpt.exe",
    "discord.exe",
    "telegram.exe",
    "spotify.exe",
    "obsidian.exe",
    "notion.exe",
    "slack.exe",
    "teams.exe",
    "steam.exe",
    "steamwebhelper.exe",
    "epicgameslauncher.exe",
    "python.exe",
    "pythonw.exe",
    "zhanulvoice.exe",
    "cmd.exe",
    "powershell.exe",
    "pwsh.exe",
    "windowsterminal.exe",
    "notepad.exe",
    "vlc.exe",
    "obs64.exe",
    "devenv.exe",
    "pycharm64.exe",
    "idea64.exe",
    "rider64.exe",
}


class _THREADENTRY32(ctypes.Structure):
    _fields_ = [
        ("dwSize", wt.DWORD),
        ("cntUsage", wt.DWORD),
        ("th32ThreadID", wt.DWORD),
        ("th32OwnerProcessID", wt.DWORD),
        ("tpBasePri", wt.LONG),
        ("tpDeltaPri", wt.LONG),
        ("dwFlags", wt.DWORD),
    ]


@dataclass
class CpuTopology:
    logical_count: int
    physical_count: int
    # Each physical core -> list of logical CPU indices (e.g. [[0, 1], [2, 3], ...])
    physical_groups: List[List[int]]
    # Physical core index -> efficiency class (0 = E-core on Intel hybrid, >0 = P-core)
    efficiency_classes: Dict[int, int]
    is_hybrid: bool


@dataclass
class CpuAllocation:
    mode: str  # "auto" | "reserve" | "eco" | "off"
    logical_cores: List[int]
    affinity_mask: int
    num_threads: int
    avg_load_pct: float
    selected_avg_load_pct: float
    free_physical_count: int
    using_ecores: bool
    active_game_name: str = ""
    per_core_loads: List[float] = field(default_factory=list)
    timestamp: float = field(default_factory=time.monotonic)
    work_pool_mask: int = 0
    worker_priority: int = _THREAD_PRIORITY_BELOW_NORMAL
    is_saturated: bool = False


def detect_cpu_topology() -> CpuTopology:
    """Detect physical core groups and Intel hybrid EfficiencyClass via Win32 API."""
    logical_count = max(1, os.cpu_count() or 1)
    physical_count = max(1, psutil.cpu_count(logical=False) or logical_count)

    # Cap bitmask-addressable CPUs to 64 (standard Win32 single processor group)
    addressable = min(logical_count, 64)

    if os.name == "nt":
        try:
            k32 = ctypes.windll.kernel32
            buf_len = wt.DWORD(0)
            k32.GetLogicalProcessorInformationEx(_RELATION_PROCESSOR_CORE, None, ctypes.byref(buf_len))
            if buf_len.value > 0:
                buf = (ctypes.c_ubyte * buf_len.value)()
                ok = k32.GetLogicalProcessorInformationEx(
                    _RELATION_PROCESSOR_CORE, ctypes.byref(buf), ctypes.byref(buf_len)
                )
                if ok:
                    raw = bytes(buf)
                    offset = 0
                    groups: List[List[int]] = []
                    eff_classes: Dict[int, int] = {}
                    # SYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX header:
                    # DWORD Relationship (4), DWORD Size (4)
                    # PROCESSOR_RELATIONSHIP:
                    # BYTE Flags (1), BYTE EfficiencyClass (1), BYTE Reserved[20], WORD GroupCount (2),
                    # GROUP_AFFINITY GroupMask[GroupCount]: KAFFINITY Mask (8 on x64), WORD Group (2), WORD Reserved[3] (6)
                    ptr_size = ctypes.sizeof(ctypes.c_void_p)
                    while offset + 8 <= len(raw):
                        rel = int.from_bytes(raw[offset : offset + 4], "little")
                        size = int.from_bytes(raw[offset + 4 : offset + 8], "little")
                        if size < 8:
                            break
                        if rel == _RELATION_PROCESSOR_CORE and offset + 32 + ptr_size <= len(raw):
                            eff_cls = raw[offset + 9]
                            group_count = int.from_bytes(raw[offset + 30 : offset + 32], "little")
                            if group_count >= 1:
                                mask_off = offset + 32
                                mask = int.from_bytes(raw[mask_off : mask_off + ptr_size], "little")
                                group_id = int.from_bytes(
                                    raw[mask_off + ptr_size : mask_off + ptr_size + 2], "little"
                                )
                                if group_id == 0 and mask != 0:
                                    cores = [i for i in range(addressable) if (mask & (1 << i))]
                                    if cores:
                                        eff_classes[len(groups)] = eff_cls
                                        groups.append(cores)
                        offset += size

                    if groups:
                        distinct_classes = set(eff_classes.values())
                        is_hybrid = len(distinct_classes) > 1
                        return CpuTopology(
                            logical_count=addressable,
                            physical_count=len(groups),
                            physical_groups=groups,
                            efficiency_classes=eff_classes,
                            is_hybrid=is_hybrid,
                        )
        except Exception:
            pass

    # Clean fallback: pair logical cores if SMT is present (e.g. 12 logical / 6 physical -> 2 per core)
    per_phys = max(1, addressable // max(1, physical_count))
    groups = []
    eff_classes = {}
    for p_idx in range(0, addressable, per_phys):
        chunk = list(range(p_idx, min(addressable, p_idx + per_phys)))
        eff_classes[len(groups)] = 0
        groups.append(chunk)
    return CpuTopology(
        logical_count=addressable,
        physical_count=len(groups),
        physical_groups=groups,
        efficiency_classes=eff_classes,
        is_hybrid=False,
    )


_USER32_TYPED = None
_FG_PID_NAME_CACHE: Dict[int, str] = {}


def _get_user32():
    global _USER32_TYPED
    if _USER32_TYPED is None and os.name == "nt":
        u32 = ctypes.WinDLL("user32", use_last_error=True)
        u32.GetForegroundWindow.argtypes = []
        u32.GetForegroundWindow.restype = wt.HWND
        u32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
        u32.GetWindowThreadProcessId.restype = wt.DWORD
        u32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
        u32.GetWindowRect.restype = wt.BOOL
        u32.GetSystemMetrics.argtypes = [ctypes.c_int]
        u32.GetSystemMetrics.restype = ctypes.c_int
        _USER32_TYPED = u32
    return _USER32_TYPED


def _detect_foreground_heavy_app(own_pid: int) -> str:
    """Return foreground process name if a likely game / heavy 3D app is active, else ''."""
    if os.name != "nt":
        return ""
    try:
        u32 = _get_user32()
        if u32 is None:
            return ""
        hwnd = u32.GetForegroundWindow()
        if not hwnd:
            return ""
        pid = wt.DWORD(0)
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        fg_pid = int(pid.value)
        if fg_pid <= 4 or fg_pid == own_pid:
            return ""
        cached_name = _FG_PID_NAME_CACHE.get(fg_pid)
        if cached_name is None:
            proc = psutil.Process(fg_pid)
            cached_name = proc.name()
            if len(_FG_PID_NAME_CACHE) > 64:
                _FG_PID_NAME_CACHE.clear()
            _FG_PID_NAME_CACHE[fg_pid] = cached_name
        else:
            proc = None
        if cached_name.lower() in _NON_GAME_EXES:
            return ""
        try:
            rss_mb = (
                (proc if proc is not None else psutil.Process(fg_pid)).memory_info().rss
                / (1024 * 1024)
            )
        except Exception:
            rss_mb = 0.0
        rect = wt.RECT()
        is_fullscreen = False
        if u32.GetWindowRect(hwnd, ctypes.byref(rect)):
            w = rect.right - rect.left
            h = rect.bottom - rect.top
            sw = u32.GetSystemMetrics(0)
            sh = u32.GetSystemMetrics(1)
            is_fullscreen = sw > 0 and sh > 0 and w >= sw - 8 and h >= sh - 8
        if (is_fullscreen and rss_mb >= 120.0) or rss_mb >= 600.0:
            return _path_stem(cached_name)
    except Exception:
        pass
    return ""


def _path_stem(filename: str) -> str:
    base = filename.rsplit(".", 1)[0] if "." in filename else filename
    return base[:24]


_K32_TYPED = None
_NTDLL_TYPED = None


def _get_k32():
    """Return a private ctypes.WinDLL('kernel32') with strict 64-bit HANDLE argtypes/restypes."""
    global _K32_TYPED
    if _K32_TYPED is None and os.name == "nt":
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.argtypes = []
        k32.GetCurrentProcess.restype = wt.HANDLE
        k32.GetCurrentThread.argtypes = []
        k32.GetCurrentThread.restype = wt.HANDLE
        k32.GetThreadId.argtypes = [wt.HANDLE]
        k32.GetThreadId.restype = wt.DWORD
        k32.OpenThread.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        k32.OpenThread.restype = wt.HANDLE
        k32.CloseHandle.argtypes = [wt.HANDLE]
        k32.CloseHandle.restype = wt.BOOL
        k32.GetThreadPriority.argtypes = [wt.HANDLE]
        k32.GetThreadPriority.restype = ctypes.c_int
        k32.SetThreadPriority.argtypes = [wt.HANDLE, ctypes.c_int]
        k32.SetThreadPriority.restype = wt.BOOL
        k32.SetThreadAffinityMask.argtypes = [wt.HANDLE, ctypes.c_size_t]
        k32.SetThreadAffinityMask.restype = ctypes.c_size_t
        k32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
        k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
        k32.Thread32First.argtypes = [wt.HANDLE, ctypes.POINTER(_THREADENTRY32)]
        k32.Thread32First.restype = wt.BOOL
        k32.Thread32Next.argtypes = [wt.HANDLE, ctypes.POINTER(_THREADENTRY32)]
        k32.Thread32Next.restype = wt.BOOL
        _K32_TYPED = k32
    return _K32_TYPED


def _get_ntdll():
    global _NTDLL_TYPED
    if _NTDLL_TYPED is None and os.name == "nt":
        nt = ctypes.WinDLL("ntdll")
        nt.NtGetNextThread.argtypes = [
            wt.HANDLE,
            wt.HANDLE,
            wt.DWORD,
            wt.ULONG,
            wt.ULONG,
            ctypes.POINTER(wt.HANDLE),
        ]
        nt.NtGetNextThread.restype = ctypes.c_long
        _NTDLL_TYPED = nt
    return _NTDLL_TYPED


def _set_thread_affinity_and_priority(
    tid: int,
    affinity_mask: Optional[int],
    priority: Optional[int],
    *,
    skip_high_priority: bool = True,
) -> bool:
    """Apply Win32 thread affinity mask & priority to a single thread ID safely."""
    if os.name != "nt" or tid <= 0:
        return False
    k32 = _get_k32()
    access = (
        _THREAD_SET_INFORMATION
        | _THREAD_QUERY_INFORMATION
        | _THREAD_SET_LIMITED_INFORMATION
        | _THREAD_QUERY_LIMITED_INFORMATION
    )
    h_thread = k32.OpenThread(access, False, wt.DWORD(tid))
    if not h_thread:
        return False
    try:
        if skip_high_priority:
            cur_prio = int(k32.GetThreadPriority(h_thread))
            # Never touch WASAPI / PortAudio / MMCSS real-time audio threads (+2, +15, +18)
            if cur_prio >= _THREAD_PRIORITY_HIGHEST and cur_prio != 0x7FFFFFFF:
                return False
        if affinity_mask is not None and affinity_mask > 0:
            k32.SetThreadAffinityMask(h_thread, ctypes.c_size_t(affinity_mask))
        if priority is not None:
            k32.SetThreadPriority(h_thread, ctypes.c_int(priority))
        return True
    except Exception:
        return False
    finally:
        k32.CloseHandle(h_thread)


def _list_own_thread_ids(own_pid: int) -> List[int]:
    """Enumerate all Win32 Thread IDs belonging to the current process (0.04ms via NtGetNextThread)."""
    if os.name != "nt":
        return []
    k32 = _get_k32()
    if own_pid == os.getpid():
        try:
            nt = _get_ntdll()
            cur_proc = k32.GetCurrentProcess()
            tids_fast: List[int] = []
            h_prev = wt.HANDLE(0)
            while True:
                h_next = wt.HANDLE(0)
                st = nt.NtGetNextThread(
                    cur_proc,
                    h_prev,
                    _THREAD_QUERY_LIMITED_INFORMATION,
                    0,
                    0,
                    ctypes.byref(h_next),
                )
                if h_prev.value:
                    k32.CloseHandle(h_prev)
                if st != 0 or not h_next.value:
                    break
                tid = int(k32.GetThreadId(h_next))
                if tid > 0:
                    tids_fast.append(tid)
                h_prev = h_next
            if tids_fast:
                return tids_fast
        except Exception:
            pass
    snap = k32.CreateToolhelp32Snapshot(_TH32CS_SNAPTHREAD, 0)
    if not snap or snap == ctypes.c_void_p(-1).value:
        return []
    tids: List[int] = []
    try:
        te = _THREADENTRY32()
        te.dwSize = ctypes.sizeof(_THREADENTRY32)
        if k32.Thread32First(snap, ctypes.byref(te)):
            while True:
                if int(te.th32OwnerProcessID) == own_pid:
                    tids.append(int(te.th32ThreadID))
                if not k32.Thread32Next(snap, ctypes.byref(te)):
                    break
    except Exception:
        pass
    finally:
        k32.CloseHandle(snap)
    return tids


class SmartCpuScheduler:
    """Real-time game-aware CPU core selector and compute-thread isolator."""

    def __init__(self) -> None:
        self.topology: CpuTopology = detect_cpu_topology()
        self._own_pid: int = os.getpid()
        self._lock = threading.RLock()
        self._mode: str = "auto"  # "auto" | "reserve" | "eco" | "off"
        self._compute_device: str = "gpu"  # "gpu" | "cpu"
        self._protected_tids: Set[int] = set()
        self._applied_thread_state: Dict[int, Tuple[int, int]] = {}
        self._ema_loads: List[float] = [0.0] * self.topology.logical_count
        self._has_sample: bool = False
        self._active_game: str = ""
        self._last_alloc: Optional[CpuAllocation] = None
        self._stop_evt = threading.Event()
        self._wake_evt = threading.Event()
        self._monitor_thread: Optional[threading.Thread] = None
        self._last_torch_threads: int = 0
        self._in_inference: int = 0
        self._last_sample_ts: float = 0.0
        self._full_mask: int = (1 << self.topology.logical_count) - 1

        # Protect the creator thread (typically Main Qt UI thread) automatically
        self.register_protected_current_thread()
        # Prime psutil per-cpu baseline once
        try:
            psutil.cpu_percent(interval=None, percpu=True)
        except Exception:
            pass

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def is_active(self) -> bool:
        return self._compute_device == "cpu" and self._mode in ("auto", "reserve", "eco")

    def register_protected_thread(self, native_tid: int) -> None:
        """Mark a thread (UI, WASAPI audio, playback) so it is NEVER throttled or restricted."""
        if native_tid > 0:
            with self._lock:
                self._protected_tids.add(int(native_tid))

    def register_protected_current_thread(self) -> None:
        try:
            self.register_protected_thread(threading.get_native_id())
        except Exception:
            pass

    def configure(self, *, compute_device: Optional[str] = None, mode: Optional[str] = None) -> None:
        """Update active compute device and smart CPU mode; start/stop lightweight monitor."""
        with self._lock:
            if compute_device is not None:
                self._compute_device = "cpu" if str(compute_device).lower() == "cpu" else "gpu"
            if mode is not None:
                m = str(mode).lower().strip()
                self._mode = m if m in ("auto", "reserve", "eco", "off") else "auto"

            should_monitor = self.is_active
            if should_monitor:
                self._ensure_monitor_running()
                self._wake_evt.set()
            else:
                self._wake_evt.set()
                self._restore_all_compute_threads()

    def shutdown(self) -> None:
        self._stop_evt.set()
        self._wake_evt.set()
        self._restore_all_compute_threads()

    def _ensure_monitor_running(self) -> None:
        if self._monitor_thread is not None and self._monitor_thread.is_alive():
            return
        self._stop_evt.clear()
        self._wake_evt.clear()
        self._monitor_thread = threading.Thread(
            target=self._monitor_loop,
            name="ZhanulCpuMonitor",
            daemon=True,
        )
        self._monitor_thread.start()

    def _monitor_loop(self) -> None:
        self.register_protected_current_thread()
        try:
            if os.name == "nt":
                k32 = _get_k32()
                k32.SetThreadPriority(k32.GetCurrentThread(), _THREAD_PRIORITY_LOWEST)
        except Exception:
            pass

        while not self._stop_evt.is_set():
            if not self.is_active:
                self._wake_evt.wait()
                self._wake_evt.clear()
                continue
            prev = self._last_alloc
            prev_key = (
                (prev.work_pool_mask, prev.worker_priority, prev.num_threads)
                if prev is not None
                else (0, 0, 0)
            )
            self.sample_now()
            with self._lock:
                cur = self._last_alloc
                in_inf = self._in_inference > 0
            cur_key = (
                (cur.work_pool_mask, cur.worker_priority, cur.num_threads)
                if cur is not None
                else (0, 0, 0)
            )
            if in_inf and cur is not None and cur_key != prev_key:
                self._apply_torch_threads(cur.num_threads)
                self._apply_compute_affinity(cur)
            self._stop_evt.wait(1.5)

    def sample_now(self) -> List[float]:
        """Take one non-blocking per-core CPU sample and update smoothed EMA loads."""
        try:
            now = time.monotonic()
            game_name = _detect_foreground_heavy_app(self._own_pid)
            if self._has_sample and (now - self._last_sample_ts) < 0.35:
                # Avoid bogus near-0% spikes from sub-350ms psutil delta windows
                with self._lock:
                    self._active_game = game_name
                    self._last_alloc = self._compute_allocation_locked()
                return list(self._ema_loads)
            raw = psutil.cpu_percent(interval=None, percpu=True)
            if not raw:
                return list(self._ema_loads)
            n = self.topology.logical_count
            samples = [float(raw[i]) if i < len(raw) else 0.0 for i in range(n)]
            with self._lock:
                self._last_sample_ts = now
                if not self._has_sample:
                    self._ema_loads = samples
                    self._has_sample = True
                else:
                    # Responsive yet smooth EMA (55% fresh, 45% history)
                    self._ema_loads = [
                        round(0.55 * s + 0.45 * prev, 1)
                        for s, prev in zip(samples, self._ema_loads)
                    ]
                self._active_game = game_name
                self._last_alloc = self._compute_allocation_locked()
            return samples
        except Exception:
            return list(self._ema_loads)

    def _compute_allocation_locked(self) -> CpuAllocation:
        topo = self.topology
        loads = list(self._ema_loads)
        avg_load = round(sum(loads) / max(1, len(loads)), 1)
        mode = self._mode
        game_name = self._active_game

        # Off mode -> full CPU access, capped at 4T to avoid OpenMP 6T thrashing cliff on dual-thread PocketTTS
        if mode == "off":
            default_threads = min(max(2, topo.physical_count), 4)
            return CpuAllocation(
                mode="off",
                logical_cores=list(range(topo.logical_count)),
                affinity_mask=self._full_mask,
                num_threads=default_threads,
                avg_load_pct=avg_load,
                selected_avg_load_pct=avg_load,
                free_physical_count=topo.physical_count,
                using_ecores=False,
                active_game_name=game_name,
                per_core_loads=loads,
                work_pool_mask=self._full_mask,
                worker_priority=_THREAD_PRIORITY_NORMAL,
            )

        # Score each physical core: lower score = better / freer for TTS
        # Tuple: (score, phys_idx, primary_logical_cpu, phys_avg_load, is_ecore)
        min_eff = min(topo.efficiency_classes.values()) if topo.efficiency_classes else 0
        busy_system = bool(game_name) or avg_load >= 40.0

        scored: List[Tuple[float, int, int, float, bool]] = []
        free_phys_count = 0

        for phys_idx, lcpus in enumerate(topo.physical_groups):
            # Physical core load = max/avg of its SMT siblings (if either sibling is hot, core is busy)
            sibling_loads = [loads[c] if c < len(loads) else 0.0 for c in lcpus]
            phys_load = 0.65 * max(sibling_loads) + 0.35 * (sum(sibling_loads) / len(sibling_loads))
            # Pick the cooler logical sibling on this physical core
            best_logical = min(lcpus, key=lambda c: loads[c] if c < len(loads) else 0.0)
            is_ecore = topo.is_hybrid and (topo.efficiency_classes.get(phys_idx, 0) == min_eff)

            if phys_load < 50.0 and phys_idx != 0:
                free_phys_count += 1

            score = phys_load
            # Strongly protect Core 0 (Windows interrupts, audio DPCs, primary game render thread)
            if phys_idx == 0 and topo.physical_count >= 3:
                score += 45.0
            # Lightly protect Core 1 when we have >= 6 physical cores and a game is running
            elif phys_idx == 1 and topo.physical_count >= 6 and busy_system:
                score += 18.0

            # On Intel hybrid CPUs, prefer idle E-cores when gaming so P-cores stay 100% for FPS!
            if is_ecore and (busy_system or mode == "eco"):
                score -= 22.0

            scored.append((score, phys_idx, best_logical, phys_load, is_ecore))

        scored.sort(key=lambda item: (item[0], -item[1]))  # Tie-break toward higher core indices

        # Precompute game-safe reserved pool excluding Core 0 & Core 1 on >=6C (Core 0 on 3-4C)
        min_phys = 2 if topo.physical_count >= 6 else (1 if topo.physical_count >= 3 else 0)
        reserved_pool_mask = 0
        for phys_idx, lcpus in enumerate(topo.physical_groups):
            if phys_idx >= min_phys:
                for c in lcpus:
                    reserved_pool_mask |= 1 << c
        if reserved_pool_mask == 0:
            reserved_pool_mask = self._full_mask
        reserved_phys_count = max(1, topo.physical_count - min_phys)
        reserved_threads = min(3, max(2, reserved_phys_count))

        if mode == "reserve":
            res_scored = [item for item in scored if item[1] >= min_phys] or scored
            res_chosen = res_scored[: min(reserved_threads, len(res_scored))]
            res_logical = sorted(item[2] for item in res_chosen)
            res_mask = 0
            for lcpu in res_logical:
                res_mask |= 1 << lcpu
            if res_mask == 0:
                res_mask = reserved_pool_mask
            res_sel_avg = round(
                sum(item[3] for item in res_chosen) / max(1, len(res_chosen)),
                1,
            )
            return CpuAllocation(
                mode="reserve",
                logical_cores=res_logical,
                affinity_mask=res_mask,
                num_threads=reserved_threads,
                avg_load_pct=avg_load,
                selected_avg_load_pct=res_sel_avg,
                free_physical_count=free_phys_count,
                using_ecores=bool(res_chosen) and all(item[4] for item in res_chosen),
                active_game_name=game_name,
                per_core_loads=loads,
                work_pool_mask=reserved_pool_mask,
                worker_priority=_THREAD_PRIORITY_ABOVE_NORMAL,
            )

        # Determine optimal thread count T without starving either TTS or the game
        phys_n = topo.physical_count
        if mode == "eco":
            # Competitive gaming / max FPS protection: strictly 2 coolest non-Core-0 cores (3 on >=10-core CPUs)
            max_cap = 2 if phys_n <= 8 else 3
            min_threads = 2 if phys_n >= 3 else 1
            target_threads = max(min_threads, min(max_cap, max(min_threads, free_phys_count)))
        else:
            # "auto": dynamically scale to free cores, polite under load, fast when desktop idle
            if phys_n <= 2:
                target_threads = max(1, phys_n)
            elif phys_n <= 4:
                target_threads = 2 if busy_system else 3
            else:
                polite_cap = max(2, min(4, phys_n // 2))
                # Cap at 4T: PocketTTS runs 2 concurrent PyTorch threads (flow_lm + mimi), so >4T causes OpenMP contention
                idle_cap = min(4, max(3, phys_n - 1))
                if busy_system:
                    # Take up to polite_cap free cores (always at least 2 so audio stays real-time)
                    target_threads = max(2, min(polite_cap, max(2, free_phys_count)))
                else:
                    target_threads = max(2, min(idle_cap, max(3, free_phys_count)))

        chosen = scored[: min(target_threads, len(scored))]
        selected_logical: List[int] = sorted(item[2] for item in chosen)
        using_ecores = bool(chosen) and all(item[4] for item in chosen)

        sel_avg = round(
            sum(item[3] for item in chosen) / max(1, len(chosen)),
            1,
        )

        # Hysteresis (anti-thrash): if mode, game state, and thread count are unchanged,
        # keep the previous core set unless the new set is at least 12% cooler so L1/L2 cache stays warm!
        prev = self._last_alloc
        if (
            prev is not None
            and prev.mode == mode
            and prev.num_threads == len(selected_logical)
            and bool(prev.active_game_name) == bool(game_name)
            and prev.logical_cores
            and prev.logical_cores != selected_logical
        ):
            prev_loads = [loads[c] if c < len(loads) else 100.0 for c in prev.logical_cores]
            prev_cur_avg = sum(prev_loads) / max(1, len(prev_loads))
            if prev_cur_avg < 65.0 and (prev_cur_avg - sel_avg) < 12.0:
                selected_logical = list(prev.logical_cores)
                sel_avg = round(prev_cur_avg, 1)
                using_ecores = prev.using_ecores

        # Build affinity bitmask: include primary cool logical CPU of each chosen physical core
        # (1 thread per physical core so AVX2/SIMD units don't fight on HT siblings).
        mask = 0
        for lcpu in selected_logical:
            mask |= 1 << lcpu
        if mask == 0:
            mask = self._full_mask

        # Under heavy all-core saturation (e.g. Squad/Witcher 3 DX12), hard-pinning BELOW_NORMAL
        # workers to 1-2 busy logical CPUs starves synthesis (RTF 3-4x, multi-second stutters).
        # Reserve the non-Core-0/1 pool with 3T at ABOVE_NORMAL (+1) while keeping Core 0 & 1
        # strictly untouched for the game's render thread & Windows audio DPCs.
        saturated = (
            (sel_avg >= 30.0 or avg_load >= 35.0)
            if game_name
            else (sel_avg >= 40.0 or avg_load >= 45.0)
        )
        saturated_heavy = sel_avg >= 45.0 or avg_load >= 50.0
        out_threads = max(1, len(selected_logical))
        if mode == "auto" and saturated_heavy and not using_ecores:
            work_pool_mask = reserved_pool_mask
            worker_priority = _THREAD_PRIORITY_ABOVE_NORMAL
            out_threads = min(reserved_threads, max(out_threads, reserved_threads))
        elif using_ecores:
            work_pool_mask = mask
            worker_priority = (
                _THREAD_PRIORITY_NORMAL
                if (mode == "auto" and saturated)
                else _THREAD_PRIORITY_BELOW_NORMAL
            )
        elif saturated or bool(game_name):
            work_pool_mask = reserved_pool_mask
            worker_priority = (
                _THREAD_PRIORITY_NORMAL
                if (mode == "auto" and saturated)
                else _THREAD_PRIORITY_BELOW_NORMAL
            )
        else:
            work_pool_mask = mask
            worker_priority = _THREAD_PRIORITY_BELOW_NORMAL

        return CpuAllocation(
            mode=mode,
            logical_cores=selected_logical,
            affinity_mask=mask,
            num_threads=out_threads,
            avg_load_pct=avg_load,
            selected_avg_load_pct=sel_avg,
            free_physical_count=free_phys_count,
            using_ecores=using_ecores,
            active_game_name=game_name,
            per_core_loads=loads,
            work_pool_mask=work_pool_mask,
            worker_priority=worker_priority,
            is_saturated=saturated,
        )

    def get_allocation(self, *, refresh: bool = False) -> CpuAllocation:
        """Return current dynamic free-core allocation (refreshes sample if stale or requested)."""
        with self._lock:
            stale = (
                self._last_alloc is None
                or (time.monotonic() - self._last_alloc.timestamp) > 2.5
            )
        if refresh or stale or not self._has_sample:
            self.sample_now()
        with self._lock:
            if self._last_alloc is None:
                self._last_alloc = self._compute_allocation_locked()
            return self._last_alloc

    def configure_ort_session_options(self, opts) -> CpuAllocation:
        """Configure ONNX Runtime SessionOptions for polite, zero-spin free-core CPU execution."""
        alloc = self.get_allocation(refresh=True)
        if self.is_active:
            # ONNX Runtime fixes intra_op thread pool size at session creation time.
            # Cap it at a game-safe ceiling (<= half physical cores, 2..4) so if a game launches
            # later and live affinity shrinks to fewer free cores, ORT threads never oversubscribe!
            game_safe_cap = max(2, min(4, max(2, self.topology.physical_count // 2)))
            ort_threads = max(1, min(alloc.num_threads, game_safe_cap))
            opts.intra_op_num_threads = ort_threads
            opts.inter_op_num_threads = 1
            opts.enable_cpu_mem_arena = False
            opts.enable_mem_pattern = True
            # CRITICAL FOR GAMING: disable ONNX Runtime 100% busy-spin waiting between ops!
            for key, val in (
                ("session.intra_op.allow_spinning", "0"),
                ("session.inter_op.allow_spinning", "0"),
            ):
                try:
                    opts.add_session_config_entry(key, val)
                except Exception:
                    pass
        else:
            opts.intra_op_num_threads = min(4, max(2, self.topology.physical_count))
        return alloc

    def _apply_torch_threads(self, num_threads: int) -> None:
        """Update PyTorch CPU intra-op thread count if torch is already imported (zero import overhead)."""
        torch_mod = sys.modules.get("torch")
        if torch_mod is None:
            return
        target = max(1, int(num_threads))
        try:
            cur = int(torch_mod.get_num_threads())
        except Exception:
            cur = self._last_torch_threads
        if cur == target:
            self._last_torch_threads = target
            return
        try:
            torch_mod.set_num_threads(target)
            self._last_torch_threads = target
        except Exception:
            pass

    def set_torch_threads_override(self, num_threads: int) -> None:
        """Synchronize PyTorch intra-op threads and scheduler cache when a runner switches mode."""
        self._apply_torch_threads(max(1, int(num_threads)))

    def pin_current_thread(
        self,
        affinity_mask: int,
        priority: int = _THREAD_PRIORITY_BELOW_NORMAL,
    ) -> bool:
        """Pin the calling compute worker thread to an explicit CPU mask and priority."""
        if os.name != "nt" or not affinity_mask or affinity_mask <= 0:
            return False
        try:
            tid = threading.get_native_id()
            ok = _set_thread_affinity_and_priority(
                tid,
                int(affinity_mask),
                int(priority),
                skip_high_priority=False,
            )
            if ok:
                with self._lock:
                    self._applied_thread_state[int(tid)] = (int(affinity_mask), int(priority))
            return ok
        except Exception:
            return False

    def apply_active_compute_pool(self, alloc: CpuAllocation) -> None:
        """Apply active reserved/game-safe pool affinity and priority to compute/OpenMP threads."""
        self._apply_compute_affinity(alloc)

    def _apply_compute_affinity(self, alloc: CpuAllocation) -> None:
        """Pin current synthesis worker + native compute pool threads to the active game-safe pool."""
        if os.name != "nt":
            return
        eff_mask = alloc.work_pool_mask or alloc.affinity_mask
        eff_prio = alloc.worker_priority
        target = (int(eff_mask), int(eff_prio))
        with self._lock:
            protected = set(self._protected_tids)
            applied = dict(self._applied_thread_state)
        cur_tid = 0

        try:
            cur_tid = int(threading.get_native_id())
            if cur_tid not in protected and applied.get(cur_tid) != target:
                if _set_thread_affinity_and_priority(
                    cur_tid, eff_mask, eff_prio, skip_high_priority=False
                ):
                    with self._lock:
                        self._applied_thread_state[cur_tid] = target
        except Exception:
            pass

        tids = _list_own_thread_ids(self._own_pid)
        live_set = set(tids)
        updates: Dict[int, Tuple[int, int]] = {}
        for tid in tids:
            if tid == cur_tid or tid in protected:
                continue
            if applied.get(tid) == target:
                continue
            if _set_thread_affinity_and_priority(
                tid, eff_mask, eff_prio, skip_high_priority=True
            ):
                updates[tid] = target
        with self._lock:
            if updates:
                self._applied_thread_state.update(updates)
            for dead in [k for k in self._applied_thread_state if k not in live_set]:
                self._applied_thread_state.pop(dead, None)

    def _restore_all_compute_threads(self) -> None:
        """Restore full CPU affinity and normal priority on compute threads when switching to GPU/Off."""
        if os.name != "nt":
            return
        with self._lock:
            protected = set(self._protected_tids)
            self._applied_thread_state.clear()
        for tid in _list_own_thread_ids(self._own_pid):
            if tid in protected:
                continue
            _set_thread_affinity_and_priority(
                tid,
                self._full_mask,
                _THREAD_PRIORITY_NORMAL,
                skip_high_priority=True,
            )
        default_t = min(max(2, self.topology.physical_count), 4)
        self._apply_torch_threads(default_t)

    @contextlib.contextmanager
    def inference_guard(
        self,
        *,
        provider: str = "CPU",
        max_torch_threads: Optional[int] = None,
    ) -> Iterator[Optional[CpuAllocation]]:
        """Wrap any TTS synthesis block to dynamically pin CPU compute to currently free cores.

        No-op when running on GPU CUDA or when Smart CPU mode is Off.
        Also activates automatically when a GPU-configured engine falls back to CPU!
        """
        is_cpu_run = "cpu" in str(provider).lower()
        if not is_cpu_run or self._mode == "off":
            yield None
            return

        if not self.is_active:
            with self._lock:
                self._ensure_monitor_running()
                self._wake_evt.set()

        alloc = self.get_allocation(refresh=True)
        with self._lock:
            self._in_inference += 1
        target_t = alloc.num_threads
        if max_torch_threads is not None:
            target_t = max(1, min(target_t, int(max_torch_threads)))
        self._apply_torch_threads(target_t)
        self._apply_compute_affinity(alloc)
        try:
            yield alloc
        finally:
            with self._lock:
                self._in_inference = max(0, self._in_inference - 1)

    def format_status_summary(self, *, lang: str = "ru") -> str:
        """Compact 1-line human-readable telemetry string for the Voice & Audio UI."""
        alloc = self.get_allocation(refresh=False)
        cores_str = ",".join(str(c) for c in alloc.logical_cores)
        if alloc.mode == "off":
            if lang == "ru":
                return f"Все ядра ({self.topology.logical_count}) · загрузка {alloc.avg_load_pct:.0f}%"
            if lang == "zh":
                return f"全部核心 ({self.topology.logical_count}) · 负载 {alloc.avg_load_pct:.0f}%"
            return f"All cores ({self.topology.logical_count}) · load {alloc.avg_load_pct:.0f}%"

        is_reserved = alloc.mode == "reserve" or (
            alloc.mode == "auto" and alloc.worker_priority >= _THREAD_PRIORITY_ABOVE_NORMAL
        )
        if lang == "ru":
            tail = f" · игра: {alloc.active_game_name}" if alloc.active_game_name else f" · CPU {alloc.avg_load_pct:.0f}%"
            if is_reserved:
                return f"Резерв [{cores_str}] ({alloc.num_threads} пот., +1){tail}"
            prefix = "E-ядра" if alloc.using_ecores else "Ядра"
            return f"{prefix} [{cores_str}] ({alloc.num_threads} пот.){tail}"
        if lang == "zh":
            tail = f" · 游戏: {alloc.active_game_name}" if alloc.active_game_name else f" · CPU {alloc.avg_load_pct:.0f}%"
            if is_reserved:
                return f"预留 [{cores_str}] ({alloc.num_threads}线程, +1){tail}"
            prefix = "E核" if alloc.using_ecores else "空闲核"
            return f"{prefix} [{cores_str}] ({alloc.num_threads}线程){tail}"
        tail = f" · game: {alloc.active_game_name}" if alloc.active_game_name else f" · CPU {alloc.avg_load_pct:.0f}%"
        if is_reserved:
            return f"Reserved [{cores_str}] ({alloc.num_threads}T, +1){tail}"
        prefix = "E-cores" if alloc.using_ecores else "Free cores"
        return f"{prefix} [{cores_str}] ({alloc.num_threads}T){tail}"


_SCHEDULER: Optional[SmartCpuScheduler] = None
_SCHEDULER_LOCK = threading.Lock()


def get_cpu_scheduler() -> SmartCpuScheduler:
    global _SCHEDULER
    if _SCHEDULER is None:
        with _SCHEDULER_LOCK:
            if _SCHEDULER is None:
                _SCHEDULER = SmartCpuScheduler()
    return _SCHEDULER
