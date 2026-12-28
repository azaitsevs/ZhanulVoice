from __future__ import annotations

import math
import os
import queue
import threading
import time
from collections import OrderedDict, deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Deque, List, Optional, Tuple

import numpy as np
import sounddevice as sd
import soundfile as sf

from app.voice_fx import soft_limit

try:
    import soxr as _soxr
except ImportError:
    _soxr = None

MIXER_SR = 48000
BLOCK_SIZE = 960  # Exact 20ms frame at 48 kHz (matches Discord/Opus/WASAPI native pacing)


# Serialize ALL pycaw/comtypes calls across threads — comtypes/pycaw wrapper init is NOT thread-safe
# and concurrent GetAllDevices/GetAllSessions/GetSpeakers calls can trigger a native 0xC0000005 crash!
COM_PYCAW_LOCK = threading.Lock()


def _is_hifi_cable_name(name: str) -> bool:
    low = (name or "").lower()
    return "hi-fi cable" in low or "hifi cable" in low


def _is_virtual_mic_render_name(name: str) -> bool:
    low = (name or "").lower()
    if not low or _is_hifi_cable_name(low):
        return False
    return any(
        k in low for k in ("zhanulmicro", "kokoromicro", "vb-audio virtual cable", "cable input")
    )


def _is_virtual_mic_capture_name(name: str) -> bool:
    low = (name or "").lower()
    if not low or _is_hifi_cable_name(low):
        return False
    return any(
        k in low for k in ("zhanulmicro", "kokoromicro", "vb-audio virtual cable", "cable output")
    )


def _restore_endpoint_unity(raw, comtypes_mod, epv_cls) -> bool:
    """Unmute and restore virtual-mic endpoint master volume to 100% (0.0 dB)."""
    epv = None
    changed = False
    try:
        epv = raw.Activate(
            epv_cls._iid_, comtypes_mod.CLSCTX_ALL, None
        ).QueryInterface(epv_cls)
        if epv.GetMute():
            epv.SetMute(0, None)
            changed = True
        if epv.GetMasterVolumeLevelScalar() < 0.98:
            epv.SetMasterVolumeLevelScalar(1.0, None)
            changed = True
    except Exception:
        pass
    finally:
        epv = None
    return changed


def _restore_capture_sessions_unity(raw, comtypes_mod, mgr_cls, sav_cls) -> bool:
    """Unmute and restore all capture sessions on virtual-mic endpoint to 100%."""
    mgr = enum = ctl = sav = None
    changed = False
    try:
        mgr = raw.Activate(
            mgr_cls._iid_, comtypes_mod.CLSCTX_ALL, None
        ).QueryInterface(mgr_cls)
        enum = mgr.GetSessionEnumerator()
        for i in range(enum.GetCount()):
            ctl = enum.GetSession(i)
            sav = ctl.QueryInterface(sav_cls)
            if sav.GetMute():
                sav.SetMute(0, None)
                changed = True
            if sav.GetMasterVolume() < 0.98:
                sav.SetMasterVolume(1.0, None)
                changed = True
    except Exception:
        pass
    finally:
        mgr = enum = ctl = sav = None
    return changed


def isolate_kokoromicro_sessions() -> int:
    """Unmute virtual-mic endpoints and mute all non-ZhanulVoice sessions on them.

    Guarantees that:
      - ZhanulMicro / KokoroMicro / VB-Cable Render & Capture endpoints are not master-muted
        or left near 0% volume in Windows.
      - ONLY audio from this process enters the virtual microphone (never PC audio, games,
        or friends' voices).
    """
    muted = 0
    with COM_PYCAW_LOCK:
        try:
            import comtypes
            from pycaw.constants import DEVICE_STATE, EDataFlow
            from pycaw.pycaw import (
                AudioUtilities,
                IAudioEndpointVolume,
                IAudioSessionControl2,
                IAudioSessionManager2,
                ISimpleAudioVolume,
            )

            comtypes.CoInitialize()
            devs = cap_devs = d = raw = mgr = enum = ctl = ctl2 = vol = None
            try:
                own_pid = os.getpid()
                devs = AudioUtilities.GetAllDevices(
                    data_flow=EDataFlow.eRender.value,
                    device_state=DEVICE_STATE.ACTIVE.value,
                )
                for d in devs:
                    name = getattr(d, "FriendlyName", "") or ""
                    is_vmic = _is_virtual_mic_render_name(name)
                    raw = getattr(d, "_dev", d)
                    if is_vmic:
                        _restore_endpoint_unity(raw, comtypes, IAudioEndpointVolume)
                    mgr = raw.Activate(
                        IAudioSessionManager2._iid_, comtypes.CLSCTX_ALL, None
                    ).QueryInterface(IAudioSessionManager2)
                    enum = mgr.GetSessionEnumerator()
                    for i in range(enum.GetCount()):
                        ctl = enum.GetSession(i)
                        ctl2 = ctl.QueryInterface(IAudioSessionControl2)
                        pid = int(ctl2.GetProcessId())
                        if pid == own_pid:
                            try:
                                ctl2.SetDuckingPreferences(1)
                            except Exception:
                                pass
                            if is_vmic:
                                vol = ctl.QueryInterface(ISimpleAudioVolume)
                                vol.SetMute(0, None)
                                try:
                                    if vol.GetMasterVolume() < 0.98:
                                        vol.SetMasterVolume(1.0, None)
                                except Exception:
                                    pass
                        elif is_vmic:
                            vol = ctl.QueryInterface(ISimpleAudioVolume)
                            vol.SetMute(1, None)
                            muted += 1
                    mgr = enum = ctl = ctl2 = vol = raw = None

                cap_devs = AudioUtilities.GetAllDevices(
                    data_flow=EDataFlow.eCapture.value,
                    device_state=DEVICE_STATE.ACTIVE.value,
                )
                for d in cap_devs:
                    name = getattr(d, "FriendlyName", "") or ""
                    if not _is_virtual_mic_capture_name(name):
                        continue
                    raw = getattr(d, "_dev", d)
                    _restore_endpoint_unity(raw, comtypes, IAudioEndpointVolume)
                    _restore_capture_sessions_unity(
                        raw, comtypes, IAudioSessionManager2, ISimpleAudioVolume
                    )
                    raw = None
            finally:
                devs = cap_devs = d = raw = mgr = enum = ctl = ctl2 = vol = None
                comtypes.CoUninitialize()
        except Exception:
            pass
    return muted


def _guard_virtual_mic_unity_volume() -> bool:
    """Fast check keeping virtual-mic Render & Capture endpoints/sessions at 100% (0.0 dB).

    Defends against Steam/Squad/Discord WebRTC AGC dragging KokoroMicro Capture down (e.g. -38 dB).
    Strictly runs on low-priority AudioRouterSpkWatch, never inside _mixer_loop().
    """
    fixed = False
    with COM_PYCAW_LOCK:
        try:
            import comtypes
            from pycaw.constants import DEVICE_STATE, EDataFlow
            from pycaw.pycaw import (
                AudioUtilities,
                IAudioEndpointVolume,
                IAudioSessionManager2,
                ISimpleAudioVolume,
            )

            comtypes.CoInitialize()
            col = d = raw = None
            try:
                for flow, matcher in (
                    (EDataFlow.eRender.value, _is_virtual_mic_render_name),
                    (EDataFlow.eCapture.value, _is_virtual_mic_capture_name),
                ):
                    col = AudioUtilities.GetAllDevices(
                        data_flow=flow,
                        device_state=DEVICE_STATE.ACTIVE.value,
                    )
                    for d in col:
                        name = getattr(d, "FriendlyName", "") or ""
                        if not matcher(name):
                            continue
                        raw = getattr(d, "_dev", d)
                        if _restore_endpoint_unity(raw, comtypes, IAudioEndpointVolume):
                            fixed = True
                        if flow == EDataFlow.eCapture.value:
                            if _restore_capture_sessions_unity(
                                raw, comtypes, IAudioSessionManager2, ISimpleAudioVolume
                            ):
                                fixed = True
                        raw = None
                    d = None
                    col = None
            finally:
                col = d = raw = None
                comtypes.CoUninitialize()
        except Exception:
            pass
    return fixed


@dataclass
class AudioDeviceInfo:
    index: int
    name: str
    hostapi_name: str
    max_output_channels: int
    max_input_channels: int
    default_samplerate: float


def _hostapi_priority(api_name: str) -> int:
    low = api_name.lower()
    if "wasapi" in low:
        return 0
    if "directsound" in low:
        return 1
    if "mme" in low:
        return 2
    return 3


_THREAD_PRIORITY_LOWEST = -2
_THREAD_PRIORITY_HIGHEST = 2

_kernel32_prio = None
if os.name == "nt":
    try:
        import ctypes
        import ctypes.wintypes as wt

        _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        _k32.GetCurrentThread.argtypes = []
        _k32.GetCurrentThread.restype = wt.HANDLE
        _k32.SetThreadPriority.argtypes = [wt.HANDLE, ctypes.c_int]
        _k32.SetThreadPriority.restype = wt.BOOL
        _kernel32_prio = _k32
    except Exception:
        _kernel32_prio = None


def _set_current_thread_priority(priority: int) -> bool:
    """Set Win32 scheduling priority for the current thread (no-op off Windows)."""
    if os.name != "nt" or _kernel32_prio is None:
        return False
    try:
        return bool(
            _kernel32_prio.SetThreadPriority(
                _kernel32_prio.GetCurrentThread(), int(priority)
            )
        )
    except Exception:
        return False


_avrt_dll = None
if os.name == "nt":
    try:
        import ctypes
        import ctypes.wintypes as wt

        _av = ctypes.WinDLL("avrt", use_last_error=True)
        _av.AvSetMmThreadCharacteristicsW.argtypes = [wt.LPCWSTR, ctypes.POINTER(wt.DWORD)]
        _av.AvSetMmThreadCharacteristicsW.restype = wt.HANDLE
        _av.AvSetMmThreadPriority.argtypes = [wt.HANDLE, ctypes.c_int]
        _av.AvSetMmThreadPriority.restype = wt.BOOL
        _av.AvRevertMmThreadCharacteristics.argtypes = [wt.HANDLE]
        _av.AvRevertMmThreadCharacteristics.restype = wt.BOOL
        _avrt_dll = _av
    except Exception:
        _avrt_dll = None


def _enter_mmcss_pro_audio() -> Optional[int]:
    """Register current thread with Windows MMCSS 'Pro Audio' at AVRT_PRIORITY_CRITICAL (prio 18)."""
    if os.name != "nt" or _avrt_dll is None:
        return None
    try:
        import ctypes
        import ctypes.wintypes as wt

        task_idx = wt.DWORD(0)
        handle = _avrt_dll.AvSetMmThreadCharacteristicsW("Pro Audio", ctypes.byref(task_idx))
        if not handle:
            return None
        try:
            _avrt_dll.AvSetMmThreadPriority(handle, 2)  # AVRT_PRIORITY_CRITICAL
        except Exception:
            pass
        return int(handle)
    except Exception:
        return None


def _leave_mmcss_pro_audio(handle: Optional[int]) -> None:
    """Revert Windows MMCSS registration cleanly on thread exit."""
    if not handle or os.name != "nt" or _avrt_dll is None:
        return
    try:
        import ctypes.wintypes as wt

        _avrt_dll.AvRevertMmThreadCharacteristics(wt.HANDLE(handle))
    except Exception:
        pass


def _get_windows_default_speaker_info() -> Tuple[str, str]:
    """Read current Windows default playback endpoint (id, friendly_name) under COM_PYCAW_LOCK."""
    with COM_PYCAW_LOCK:
        try:
            import comtypes
            from pycaw.pycaw import AudioUtilities

            comtypes.CoInitialize()
            spk = None
            try:
                spk = AudioUtilities.GetSpeakers()
                spk_id = str(getattr(spk, "id", "") or "")
                spk_name = str(getattr(spk, "FriendlyName", "") or "")
                return spk_id, spk_name
            finally:
                spk = None
                comtypes.CoUninitialize()
        except Exception:
            return "", ""


_DEFAULT_GET_SPK_INFO = _get_windows_default_speaker_info


def _create_policy_config(comtypes_mod):
    """Create Windows IPolicyConfig client to restore default capture endpoint cleanly."""
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown
    from ctypes.wintypes import DWORD, LPCWSTR

    class _IPolicyConfig(IUnknown):
        _iid_ = GUID("{F8679F50-850A-41CF-9C72-430F290290C8}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetMixFormat", (["in"], LPCWSTR, "pwstrDeviceId"), (["out"], ctypes.POINTER(ctypes.c_void_p), "ppFormat")),
            COMMETHOD([], HRESULT, "GetDeviceFormat", (["in"], LPCWSTR, "pwstrDeviceId"), (["in"], ctypes.c_int, "bDefault"), (["out"], ctypes.POINTER(ctypes.c_void_p), "ppFormat")),
            COMMETHOD([], HRESULT, "ResetDeviceFormat", (["in"], LPCWSTR, "pwstrDeviceId")),
            COMMETHOD([], HRESULT, "SetDeviceFormat", (["in"], LPCWSTR, "pwstrDeviceId"), (["in"], ctypes.c_void_p, "pEndpointFormat"), (["in"], ctypes.c_void_p, "pMixFormat")),
            COMMETHOD([], HRESULT, "GetProcessingPeriod", (["in"], LPCWSTR, "pwstrDeviceId"), (["in"], ctypes.c_int, "bDefault"), (["out"], ctypes.POINTER(ctypes.c_longlong), "pmftDefault"), (["out"], ctypes.POINTER(ctypes.c_longlong), "pmftMinimum")),
            COMMETHOD([], HRESULT, "SetProcessingPeriod", (["in"], LPCWSTR, "pwstrDeviceId"), (["in"], ctypes.POINTER(ctypes.c_longlong), "pmftPeriod")),
            COMMETHOD([], HRESULT, "GetShareMode", (["in"], LPCWSTR, "pwstrDeviceId"), (["out"], ctypes.c_void_p, "pMode")),
            COMMETHOD([], HRESULT, "SetShareMode", (["in"], LPCWSTR, "pwstrDeviceId"), (["in"], ctypes.c_void_p, "pMode")),
            COMMETHOD([], HRESULT, "GetPropertyValue", (["in"], LPCWSTR, "pwstrDeviceId"), (["in"], ctypes.c_void_p, "key"), (["out"], ctypes.c_void_p, "pv")),
            COMMETHOD([], HRESULT, "SetPropertyValue", (["in"], LPCWSTR, "pwstrDeviceId"), (["in"], ctypes.c_void_p, "key"), (["in"], ctypes.c_void_p, "pv")),
            COMMETHOD([], HRESULT, "SetDefaultEndpoint", (["in"], LPCWSTR, "pwstrDeviceId"), (["in"], DWORD, "role")),
            COMMETHOD([], HRESULT, "SetEndpointVisibility", (["in"], LPCWSTR, "pwstrDeviceId"), (["in"], ctypes.c_int, "bVisible")),
        ]

    clsid = GUID("{870AF99C-171D-4F9E-AF0D-E63DF40C2BC9}")
    return comtypes_mod.CoCreateInstance(clsid, _IPolicyConfig, comtypes_mod.CLSCTX_ALL)


def ensure_virtual_mic_default_capture() -> Tuple[bool, str]:
    """Ensure ZhanulMicro/KokoroMicro is Windows Default Capture (Console + Communications).

    Returns (ok, friendly_name). Safely skips Hi-Fi Cable endpoints.
    """
    if os.name != "nt":
        return False, ""
    with COM_PYCAW_LOCK:
        try:
            import comtypes
            from pycaw.constants import CLSID_MMDeviceEnumerator, DEVICE_STATE, EDataFlow, ERole
            from pycaw.pycaw import AudioUtilities, IMMDeviceEnumerator

            comtypes.CoInitialize()
            enum_dev = pc = d_con = d_com = col = d = None
            try:
                enum_dev = comtypes.CoCreateInstance(
                    CLSID_MMDeviceEnumerator,
                    IMMDeviceEnumerator,
                    comtypes.CLSCTX_INPROC_SERVER,
                )
                vmic_id = ""
                vmic_name = ""
                col = AudioUtilities.GetAllDevices(
                    data_flow=EDataFlow.eCapture.value,
                    device_state=DEVICE_STATE.ACTIVE.value,
                )
                for d in col:
                    nm = str(getattr(d, "FriendlyName", "") or "")
                    if _is_virtual_mic_capture_name(nm):
                        vmic_id = str(getattr(d, "id", "") or "")
                        vmic_name = nm
                        break
                if not vmic_id:
                    return False, ""
                con_id = com_id = ""
                try:
                    d_con = enum_dev.GetDefaultAudioEndpoint(EDataFlow.eCapture.value, ERole.eConsole.value)
                    con_id = str(d_con.GetId() or "")
                except Exception:
                    pass
                try:
                    d_com = enum_dev.GetDefaultAudioEndpoint(EDataFlow.eCapture.value, ERole.eCommunications.value)
                    com_id = str(d_com.GetId() or "")
                except Exception:
                    pass
                if con_id == vmic_id and com_id == vmic_id:
                    return True, vmic_name
                pc = _create_policy_config(comtypes)
                for role in (0, 1, 2):
                    pc.SetDefaultEndpoint(vmic_id, role)
                return True, vmic_name
            finally:
                d = col = d_com = d_con = pc = enum_dev = None
                comtypes.CoUninitialize()
        except Exception as exc:
            print(f"[AudioRouter] ensure_virtual_mic_default_capture error: {exc}")
            return False, ""


class _PersistentComAudioWatcher:
    """Single-thread persistent COM watcher (~0.56ms unity guard + ~1.6ms speaker ID check).

    Avoids calling CoInitialize() + GetAllDevices() every 2s (which burned ~200ms/tick / 10% CPU
    and contended on COM_PYCAW_LOCK with App Loopback window scanning).
    """

    def __init__(self) -> None:
        self._ready: bool = False
        self._comtypes = None
        self._enum_dev = None
        self._EDataFlow = None
        self._ERole = None
        self._DEVICE_STATE = None
        self._IAudioEndpointVolume = None
        self._IAudioSessionManager2 = None
        self._IAudioSessionControl2 = None
        self._ISimpleAudioVolume = None
        self._AudioUtilities = None
        self._last_spk_id: str = ""
        self._last_spk_name: str = ""
        self._vmic_render_epvs: List[object] = []
        self._vmic_render_mgrs: List[object] = []
        self._vmic_cap_epvs: List[object] = []
        self._vmic_cap_mgrs: List[object] = []
        self._vmic_cap_id: str = ""
        self._vmic_cap_name: str = ""
        self._vmic_cache_valid: bool = False
        self._policy_config = None
        self._last_render_topo: Tuple[str, ...] = ()
        self._last_cap_con_id: str = ""
        self._last_cap_com_id: str = ""
        self._last_enforce_err_ts: float = 0.0

    def open(self) -> bool:
        if os.name != "nt":
            return False
        if self._ready:
            return True
        try:
            import comtypes
            from pycaw.constants import (
                CLSID_MMDeviceEnumerator,
                DEVICE_STATE,
                EDataFlow,
                ERole,
            )
            from pycaw.pycaw import (
                AudioUtilities,
                IAudioEndpointVolume,
                IAudioSessionControl2,
                IAudioSessionManager2,
                IMMDeviceEnumerator,
                ISimpleAudioVolume,
            )

            comtypes.CoInitialize()
            self._comtypes = comtypes
            self._enum_dev = comtypes.CoCreateInstance(
                CLSID_MMDeviceEnumerator,
                IMMDeviceEnumerator,
                comtypes.CLSCTX_INPROC_SERVER,
            )
            self._EDataFlow = EDataFlow
            self._ERole = ERole
            self._DEVICE_STATE = DEVICE_STATE
            self._IAudioEndpointVolume = IAudioEndpointVolume
            self._IAudioSessionManager2 = IAudioSessionManager2
            self._IAudioSessionControl2 = IAudioSessionControl2
            self._ISimpleAudioVolume = ISimpleAudioVolume
            self._AudioUtilities = AudioUtilities
            try:
                self._policy_config = _create_policy_config(comtypes)
            except Exception:
                self._policy_config = None
            self._ready = True
            return True
        except Exception:
            self.close()
            return False

    def invalidate_vmic_cache(self) -> None:
        self._vmic_render_epvs.clear()
        self._vmic_render_mgrs.clear()
        self._vmic_cap_epvs.clear()
        self._vmic_cap_mgrs.clear()
        self._vmic_cap_id = ""
        self._vmic_cap_name = ""
        self._vmic_cache_valid = False

    def close(self) -> None:
        self.invalidate_vmic_cache()
        self._policy_config = None
        self._enum_dev = None
        if self._comtypes is not None:
            try:
                self._comtypes.CoUninitialize()
            except Exception:
                pass
        self._comtypes = None
        self._ready = False

    def poll_default_speaker(self) -> Tuple[str, str]:
        if not self._ready or self._enum_dev is None:
            return "", ""
        ep = wrapped = None
        try:
            ep = self._enum_dev.GetDefaultAudioEndpoint(
                self._EDataFlow.eRender.value,
                self._ERole.eConsole.value,
            )
            spk_id = str(ep.GetId() or "")
            if spk_id and spk_id == self._last_spk_id:
                return spk_id, self._last_spk_name
            wrapped = self._AudioUtilities.CreateDevice(ep)
            spk_name = str(getattr(wrapped, "FriendlyName", "") or "")
            self._last_spk_id = spk_id
            self._last_spk_name = spk_name
            return spk_id, spk_name
        except Exception:
            return "", ""
        finally:
            wrapped = ep = None

    def refresh_vmic_cache(self) -> None:
        if not self._ready:
            return
        self.invalidate_vmic_cache()
        comtypes_mod = self._comtypes
        col = d = raw = epv = mgr = None
        with COM_PYCAW_LOCK:
            try:
                for flow, matcher, epv_list, mgr_list in (
                    (
                        self._EDataFlow.eRender.value,
                        _is_virtual_mic_render_name,
                        self._vmic_render_epvs,
                        self._vmic_render_mgrs,
                    ),
                    (
                        self._EDataFlow.eCapture.value,
                        _is_virtual_mic_capture_name,
                        self._vmic_cap_epvs,
                        self._vmic_cap_mgrs,
                    ),
                ):
                    col = self._AudioUtilities.GetAllDevices(
                        data_flow=flow,
                        device_state=self._DEVICE_STATE.ACTIVE.value,
                    )
                    for d in col:
                        name = getattr(d, "FriendlyName", "") or ""
                        if not matcher(name):
                            continue
                        if flow == self._EDataFlow.eCapture.value and not self._vmic_cap_id:
                            self._vmic_cap_id = str(getattr(d, "id", "") or "")
                            self._vmic_cap_name = str(name)
                        raw = getattr(d, "_dev", d)
                        try:
                            epv = raw.Activate(
                                self._IAudioEndpointVolume._iid_,
                                comtypes_mod.CLSCTX_ALL,
                                None,
                            ).QueryInterface(self._IAudioEndpointVolume)
                            epv_list.append(epv)
                        except Exception:
                            pass
                        try:
                            mgr = raw.Activate(
                                self._IAudioSessionManager2._iid_,
                                comtypes_mod.CLSCTX_ALL,
                                None,
                            ).QueryInterface(self._IAudioSessionManager2)
                            mgr_list.append(mgr)
                        except Exception:
                            pass
                        epv = mgr = raw = None
                    d = col = None
                self._vmic_cache_valid = True
            except Exception:
                self.invalidate_vmic_cache()
            finally:
                col = d = raw = epv = mgr = None

    def guard_and_isolate_fast(self, own_pid: int) -> bool:
        """Check cached virtual-mic endpoints & sessions without COM_PYCAW_LOCK (~0.56ms)."""
        if not self._ready:
            return False
        if not self._vmic_cache_valid:
            self.refresh_vmic_cache()
            if not self._vmic_cache_valid:
                return False
        fixed = False
        se = ctl = ctl2 = sav = None
        try:
            for epv in (*self._vmic_render_epvs, *self._vmic_cap_epvs):
                if epv.GetMute():
                    epv.SetMute(0, None)
                    fixed = True
                if epv.GetMasterVolumeLevelScalar() < 0.98:
                    epv.SetMasterVolumeLevelScalar(1.0, None)
                    fixed = True
            for mgr in self._vmic_cap_mgrs:
                se = mgr.GetSessionEnumerator()
                for i in range(se.GetCount()):
                    ctl = se.GetSession(i)
                    sav = ctl.QueryInterface(self._ISimpleAudioVolume)
                    if sav.GetMute():
                        sav.SetMute(0, None)
                        fixed = True
                    if sav.GetMasterVolume() < 0.98:
                        sav.SetMasterVolume(1.0, None)
                        fixed = True
                    sav = ctl = None
                se = None
            for mgr in self._vmic_render_mgrs:
                se = mgr.GetSessionEnumerator()
                for i in range(se.GetCount()):
                    ctl = se.GetSession(i)
                    ctl2 = ctl.QueryInterface(self._IAudioSessionControl2)
                    pid = int(ctl2.GetProcessId() or 0)
                    sav = ctl.QueryInterface(self._ISimpleAudioVolume)
                    if pid == own_pid:
                        if sav.GetMute():
                            sav.SetMute(0, None)
                            fixed = True
                        if sav.GetMasterVolume() < 0.99:
                            sav.SetMasterVolume(1.0, None)
                            fixed = True
                    elif pid != 0 and not sav.GetMute():
                        sav.SetMute(1, None)
                        fixed = True
                    sav = ctl2 = ctl = None
                se = None
            return fixed
        except Exception:
            self.invalidate_vmic_cache()
            return False
        finally:
            se = ctl = ctl2 = sav = None

    def poll_render_topology_changed(self) -> bool:
        """Detect connected/disconnected active playback endpoints (<0.4ms, no PropertyStore)."""
        if not self._ready or self._enum_dev is None:
            return False
        col = ep = None
        try:
            col = self._enum_dev.EnumAudioEndpoints(
                self._EDataFlow.eRender.value,
                self._DEVICE_STATE.ACTIVE.value,
            )
            cnt = int(col.GetCount())
            ids = []
            for i in range(cnt):
                ep = col.Item(i)
                eid = str(ep.GetId() or "")
                if eid:
                    ids.append(eid)
                ep = None
            cur = tuple(sorted(ids))
            if not self._last_render_topo:
                self._last_render_topo = cur
                return False
            if cur != self._last_render_topo:
                self._last_render_topo = cur
                return True
            return False
        except Exception:
            return False
        finally:
            ep = col = None

    def poll_and_enforce_default_capture(self, enforce: bool = True) -> bool:
        """Detect default capture hijack and restore ZhanulMicro/KokoroMicro via IPolicyConfig."""
        if not self._ready or self._enum_dev is None:
            return False
        d_con = d_com = None
        try:
            con_id = com_id = ""
            try:
                d_con = self._enum_dev.GetDefaultAudioEndpoint(
                    self._EDataFlow.eCapture.value, self._ERole.eConsole.value
                )
                con_id = str(d_con.GetId() or "")
            except Exception:
                pass
            try:
                d_com = self._enum_dev.GetDefaultAudioEndpoint(
                    self._EDataFlow.eCapture.value, self._ERole.eCommunications.value
                )
                com_id = str(d_com.GetId() or "")
            except Exception:
                pass
            changed = (
                bool(self._last_cap_con_id or self._last_cap_com_id)
                and (con_id != self._last_cap_con_id or com_id != self._last_cap_com_id)
            )
            self._last_cap_con_id = con_id
            self._last_cap_com_id = com_id
            if (
                enforce
                and self._vmic_cap_id
                and (con_id != self._vmic_cap_id or com_id != self._vmic_cap_id)
                and (time.monotonic() - self._last_enforce_err_ts) >= 30.0
            ):
                try:
                    if self._policy_config is None:
                        self._policy_config = _create_policy_config(self._comtypes)
                    for role in (0, 1, 2):
                        self._policy_config.SetDefaultEndpoint(self._vmic_cap_id, role)
                    self._last_cap_con_id = self._vmic_cap_id
                    self._last_cap_com_id = self._vmic_cap_id
                    return True
                except Exception as exc:
                    self._last_enforce_err_ts = time.monotonic()
                    print(f"[AudioRouter] Auto-restore default capture failed: {exc}")
            return changed
        except Exception:
            return False
        finally:
            d_com = d_con = None


def get_windows_default_capture_names() -> Tuple[str, str]:
    """Read current Windows default capture endpoint names (console, communications)."""
    with COM_PYCAW_LOCK:
        try:
            import comtypes
            from pycaw.pycaw import AudioUtilities

            comtypes.CoInitialize()
            enum = d_con = d_com = w_con = w_com = None
            try:
                enum = AudioUtilities.GetDeviceEnumerator()
                console_name = ""
                comm_name = ""
                try:
                    d_con = enum.GetDefaultAudioEndpoint(1, 0)
                    w_con = AudioUtilities.CreateDevice(d_con)
                    console_name = str(getattr(w_con, "FriendlyName", "") or "")
                except Exception:
                    pass
                try:
                    d_com = enum.GetDefaultAudioEndpoint(1, 2)
                    w_com = AudioUtilities.CreateDevice(d_com)
                    comm_name = str(getattr(w_com, "FriendlyName", "") or "")
                except Exception:
                    pass
                return console_name, comm_name
            finally:
                enum = d_con = d_com = w_con = w_com = None
                comtypes.CoUninitialize()
        except Exception:
            return "", ""


def _open_output_stream(
    device_idx: int,
    samplerate: int,
    channels: int,
    *,
    latency: float = 0.06,
    blocksize: Optional[int] = None,
) -> sd.OutputStream:
    """Open a float32 OutputStream with explicit buffering latency and safe PortAudio fallbacks."""
    blk = int(blocksize) if blocksize is not None else 0
    try:
        return sd.OutputStream(
            samplerate=samplerate,
            device=device_idx,
            channels=channels,
            dtype="float32",
            blocksize=blk,
            latency=latency,
        )
    except (sd.PortAudioError, ValueError):
        try:
            return sd.OutputStream(
                samplerate=samplerate,
                device=device_idx,
                channels=channels,
                dtype="float32",
                blocksize=0,
                latency=latency,
            )
        except (sd.PortAudioError, ValueError):
            return sd.OutputStream(
                samplerate=samplerate,
                device=device_idx,
                channels=channels,
                dtype="float32",
                blocksize=0,
            )


_PA_REFRESH_GEN: int = 0
_VMIC_PROBE_LOCK = threading.Lock()
_VMIC_PROBE_CACHE: dict[Tuple[int, str], int] = {}


def refresh_audio_devices() -> None:
    """Re-initialize PortAudio so newly installed/renamed devices appear without restarting."""
    global _PA_REFRESH_GEN
    try:
        sd._terminate()
        sd._initialize()
    except Exception:
        pass
    with _VMIC_PROBE_LOCK:
        _PA_REFRESH_GEN += 1
        _VMIC_PROBE_CACHE.clear()


def _find_same_name_wasapi_outputs(target_name: str) -> List[AudioDeviceInfo]:
    """Return all WASAPI output endpoints sharing the exact same friendly name."""
    if not target_name:
        return []
    key = target_name.strip().lower()
    matches: List[AudioDeviceInfo] = []
    try:
        devices = sd.query_devices()
        hostapis = sd.query_hostapis()
        for idx, dev in enumerate(devices):
            if int(dev.get("max_output_channels", 0)) <= 0:
                continue
            api_idx = int(dev.get("hostapi", -1))
            if api_idx < 0 or api_idx >= len(hostapis):
                continue
            api_name = str(hostapis[api_idx].get("name", ""))
            if "wasapi" not in api_name.lower():
                continue
            name = str(dev.get("name", ""))
            if name.strip().lower() == key:
                matches.append(
                    AudioDeviceInfo(
                        index=idx,
                        name=name,
                        hostapi_name=api_name,
                        max_output_channels=int(dev["max_output_channels"]),
                        max_input_channels=int(dev["max_input_channels"]),
                        default_samplerate=float(dev["default_samplerate"]),
                    )
                )
    except Exception:
        return []
    return matches


def _find_virtual_mic_capture_index() -> Optional[int]:
    try:
        inputs = list_input_devices()
        for pattern in ("zhanulmicro", "kokoromicro", "cable output", "vb-audio virtual cable"):
            for d in inputs:
                if _is_hifi_cable_name(d.name):
                    continue
                if pattern in d.name.lower() and "wasapi" in d.hostapi_name.lower():
                    return d.index
        for pattern in ("zhanulmicro", "kokoromicro", "cable output", "vb-audio virtual cable"):
            for d in inputs:
                if _is_hifi_cable_name(d.name):
                    continue
                if pattern in d.name.lower():
                    return d.index
    except Exception:
        pass
    return None


def _probe_virtual_mic_candidates(
    candidates: List[AudioDeviceInfo], capture_idx: Optional[int]
) -> Optional[AudioDeviceInfo]:
    """Disambiguate duplicate same-name WASAPI virtual-mic render pins via inaudible 19.5 kHz pilot."""
    if not candidates:
        return None
    if len(candidates) == 1 or capture_idx is None:
        return candidates[0]

    cache_key = (_PA_REFRESH_GEN, candidates[0].name.strip().lower())
    with _VMIC_PROBE_LOCK:
        cached_idx = _VMIC_PROBE_CACHE.get(cache_key)
    if cached_idx is not None:
        for cand in candidates:
            if cand.index == cached_idx:
                return cand

    # Ensure virtual mic endpoints/sessions are unmuted before testing pilot routing
    isolate_kokoromicro_sessions()

    sr = MIXER_SR
    dur = 0.12
    n_samples = int(sr * dur)
    t = np.linspace(0.0, dur, n_samples, endpoint=False, dtype=np.float32)
    env = np.hanning(n_samples).astype(np.float32)
    pilot = (0.06 * np.sin(2.0 * np.pi * 19500.0 * t) * env).astype(np.float32)
    stereo_pilot = np.column_stack([pilot, pilot])

    best_cand: Optional[AudioDeviceInfo] = None
    best_energy = 0.0
    for cand in candidates:
        rec_parts: List[np.ndarray] = []

        def _cb(indata, frames, ti, status):
            rec_parts.append(indata.copy())

        try:
            cand_sr = int(cand.default_samplerate) or sr
            cand_ch = min(2, max(1, cand.max_output_channels))
            tx = stereo_pilot if cand_ch == 2 else pilot.reshape(-1, 1)
            if cand_sr != sr:
                tx_mono = _resample_mono(pilot, sr, cand_sr)
                tx = _to_channels(tx_mono, cand_ch)
            with sd.InputStream(
                device=capture_idx,
                samplerate=sr,
                channels=2,
                dtype="float32",
                callback=_cb,
            ):
                with sd.OutputStream(
                    device=cand.index,
                    samplerate=cand_sr,
                    channels=cand_ch,
                    dtype="float32",
                    latency=0.04,
                    blocksize=0,
                ) as ost:
                    ost.write(np.ascontiguousarray(tx, dtype=np.float32))
                time.sleep(0.06)
            if rec_parts:
                arr = np.concatenate(rec_parts, axis=0)
                mono = np.mean(arr, axis=1)
                if mono.size >= 512:
                    spec = np.abs(np.fft.rfft(mono)) / float(mono.size)
                    freqs = np.fft.rfftfreq(mono.size, d=1.0 / float(sr))
                    band = (freqs >= 19000.0) & (freqs <= 20000.0)
                    energy = float(np.max(spec[band])) if np.any(band) else 0.0
                    if energy > best_energy:
                        best_energy = energy
                        best_cand = cand
        except Exception:
            continue

    if best_cand is not None and best_energy > 1e-4:
        with _VMIC_PROBE_LOCK:
            _VMIC_PROBE_CACHE[cache_key] = best_cand.index
        return best_cand

    # Probe was inconclusive (e.g. heavy load or transient capture failure): pick the first
    # candidate that actually opens without PortAudioError, and do NOT cache the fallback.
    for cand in candidates:
        try:
            cand_sr = int(cand.default_samplerate) or sr
            cand_ch = min(2, max(1, cand.max_output_channels))
            with sd.OutputStream(
                device=cand.index,
                samplerate=cand_sr,
                channels=cand_ch,
                dtype="float32",
                latency=0.04,
                blocksize=0,
            ):
                return cand
        except Exception:
            continue
    return candidates[0]


def list_output_devices() -> List[AudioDeviceInfo]:
    """Return deduplicated output devices preferring WASAPI -> DirectSound -> MME."""
    devices = sd.query_devices()
    hostapis = sd.query_hostapis()
    by_name: dict[str, AudioDeviceInfo] = {}

    for idx, dev in enumerate(devices):
        if dev["max_output_channels"] <= 0:
            continue
        api_name = hostapis[dev["hostapi"]]["name"]
        if "wdm-ks" in api_name.lower():
            continue
        dev_name_low = dev["name"].strip().lower()
        if any(
            skip in dev_name_low
            for skip in (
                "первичный звуковой драйвер",
                "primary sound driver",
                "переназначение звуковых",
                "microsoft sound mapper",
            )
        ):
            continue
        info = AudioDeviceInfo(
            index=idx,
            name=dev["name"],
            hostapi_name=api_name,
            max_output_channels=int(dev["max_output_channels"]),
            max_input_channels=int(dev["max_input_channels"]),
            default_samplerate=float(dev["default_samplerate"]),
        )
        key = info.name.strip().lower()
        existing = by_name.get(key)
        if existing is None or _hostapi_priority(info.hostapi_name) < _hostapi_priority(
            existing.hostapi_name
        ):
            by_name[key] = info

    result = sorted(
        by_name.values(),
        key=lambda d: (_hostapi_priority(d.hostapi_name), d.name.lower()),
    )
    deduped: List[AudioDeviceInfo] = []
    for d in result:
        is_mme_trunc = any(
            existing.name.lower().startswith(d.name.lower())
            and len(existing.name) > len(d.name)
            for existing in deduped
        )
        if not is_mme_trunc:
            deduped.append(d)
    return deduped


def list_input_devices() -> List[AudioDeviceInfo]:
    """Return input (microphone) devices preferring WASAPI full names."""
    devices = sd.query_devices()
    hostapis = sd.query_hostapis()
    out: List[AudioDeviceInfo] = []
    for idx, dev in enumerate(devices):
        if dev["max_input_channels"] <= 0:
            continue
        api_name = hostapis[dev["hostapi"]]["name"]
        if "wdm-ks" in api_name.lower():
            continue
        out.append(
            AudioDeviceInfo(
                index=idx,
                name=dev["name"],
                hostapi_name=api_name,
                max_output_channels=int(dev["max_output_channels"]),
                max_input_channels=int(dev["max_input_channels"]),
                default_samplerate=float(dev["default_samplerate"]),
            )
        )
    out.sort(key=lambda d: (_hostapi_priority(d.hostapi_name), d.name.lower()))
    return out


def detect_virtual_mic_status() -> Tuple[bool, Optional[AudioDeviceInfo], Optional[str]]:
    outputs = list_output_devices()
    inputs = list_input_devices()

    playback_target: Optional[AudioDeviceInfo] = None
    for pattern in ("zhanulmicro", "kokoromicro", "cable input", "vb-audio virtual cable"):
        for d in outputs:
            if _is_hifi_cable_name(d.name):
                continue
            if pattern in d.name.lower():
                playback_target = d
                break
        if playback_target:
            break

    capture_name: Optional[str] = None
    for pattern in ("zhanulmicro", "kokoromicro", "cable output", "vb-audio virtual cable"):
        for d in inputs:
            if _is_hifi_cable_name(d.name):
                continue
            if pattern in d.name.lower():
                capture_name = d.name
                break
        if capture_name:
            break

    return (playback_target is not None and capture_name is not None), playback_target, capture_name


def find_device_by_name(
    name: str, outputs: Optional[List[AudioDeviceInfo]] = None
) -> Optional[AudioDeviceInfo]:
    if not name:
        return None
    devs = outputs if outputs is not None else list_output_devices()
    target = name.strip().lower()
    for d in devs:
        if d.name.strip().lower() == target:
            return d
    for d in devs:
        if target in d.name.strip().lower():
            return d
    return None


def _resample_mono(audio: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    buf = np.asarray(audio, dtype=np.float32)
    if buf.size == 0 or src_sr == dst_sr:
        return buf
    if _soxr is not None:
        return np.asarray(
            _soxr.resample(buf, int(src_sr), int(dst_sr), quality="HQ"),
            dtype=np.float32,
        )
    from scipy.signal import resample_poly

    g = math.gcd(int(src_sr), int(dst_sr))
    return resample_poly(buf, int(dst_sr) // g, int(src_sr) // g).astype(
        np.float32, copy=False
    )


class _ContinuousResampler:
    """Click-free, drift-free streaming linear resampler carrying phase & edge sample across blocks."""

    def __init__(self, src_sr: int, dst_sr: int):
        self.src_sr = int(src_sr)
        self.dst_sr = int(dst_sr)
        self.step = float(self.src_sr) / float(self.dst_sr)
        self.phase: float = 0.0
        self.prev: float = 0.0
        self.initialized: bool = False
        self._ext_buf: np.ndarray = np.empty(0, dtype=np.float32)
        self._arange_buf: np.ndarray = np.empty(0, dtype=np.float64)

    def process(self, block: np.ndarray) -> np.ndarray:
        if self.src_sr == self.dst_sr or block.size == 0:
            return block
        bsize = block.size
        if not self.initialized:
            self.prev = float(block[0])
            self.phase = 0.0
            self.initialized = True
        need_ext = bsize + 1
        if self._ext_buf.size < need_ext:
            self._ext_buf = np.empty(need_ext, dtype=np.float32)
        ext = self._ext_buf[:need_ext]
        ext[0] = self.prev
        ext[1:] = block
        n = float(bsize)
        if self.phase >= n:
            self.phase -= n
            self.prev = float(block[-1])
            return np.zeros(0, dtype=np.float32)
        count = int(math.floor((n - self.phase - 1e-12) / self.step)) + 1
        if self._arange_buf.size < count:
            self._arange_buf = np.arange(max(count, 1024), dtype=np.float64)
        pos = self.phase + self._arange_buf[:count] * self.step
        i0 = pos.astype(np.int32)
        frac = (pos - i0).astype(np.float32)
        b0 = ext[i0]
        out = b0 + frac * (ext[i0 + 1] - b0)
        self.phase = float(pos[-1] + self.step - n)
        self.prev = float(block[-1])
        return out


def _put_drop_oldest(q: "queue.Queue", item) -> None:
    try:
        q.put_nowait(item)
    except queue.Full:
        try:
            q.get_nowait()
        except queue.Empty:
            pass
        try:
            q.put_nowait(item)
        except queue.Full:
            pass


def _to_channels(mono: np.ndarray, channels: int) -> np.ndarray:
    if channels <= 1:
        return mono.reshape(-1, 1)
    return np.repeat(mono.reshape(-1, 1), channels, axis=1)


def _soft_limit(x: np.ndarray, threshold: float = 0.85, ceiling: float = 0.98) -> np.ndarray:
    """Smooth broadcast-style soft limiter so 200-300% volume boost sounds loud without harsh clipping."""
    return soft_limit(x, threshold=threshold, ceiling=ceiling)


class AudioRouter:
    """Real-time 2-channel audio mixer (Kokoro TTS voice + background beat/audio).

    Mixes synthesized speech and an optional attached audio file (WAV/MP3/OGG/FLAC)
    simultaneously into KokoroMicro (virtual cable) and optional headphone monitor.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._voice_queue: Deque[Tuple[np.ndarray, threading.Event]] = deque()
        self._active_voice: Optional[np.ndarray] = None
        self._active_voice_pos: int = 0
        self._active_voice_done: Optional[threading.Event] = None
        self._voice_resampler = None
        self._voice_resampler_sr: int = 0
        self._voice_resampler_lock = threading.Lock()

        # Background / Beat track state
        self._bg_path: str = ""
        self._bg_track: Optional[np.ndarray] = None  # 48 kHz mono float32
        self._bg_pos: int = 0
        self._bg_playing: bool = False
        self._bg_loop: bool = True
        self._bg_volume: float = 0.40
        self._bg_ducking: bool = True
        self._duck_env: float = 1.0

        # Soundboard / SFX channel state (bounded LRU of 48 kHz mono float32 clips)
        self._sfx_cache: "OrderedDict[str, Tuple[float, np.ndarray]]" = OrderedDict()
        self._sfx_cache_max: int = 24
        self._active_sfx: List[Tuple[np.ndarray, int]] = []
        self._sfx_volume: float = 1.0

        # Per-window WASAPI Process Loopback channel (routed to KokoroMicro ONLY — no headphone echo!)
        self._lb_queue: Deque[np.ndarray] = deque()
        self._lb_samples: int = 0
        self._lb_volume: float = 1.0
        self._lb_ducking: bool = True
        self._lb_duck_env: float = 1.0
        self._lb_capturer = None

        # Live mic-output preview (listen to exact KokoroMicro mix in headphones) & FFT spectrum meter
        self._mic_preview: bool = False
        self._meter_enabled: bool = True
        self._meter_snapshot: Tuple[Tuple[float, ...], float, bool] = ((0.0,) * 20, -60.0, False)

        # Output routing settings (updated live!)
        self._mic_device_name: str = ""
        self._mic_volume: float = 1.0
        self._voice_gain_db: float = 0.0
        self._monitor_enabled: bool = True
        self._monitor_device_name: str = ""
        self._monitor_volume: float = 0.85
        self._auto_audio_routing: bool = True
        self._auto_pa_refresh_pending: bool = False
        self._on_devices_changed: Optional[Callable[[], None]] = None
        self._active_mic_out_name: str = ""
        self._active_mon_out_name: str = ""

        self._mixer_thread: Optional[threading.Thread] = None
        self._mixer_running: bool = False
        self._keepalive: bool = False
        self._mic_device_rev: int = 0
        self._mon_device_rev: int = 0
        self._default_spk_id: str = ""
        self._default_spk_name: str = ""
        self._mon_prewarm_until: float = 0.0
        self._spk_watch_stop = threading.Event()
        self._spk_watch_thread: Optional[threading.Thread] = None
        self._need_pa_refresh: bool = False
        self._pa_refresh_cbs: List[Callable[[], None]] = []
        self._shutdown: bool = False

    def prewarm_monitor(self, hold_sec: float = 8.0) -> None:
        """Silently wake Bluetooth monitor headphones before speech arrives."""
        until = time.monotonic() + max(1.0, float(hold_sec))
        with self._lock:
            if until > self._mon_prewarm_until:
                self._mon_prewarm_until = until

    def set_devices_changed_callback(self, cb: Optional[Callable[[], None]]) -> None:
        with self._lock:
            self._on_devices_changed = cb

    def get_active_auto_devices(self) -> Tuple[str, str]:
        with self._lock:
            return self._active_mic_out_name, self._active_mon_out_name

    def start_keepalive(self) -> None:
        """Keep ZhanulMicro Input permanently open & clocked so Discord never loses mic clock (Error 3002)."""
        with self._lock:
            self._keepalive = True
        self._ensure_mixer_started()

    def force_device_refresh(self, on_done: Optional[Callable[[], None]] = None) -> None:
        """Safely schedule PortAudio re-scan & stream reconnect inside _mixer_loop (never crashes live streams)."""
        with self._lock:
            running = self._mixer_running
            if running:
                self._need_pa_refresh = True
                self._mic_device_rev += 1
                self._mon_device_rev += 1
                if on_done is not None:
                    self._pa_refresh_cbs.append(on_done)
        if not running:
            refresh_audio_devices()
            if on_done is not None:
                try:
                    on_done()
                except Exception:
                    pass

    # --- Live parameter controls ---

    def update_settings(
        self,
        mic_device_name: str = "",
        mic_volume: float = 1.0,
        voice_gain_db: float = 0.0,
        monitor_enabled: bool = True,
        monitor_device_name: str = "",
        monitor_volume: float = 0.85,
        bg_volume: float = 0.40,
        bg_loop: bool = True,
        bg_ducking: bool = True,
        sfx_volume: float = 1.0,
        loopback_volume: float = 1.0,
        loopback_ducking: bool = True,
        auto_audio_routing: Optional[bool] = None,
    ) -> None:
        with self._lock:
            if auto_audio_routing is not None:
                auto_on = bool(auto_audio_routing)
                self._auto_audio_routing = auto_on
                if auto_on:
                    mic_device_name = ""
                    monitor_device_name = ""
            if mic_device_name != self._mic_device_name:
                self._mic_device_rev += 1
            if monitor_device_name != self._monitor_device_name:
                self._mon_device_rev += 1
            self._mic_device_name = mic_device_name
            self._mic_volume = float(mic_volume)
            self._voice_gain_db = float(voice_gain_db)
            self._monitor_enabled = bool(monitor_enabled)
            self._monitor_device_name = monitor_device_name
            self._monitor_volume = float(monitor_volume)
            self._bg_volume = float(bg_volume)
            self._bg_loop = bool(bg_loop)
            self._bg_ducking = bool(bg_ducking)
            self._sfx_volume = float(sfx_volume)
            self._lb_volume = float(loopback_volume)
            self._lb_ducking = bool(loopback_ducking)

    # --- Audio file decoding helper ---

    @staticmethod
    def _decode_audio_48k(file_path: str) -> Tuple[str, np.ndarray]:
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"Файл не найден: {path}")
        try:
            data, sr = sf.read(str(path), dtype="float32", always_2d=True)
            mono = np.mean(data, axis=1)
            if sr != MIXER_SR:
                mono = _resample_mono(mono, int(sr), MIXER_SR)
        except Exception:
            import librosa

            mono, _ = librosa.load(str(path), sr=MIXER_SR, mono=True)
            mono = np.asarray(mono, dtype=np.float32)
        peak = float(np.max(np.abs(mono))) if mono.size else 0.0
        if peak > 0.95:
            mono *= 0.95 / peak
        return path.name, mono

    # --- Background / Beat track controls ---

    @property
    def bg_playing(self) -> bool:
        with self._lock:
            return self._bg_playing

    @property
    def bg_path(self) -> str:
        with self._lock:
            return self._bg_path

    def load_bg_audio(self, file_path: str) -> Tuple[str, float]:
        """Load WAV/MP3/OGG/FLAC into RAM resampled to 48 kHz mono. Returns (filename, duration_sec)."""
        name, mono = self._decode_audio_48k(file_path)
        with self._lock:
            self._bg_path = str(Path(file_path))
            self._bg_track = mono
            self._bg_pos = 0
        return name, float(mono.size) / float(MIXER_SR)

    # --- Soundboard / SFX controls ---

    @property
    def sfx_playing(self) -> bool:
        with self._lock:
            return bool(self._active_sfx)

    def _cache_sfx_put(self, key: str, mtime: float, mono: np.ndarray) -> None:
        self._sfx_cache[key] = (mtime, mono)
        self._sfx_cache.move_to_end(key)
        while len(self._sfx_cache) > self._sfx_cache_max:
            self._sfx_cache.popitem(last=False)

    def is_sfx_cached(self, file_path: str) -> bool:
        if not file_path:
            return False
        path = Path(file_path)
        if not path.exists():
            return False
        key = str(path)
        mtime = path.stat().st_mtime
        with self._lock:
            cached = self._sfx_cache.get(key)
            return cached is not None and cached[0] == mtime

    def _get_or_load_sfx(self, file_path: str) -> Tuple[str, np.ndarray]:
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"Файл не найден: {path}")
        key = str(path)
        mtime = path.stat().st_mtime
        with self._lock:
            cached = self._sfx_cache.get(key)
            if cached is not None and cached[0] == mtime:
                self._sfx_cache.move_to_end(key)
                return path.name, cached[1]
        _, mono = self._decode_audio_48k(key)
        with self._lock:
            self._cache_sfx_put(key, mtime, mono)
        return path.name, mono

    def evict_sfx(self, file_path: str) -> None:
        """Remove a deleted/replaced soundboard clip from RAM cache."""
        if not file_path:
            return
        with self._lock:
            self._sfx_cache.pop(str(Path(file_path)), None)

    def preload_sfx(self, file_path: str) -> Tuple[str, float]:
        """Decode and cache a soundboard clip in RAM for instant (<5ms) playback."""
        name, mono = self._get_or_load_sfx(file_path)
        return name, float(mono.size) / float(MIXER_SR)

    def play_sfx(self, file_path: str, overlap: bool = False) -> Tuple[str, float]:
        """Play a soundboard sound immediately into ZhanulMicro + monitor."""
        name, mono = self._get_or_load_sfx(file_path)
        with self._lock:
            if not overlap:
                self._active_sfx.clear()
            if mono.size > 0:
                self._active_sfx.append((mono, 0))
        self._ensure_mixer_started()
        return name, float(mono.size) / float(MIXER_SR)

    def stop_sfx(self) -> None:
        with self._lock:
            self._active_sfx.clear()

    # --- Per-window WASAPI Process Loopback controls ---

    @property
    def loopback_running(self) -> bool:
        cap = self._lb_capturer
        return bool(cap is not None and cap.is_running)

    @property
    def loopback_label(self) -> str:
        cap = self._lb_capturer
        return cap.target_label if cap is not None and cap.is_running else ""

    def _push_loopback_chunk(self, mono_48k: np.ndarray) -> None:
        if mono_48k.size == 0:
            return
        with self._lock:
            self._lb_queue.append(mono_48k)
            self._lb_samples += int(mono_48k.size)
            # Keep latency tightly bounded (~100 ms max) by dropping stale oldest packets
            max_buffered = int(MIXER_SR * 0.12)
            while self._lb_samples > max_buffered and len(self._lb_queue) > 1:
                old = self._lb_queue.popleft()
                self._lb_samples -= int(old.size)

    def start_loopback(self, target_pid: int, label: str = "", on_error=None) -> None:
        """Start capturing a specific Windows window/process tree into KokoroMicro (no headphone echo)."""
        from app.app_loopback import ProcessLoopbackCapturer

        self.stop_loopback()
        cap = ProcessLoopbackCapturer(
            on_audio=self._push_loopback_chunk,
            on_error=on_error,
        )
        cap.start(target_pid, label=label)
        self._lb_capturer = cap
        self._ensure_mixer_started()

    def stop_loopback(self) -> None:
        cap = self._lb_capturer
        self._lb_capturer = None
        if cap is not None:
            try:
                cap.stop()
            except Exception:
                pass
        with self._lock:
            self._lb_queue.clear()
            self._lb_samples = 0

    # --- Live Mic-Output Preview & Real-Time Spectrum Meter ---

    @property
    def mic_preview(self) -> bool:
        with self._lock:
            return self._mic_preview

    def set_mic_preview(self, enabled: bool) -> None:
        """Route the exact final KokoroMicro mix into headphones so the user can audition mic output."""
        with self._lock:
            new_val = bool(enabled)
            if new_val != self._mic_preview:
                self._mic_preview = new_val
                if new_val and not self._monitor_enabled:
                    self._mon_device_rev += 1

    def set_meter_enabled(self, enabled: bool) -> None:
        """Enable or disable 50 Hz FFT spectrum computation (skip when UI/overlay are hidden)."""
        with self._lock:
            val = bool(enabled)
            if val == self._meter_enabled:
                return
            self._meter_enabled = val
            if not val:
                self._meter_snapshot = ((0.0,) * 20, -60.0, False)

    def get_meter_snapshot(self) -> Tuple[Tuple[float, ...], float, bool]:
        """Return (20 normalized FFT bands 0..1, peak_dbfs, has_signal) for the live UI equalizer."""
        return self._meter_snapshot

    def clear_bg_audio(self) -> None:
        with self._lock:
            self._bg_playing = False
            self._bg_track = None
            self._bg_path = ""
            self._bg_pos = 0

    def start_bg(self, restart: bool = True) -> bool:
        with self._lock:
            if self._bg_track is None or self._bg_track.size == 0:
                return False
            if restart:
                self._bg_pos = 0
            self._bg_playing = True
        self._ensure_mixer_started()
        return True

    def stop_bg(self) -> None:
        with self._lock:
            self._bg_playing = False
            self._bg_pos = 0

    # --- Voice channel controls ---

    def stop(self) -> None:
        """Stop ONLY the Kokoro TTS voice channel (keeps background beat running)."""
        with self._voice_resampler_lock:
            self._voice_resampler = None
            self._voice_resampler_sr = 0
        with self._lock:
            if self._active_voice_done is not None:
                self._active_voice_done.set()
            self._active_voice = None
            self._active_voice_pos = 0
            self._active_voice_done = None
            while self._voice_queue:
                _, ev = self._voice_queue.popleft()
                ev.set()

    def stop_all(self) -> None:
        self.stop()
        self.stop_bg()
        self.stop_sfx()
        self.stop_loopback()

    def shutdown(self) -> None:
        self._shutdown = True
        self._spk_watch_stop.set()
        self.stop_all()
        if self._mixer_thread and self._mixer_thread.is_alive():
            self._mixer_thread.join(timeout=1.5)
        if self._spk_watch_thread and self._spk_watch_thread.is_alive():
            self._spk_watch_thread.join(timeout=0.5)

    def push_voice(
        self,
        audio: np.ndarray,
        sample_rate: int,
        mic_device_name: str = "",
        mic_volume: float = 1.0,
        monitor_enabled: bool = True,
        monitor_device_name: str = "",
        monitor_volume: float = 0.85,
        add_tail: bool = False,
    ) -> threading.Event:
        """Non-blocking push of a voice chunk into the gapless mixer. Returns completion Event."""
        done_ev = threading.Event()
        if audio.size == 0:
            done_ev.set()
            return done_ev
        src_sr = int(sample_rate)
        arr = np.asarray(audio, dtype=np.float32)
        if _soxr is not None and src_sr != MIXER_SR:
            with self._voice_resampler_lock:
                if self._voice_resampler is None or self._voice_resampler_sr != src_sr:
                    self._voice_resampler = _soxr.ResampleStream(
                        src_sr, MIXER_SR, 1, dtype="float32", quality="HQ"
                    )
                    self._voice_resampler_sr = src_sr
                if add_tail:
                    padded = np.concatenate(
                        [arr, np.zeros(int(src_sr * 0.05), dtype=np.float32)]
                    )
                    buf = np.asarray(
                        self._voice_resampler.resample_chunk(padded, last=True),
                        dtype=np.float32,
                    )
                    self._voice_resampler = None
                    self._voice_resampler_sr = 0
                else:
                    buf = np.asarray(
                        self._voice_resampler.resample_chunk(arr, last=False),
                        dtype=np.float32,
                    )
        else:
            buf = _resample_mono(arr, src_sr, MIXER_SR)
            if add_tail:
                buf = np.concatenate(
                    [buf, np.zeros(int(MIXER_SR * 0.05), dtype=np.float32)]
                )
        if buf.size == 0:
            done_ev.set()
            return done_ev

        with self._lock:
            mic_changed = mic_device_name != self._mic_device_name
            mon_changed = monitor_device_name != self._monitor_device_name
            self._mic_device_name = mic_device_name
            self._mic_volume = float(mic_volume)
            self._monitor_enabled = bool(monitor_enabled)
            self._monitor_device_name = monitor_device_name
            self._monitor_volume = float(monitor_volume)
            if mic_changed:
                self._mic_device_rev += 1
            if mon_changed:
                self._mon_device_rev += 1
            self._voice_queue.append((buf, done_ev))

        self._ensure_mixer_started()
        return done_ev

    def play(
        self,
        audio: np.ndarray,
        sample_rate: int,
        mic_device_name: str = "",
        mic_volume: float = 1.0,
        monitor_enabled: bool = True,
        monitor_device_name: str = "",
        monitor_volume: float = 0.85,
    ) -> None:
        """Queue a synthesized voice buffer into the live mixer and wait until spoken or stopped."""
        done_ev = self.push_voice(
            audio,
            sample_rate,
            mic_device_name=mic_device_name,
            mic_volume=mic_volume,
            monitor_enabled=monitor_enabled,
            monitor_device_name=monitor_device_name,
            monitor_volume=monitor_volume,
            add_tail=True,
        )
        done_ev.wait()

    # --- Internal real-time mixer loop ---

    def _ensure_spk_watcher_started(self) -> None:
        with self._lock:
            if self._shutdown:
                return
            t = self._spk_watch_thread
            if t is not None and t.is_alive():
                return
            self._spk_watch_stop.clear()
            t = threading.Thread(
                target=self._spk_watch_loop,
                name="AudioRouterSpkWatch",
                daemon=True,
            )
            self._spk_watch_thread = t
            t.start()

    def _spk_watch_loop(self) -> None:
        try:
            from app.cpu_scheduler import get_cpu_scheduler
            get_cpu_scheduler().register_protected_current_thread()
        except Exception:
            pass
        _set_current_thread_priority(_THREAD_PRIORITY_LOWEST)
        own_pid = os.getpid()
        watcher = _PersistentComAudioWatcher()
        watcher_ok = watcher.open()
        tick = 0

        def _notify_ui() -> None:
            with self._lock:
                cb = self._on_devices_changed
            if cb is not None:
                try:
                    cb()
                except Exception:
                    pass

        try:
            while not self._spk_watch_stop.is_set() and not self._shutdown:
                with self._lock:
                    auto_route = self._auto_audio_routing
                    should_poll = (not self._monitor_device_name) and (
                        auto_route or self._monitor_enabled or self._mic_preview
                    )
                    mixer_active = self._mixer_running
                is_real_win = (
                    _get_windows_default_speaker_info is _DEFAULT_GET_SPK_INFO
                ) and watcher_ok
                spk_changed = False
                topo_changed = False
                if should_poll:
                    if not is_real_win:
                        spk_id, spk_name = _get_windows_default_speaker_info()
                    else:
                        spk_id, spk_name = watcher.poll_default_speaker()
                    if spk_id:
                        with self._lock:
                            if not self._default_spk_id:
                                self._default_spk_id = spk_id
                                self._default_spk_name = spk_name
                            elif spk_id != self._default_spk_id:
                                self._default_spk_id = spk_id
                                self._default_spk_name = spk_name
                                self._mon_device_rev += 1
                                spk_changed = True
                if is_real_win and auto_route:
                    topo_changed = watcher.poll_render_topology_changed()
                if spk_changed or topo_changed:
                    if is_real_win:
                        watcher.invalidate_vmic_cache()
                        watcher.refresh_vmic_cache()
                        isolate_kokoromicro_sessions()
                        if topo_changed:
                            with self._lock:
                                self._mon_device_rev += 1
                                self._auto_pa_refresh_pending = True
                        elif self._default_speaker_missing_in_pa():
                            with self._lock:
                                self._auto_pa_refresh_pending = True
                        _notify_ui()
                    elif spk_changed:
                        watcher.invalidate_vmic_cache()
                        isolate_kokoromicro_sessions()
                if mixer_active:
                    if watcher_ok:
                        if tick % 40 == 0:  # refresh cached COM endpoints every ~80s
                            watcher.refresh_vmic_cache()
                        watcher.guard_and_isolate_fast(own_pid)
                        if is_real_win and auto_route:
                            if watcher.poll_and_enforce_default_capture(enforce=True):
                                _notify_ui()
                    else:
                        if tick % 10 == 0:
                            isolate_kokoromicro_sessions()
                        else:
                            _guard_virtual_mic_unity_volume()
                tick += 1
                self._spk_watch_stop.wait(2.0)
        finally:
            watcher.close()

    def _ensure_mixer_started(self) -> None:
        with self._lock:
            if self._shutdown:
                return
            if not self._mixer_running:
                self._mixer_running = True
                self._mixer_thread = threading.Thread(
                    target=self._mixer_loop,
                    name="AudioRouterMixer",
                    daemon=True,
                )
                self._mixer_thread.start()
        self._ensure_spk_watcher_started()

    def _resolve_monitor_device(
        self,
        exclude_name: str = "",
        outputs: Optional[List[AudioDeviceInfo]] = None,
    ) -> Tuple[Optional[int], int, int]:
        devs = outputs if outputs is not None else list_output_devices()
        with self._lock:
            mon_enabled = self._monitor_enabled or self._mic_preview
            mon_name = self._monitor_device_name
            def_spk_name = self._default_spk_name
        if not mon_enabled:
            with self._lock:
                self._active_mon_out_name = ""
            return None, MIXER_SR, 2

        excl = exclude_name.strip().lower()

        def _is_excluded(name: str) -> bool:
            return bool(excl) and name.strip().lower() == excl

        mon_dev = find_device_by_name(mon_name, devs) if mon_name else None
        if mon_dev is not None and _is_excluded(mon_dev.name):
            mon_dev = None

        if mon_dev is None and def_spk_name:
            cand = find_device_by_name(def_spk_name, devs)
            if cand is not None and not _is_excluded(cand.name):
                mon_dev = cand

        mon_idx: Optional[int] = None
        mon_sr = MIXER_SR
        mon_ch = 2
        resolved_name = ""
        if mon_dev is None:
            try:
                def_idx = sd.default.device[1]
                if def_idx is not None and def_idx >= 0:
                    def_info = sd.query_devices(def_idx, "output")
                    def_name = str(def_info.get("name", "") or "")
                    cand = find_device_by_name(def_name, devs)
                    if cand is not None and not _is_excluded(cand.name):
                        mon_dev = cand
                    elif cand is None and not _is_excluded(def_name):
                        mon_idx = int(def_idx)
                        mon_sr = int(def_info["default_samplerate"]) or MIXER_SR
                        mon_ch = min(2, max(1, int(def_info["max_output_channels"])))
                        resolved_name = def_name
            except Exception:
                mon_dev = None

        if mon_dev is None and mon_idx is None:
            for d in devs:
                if not _is_excluded(d.name) and not _is_virtual_mic_render_name(d.name):
                    mon_dev = d
                    break

        if mon_dev is not None and not _is_excluded(mon_dev.name):
            mon_idx = mon_dev.index
            mon_sr = int(mon_dev.default_samplerate) or MIXER_SR
            mon_ch = min(2, max(1, mon_dev.max_output_channels))
            resolved_name = mon_dev.name

        with self._lock:
            self._active_mon_out_name = resolved_name
        return mon_idx, mon_sr, mon_ch

    def _default_speaker_missing_in_pa(
        self, outputs: Optional[List[AudioDeviceInfo]] = None
    ) -> bool:
        """True when following Windows default output and PortAudio does not yet list it."""
        with self._lock:
            if not (self._monitor_enabled or self._mic_preview):
                return False
            if self._monitor_device_name:
                return False
            def_spk_name = self._default_spk_name
        if not def_spk_name:
            return False
        devs = outputs if outputs is not None else list_output_devices()
        return find_device_by_name(def_spk_name, devs) is None

    def _resolve_devices(self) -> Tuple[Optional[int], int, Optional[int], int, int]:
        outputs = list_output_devices()
        with self._lock:
            mic_name = self._mic_device_name

        mic_dev = find_device_by_name(mic_name, outputs) if mic_name else None
        if mic_dev is None:
            _, detected, _ = detect_virtual_mic_status()
            mic_dev = detected

        if mic_dev is not None and "wasapi" in mic_dev.hostapi_name.lower():
            siblings = _find_same_name_wasapi_outputs(mic_dev.name)
            if len(siblings) >= 2:
                cap_idx = _find_virtual_mic_capture_index()
                probed = _probe_virtual_mic_candidates(siblings, cap_idx)
                if probed is not None:
                    mic_dev = probed

        mic_idx = mic_dev.index if mic_dev is not None else None
        mic_ch = min(2, max(1, mic_dev.max_output_channels)) if mic_dev is not None else 2
        exclude_name = mic_dev.name if mic_dev is not None else ""

        mon_idx, mon_sr, mon_ch = self._resolve_monitor_device(
            exclude_name=exclude_name, outputs=outputs
        )
        if mic_idx is not None and mon_idx == mic_idx:
            mon_idx = None
            with self._lock:
                self._active_mon_out_name = ""
        with self._lock:
            self._active_mic_out_name = mic_dev.name if mic_dev is not None else ""

        return mic_idx, mic_ch, mon_idx, mon_sr, mon_ch

    def _pull_voice_block(self) -> Tuple[Optional[np.ndarray], bool]:
        if self._active_voice is None and not self._voice_queue:
            return None, False
        out = np.zeros(BLOCK_SIZE, dtype=np.float32)
        filled = 0
        had_voice = False
        while filled < BLOCK_SIZE:
            if self._active_voice is None:
                if not self._voice_queue:
                    break
                buf, ev = self._voice_queue.popleft()
                self._active_voice = buf
                self._active_voice_pos = 0
                self._active_voice_done = ev
            had_voice = True
            rem = self._active_voice.size - self._active_voice_pos
            need = BLOCK_SIZE - filled
            take = min(rem, need)
            out[filled : filled + take] = self._active_voice[
                self._active_voice_pos : self._active_voice_pos + take
            ]
            self._active_voice_pos += take
            filled += take
            if self._active_voice_pos >= self._active_voice.size:
                if self._active_voice_done is not None:
                    self._active_voice_done.set()
                self._active_voice = None
                self._active_voice_pos = 0
                self._active_voice_done = None
        return out, had_voice

    def _pull_bg_block(self) -> Tuple[Optional[np.ndarray], bool]:
        if not self._bg_playing or self._bg_track is None or self._bg_track.size == 0:
            return None, False
        out = np.zeros(BLOCK_SIZE, dtype=np.float32)
        filled = 0
        track = self._bg_track
        while filled < BLOCK_SIZE:
            rem = track.size - self._bg_pos
            if rem <= 0:
                if self._bg_loop:
                    self._bg_pos = 0
                    rem = track.size
                else:
                    self._bg_playing = False
                    self._bg_pos = 0
                    break
            take = min(rem, BLOCK_SIZE - filled)
            out[filled : filled + take] = track[self._bg_pos : self._bg_pos + take]
            self._bg_pos += take
            filled += take
        return out, True

    def _pull_sfx_block(self) -> Tuple[Optional[np.ndarray], bool]:
        if not self._active_sfx:
            return None, False
        out = np.zeros(BLOCK_SIZE, dtype=np.float32)
        still_active: List[Tuple[np.ndarray, int]] = []
        had_sfx = False
        for buf, pos in self._active_sfx:
            rem = buf.size - pos
            if rem <= 0:
                continue
            take = min(rem, BLOCK_SIZE)
            out[:take] += buf[pos : pos + take]
            had_sfx = True
            new_pos = pos + take
            if new_pos < buf.size:
                still_active.append((buf, new_pos))
        self._active_sfx = still_active
        return out, had_sfx

    def _pull_loopback_block(self) -> Tuple[Optional[np.ndarray], bool]:
        if not self._lb_queue:
            return None, False
        out = np.zeros(BLOCK_SIZE, dtype=np.float32)
        filled = 0
        had_lb = False
        while filled < BLOCK_SIZE and self._lb_queue:
            head = self._lb_queue[0]
            need = BLOCK_SIZE - filled
            if head.size <= need:
                self._lb_queue.popleft()
                out[filled : filled + head.size] = head
                filled += int(head.size)
                self._lb_samples -= int(head.size)
            else:
                out[filled : filled + need] = head[:need]
                self._lb_queue[0] = head[need:]
                filled += need
                self._lb_samples -= need
            had_lb = True
        if self._lb_samples < 0:
            self._lb_samples = 0
        return out, had_lb

    def _mixer_loop(self) -> None:
        # Protect real-time audio mixer thread from Smart CPU synthesis pinning/throttling
        try:
            from app.cpu_scheduler import get_cpu_scheduler
            get_cpu_scheduler().register_protected_current_thread()
        except Exception:
            pass
        mmcss_handle = _enter_mmcss_pro_audio()
        if mmcss_handle is None:
            _set_current_thread_priority(_THREAD_PRIORITY_HIGHEST)
        # Outer reconnect loop supports 24/7 keep-alive on KokoroMicro Input and seamless device changes
        rng = np.random.default_rng()
        dither_len = MIXER_SR  # 48000 samples (1s circular -100 dBFS dither buffer)
        dither_buf = rng.uniform(-1e-5, 1e-5, size=dither_len).astype(np.float32)
        dither_buf.setflags(write=False)
        dither_pos = 0
        zero_block = np.zeros(BLOCK_SIZE, dtype=np.float32)
        zero_block.setflags(write=False)
        hann = np.hanning(BLOCK_SIZE).astype(np.float32)
        # Precompute 20 logarithmic frequency band bin ranges (60 Hz .. 14 kHz) for rfft(960 @ 48 kHz)
        freqs = np.fft.rfftfreq(BLOCK_SIZE, d=1.0 / float(MIXER_SR))
        edges = np.geomspace(60.0, 14000.0, 21)
        band_slices: List[Tuple[int, int]] = []
        for bi in range(20):
            i0 = int(np.searchsorted(freqs, edges[bi], side="left"))
            i1 = int(np.searchsorted(freqs, edges[bi + 1], side="right"))
            if i1 <= i0:
                i1 = min(i0 + 1, freqs.size)
            band_slices.append((min(i0, freqs.size - 1), min(i1, freqs.size)))
        no_dev_retries: int = 0
        mic_consec_errors: int = 0
        last_mic_pa_refresh: float = 0.0
        mon_closing_threads: List[threading.Thread] = []
        pending_pa_refresh_idle: bool = False
        mon_consec_fails: int = 0
        last_auto_pa_refresh: float = 0.0
        try:
            while not self._shutdown:
                mic_stream = None
                mon_queue: Optional["queue.Queue[Optional[np.ndarray]]"] = None
                mon_thread: Optional[threading.Thread] = None
                mon_stop_ev: Optional[threading.Event] = None
                mon_state: Optional[dict[str, bool]] = None
                mon_retry_after: float = 0.0
                mon_backoff_sec: float = 1.5
                mon_started_at: float = 0.0
                pre_mon_buf: Deque[np.ndarray] = deque(maxlen=25)

                def _prune_closing_mon() -> None:
                    mon_closing_threads[:] = [t for t in mon_closing_threads if t.is_alive()]

                def _start_mon(m_idx: int, m_sr: int, m_ch: int):
                    q: "queue.Queue[Optional[np.ndarray]]" = queue.Queue(maxsize=40)
                    stop_ev = threading.Event()
                    state: dict[str, bool] = {"failed": False, "open_failed": False}

                    def _mon_writer() -> None:
                        try:
                            from app.cpu_scheduler import get_cpu_scheduler
                            get_cpu_scheduler().register_protected_current_thread()
                        except Exception:
                            pass
                        mon_mmcss = _enter_mmcss_pro_audio()
                        if mon_mmcss is None:
                            _set_current_thread_priority(_THREAD_PRIORITY_HIGHEST)
                        stream = None
                        opened = False
                        need_fade_in = False
                        fade_len = max(64, int(round(m_sr * 0.010)))

                        def _trim_backlog(*, allow_speech_drop: bool = True) -> bool:
                            nonlocal need_fade_in
                            with q.mutex:
                                if len(q.queue) <= 16:
                                    return True
                                # Step 1: drop leading silent blocks first (up to 8 blocks left)
                                while len(q.queue) > 8:
                                    head = q.queue[0]
                                    if head is None:
                                        return False
                                    if float(np.max(np.abs(head))) >= 1e-4:
                                        break
                                    q.queue.popleft()
                                # Step 2: ONLY on true runaway stall/drift (>34 active blocks / >680ms),
                                # jump cleanly to 12 blocks (240ms) with a 10ms fade-in.
                                # Never drop word 1 during normal ~450ms cold Bluetooth wakes!
                                if allow_speech_drop and len(q.queue) > 34:
                                    while len(q.queue) > 12:
                                        if q.queue[0] is None:
                                            return False
                                        q.queue.popleft()
                                    need_fade_in = True
                                q.not_full.notify_all()
                            return True

                        try:
                            mon_blk = max(
                                256, int(round(BLOCK_SIZE * m_sr / float(MIXER_SR)))
                            )
                            stream = _open_output_stream(
                                m_idx, m_sr, m_ch, latency=0.10, blocksize=mon_blk
                            )
                            stream.start()
                            opened = True
                            if not _trim_backlog(allow_speech_drop=False):
                                return
                            while not stop_ev.is_set():
                                if not _trim_backlog(allow_speech_drop=True):
                                    break
                                try:
                                    blk = q.get(timeout=0.15)
                                except queue.Empty:
                                    continue
                                if blk is None or stop_ev.is_set():
                                    break
                                if need_fade_in and blk.shape[0] > 0:
                                    need_fade_in = False
                                    fn = min(fade_len, int(blk.shape[0]))
                                    ramp = np.linspace(0.0, 1.0, fn, dtype=np.float32)
                                    blk = blk.copy()
                                    blk[:fn] *= ramp[:, None]
                                stream.write(blk)
                        except Exception as exc:
                            state["failed"] = True
                            if not opened:
                                state["open_failed"] = True
                            print(f"[AudioRouter] Monitor stream error: {exc}")
                        finally:
                            if stream is not None:
                                try:
                                    stream.stop()
                                    stream.close()
                                except Exception:
                                    pass
                            _leave_mmcss_pro_audio(mon_mmcss)

                    t = threading.Thread(
                        target=_mon_writer,
                        name="AudioRouterMonitor",
                        daemon=True,
                    )
                    t.start()
                    return q, t, stop_ev, state

                def _stop_mon(wait: bool = False) -> None:
                    nonlocal mon_queue, mon_thread, mon_stop_ev, mon_state
                    stop_ev = mon_stop_ev
                    q = mon_queue
                    t = mon_thread
                    if stop_ev is not None:
                        stop_ev.set()
                    if q is not None:
                        while True:
                            try:
                                q.get_nowait()
                            except queue.Empty:
                                break
                        try:
                            q.put_nowait(None)
                        except Exception:
                            pass
                    if t is not None:
                        if wait:
                            t.join(timeout=0.8)
                        elif t.is_alive():
                            mon_closing_threads.append(t)
                    mon_queue = None
                    mon_thread = None
                    mon_stop_ev = None
                    mon_state = None

                should_reconnect = False
                do_pa_refresh = False
                pa_cbs: List[Callable[[], None]] = []
                try:
                    with self._lock:
                        cur_mic_rev = self._mic_device_rev
                        cur_mon_rev = self._mon_device_rev
                        keepalive_on = self._keepalive
                        if self._need_pa_refresh:
                            do_pa_refresh = True
                            self._need_pa_refresh = False
                            pa_cbs = list(self._pa_refresh_cbs)
                            self._pa_refresh_cbs.clear()
                    if do_pa_refresh:
                        refresh_audio_devices()
                        do_pa_refresh = False
                        mon_backoff_sec = 0.8
                        mon_retry_after = 0.0
                        mon_consec_fails = 0
                        for cb in pa_cbs:
                            try:
                                cb()
                            except Exception:
                                pass
                        pa_cbs.clear()
                        with self._lock:
                            dev_cb = self._on_devices_changed
                        if dev_cb is not None:
                            try:
                                dev_cb()
                            except Exception:
                                pass
                    mic_idx, mic_ch, mon_idx, mon_sr, mon_ch = self._resolve_devices()

                    # Open primary pacing stream (KokoroMicro Input, or fallback to monitor if no virtual mic)
                    has_virtual_mic = mic_idx is not None
                    primary_idx = mic_idx
                    primary_sr = MIXER_SR
                    primary_ch = mic_ch
                    primary_dev_name = ""
                    if primary_idx is None:
                        primary_idx = mon_idx
                        primary_sr = mon_sr
                        primary_ch = mon_ch
                        mon_idx = None

                    mon_resampler = _ContinuousResampler(MIXER_SR, mon_sr)
                    primary_out_scratch: Optional[np.ndarray] = None

                    if primary_idx is not None:
                        dev_info = sd.query_devices(primary_idx, "output")
                        primary_dev_name = str(dev_info.get("name", "") or "")
                        primary_sr = int(dev_info["default_samplerate"]) or MIXER_SR
                        primary_resampler = _ContinuousResampler(MIXER_SR, primary_sr)
                        primary_blk = max(256, int(round(BLOCK_SIZE * primary_sr / float(MIXER_SR))))
                        mic_stream = _open_output_stream(
                            primary_idx,
                            primary_sr,
                            primary_ch,
                            latency=0.06,
                            blocksize=primary_blk,
                        )
                        mic_stream.start()
                        no_dev_retries = 0
                        if has_virtual_mic:
                            # Immediately unmute master & own session without blocking _mixer_loop()
                            threading.Thread(
                                target=isolate_kokoromicro_sessions,
                                name="AudioRouterUnmute",
                                daemon=True,
                            ).start()
                    else:
                        if keepalive_on and not self._shutdown:
                            no_dev_retries += 1
                            if no_dev_retries >= 6:
                                with self._lock:
                                    if self._active_voice_done is not None:
                                        self._active_voice_done.set()
                                        self._active_voice = None
                                        self._active_voice_pos = 0
                                        self._active_voice_done = None
                                    while self._voice_queue:
                                        _, ev = self._voice_queue.popleft()
                                        ev.set()
                            if no_dev_retries % 4 == 0:
                                with self._lock:
                                    self._need_pa_refresh = True
                            self._spk_watch_stop.wait(0.5)
                            should_reconnect = not self._shutdown
                            continue
                        break

                    idle_blocks = 0
                    mon_idle_blocks = 0
                    fft_scale_sq = (2.0 / float(BLOCK_SIZE)) ** 2
                    meter_was_active = False
                    while not self._shutdown:
                        _prune_closing_mon()
                        with self._lock:
                            v_blk, has_v = self._pull_voice_block()
                            b_blk, has_b = self._pull_bg_block()
                            s_blk, has_s = self._pull_sfx_block()
                            l_blk, has_l = self._pull_loopback_block()
                            mic_vol = self._mic_volume
                            voice_db = self._voice_gain_db
                            mon_vol = self._monitor_volume
                            mon_on = self._monitor_enabled
                            bg_vol = self._bg_volume
                            bg_duck = self._bg_ducking
                            sfx_vol = self._sfx_volume
                            lb_vol = self._lb_volume
                            lb_duck = self._lb_ducking
                            mic_preview = self._mic_preview
                            meter_enabled = self._meter_enabled
                            keepalive_on = self._keepalive
                            mon_prewarm_until = self._mon_prewarm_until
                            if self._auto_pa_refresh_pending:
                                self._auto_pa_refresh_pending = False
                                pending_pa_refresh_idle = True
                            if self._mic_device_rev != cur_mic_rev:
                                should_reconnect = True
                                break
                            mon_rev_changed = self._mon_device_rev != cur_mon_rev
                            latest_mon_rev = self._mon_device_rev

                        # Isolate monitor failures and default-speaker changes from mic_stream
                        if mon_state is not None and mon_state["failed"]:
                            if has_virtual_mic:
                                open_failed = bool(mon_state.get("open_failed"))
                                _stop_mon(wait=False)
                                mon_retry_after = time.monotonic() + (
                                    min(mon_backoff_sec, 0.8) if open_failed else mon_backoff_sec
                                )
                                mon_backoff_sec = min(8.0, mon_backoff_sec * 1.8)
                                mon_consec_fails += 1
                                if (
                                    (
                                        open_failed
                                        or self._default_speaker_missing_in_pa()
                                        or mon_consec_fails >= 4
                                    )
                                    and (time.monotonic() - last_auto_pa_refresh) >= 2.5
                                ):
                                    pending_pa_refresh_idle = True
                            else:
                                should_reconnect = True
                                break

                        if mon_rev_changed:
                            cur_mon_rev = latest_mon_rev
                            if has_virtual_mic:
                                _stop_mon(wait=False)
                                pre_mon_buf.clear()
                                outputs_snap = list_output_devices()
                                mon_idx, mon_sr, mon_ch = self._resolve_monitor_device(
                                    exclude_name=primary_dev_name, outputs=outputs_snap
                                )
                                if primary_idx is not None and mon_idx == primary_idx:
                                    mon_idx = None
                                mon_resampler = _ContinuousResampler(MIXER_SR, mon_sr)
                                pending_pa_refresh_idle = self._default_speaker_missing_in_pa(
                                    outputs=outputs_snap
                                )
                                mon_backoff_sec = 1.5
                                mon_retry_after = 0.0
                                mon_consec_fails = 0
                            else:
                                should_reconnect = True
                                break

                        active_mon = has_v or has_b or has_s
                        active_mic = active_mon or has_l
                        want_mon_audio = (mon_on and active_mon) or (mic_preview and active_mic)
                        mon_prewarm = mon_on and (time.monotonic() < mon_prewarm_until)
                        if not active_mic:
                            idle_blocks += 1
                            # Refresh PortAudio ONLY during silence (never mid-speech) when a newly
                            # connected Bluetooth headset is missing from PortAudio's cached device list.
                            if (
                                pending_pa_refresh_idle
                                and idle_blocks >= 10
                                and (time.monotonic() - last_auto_pa_refresh) >= 2.5
                            ):
                                pending_pa_refresh_idle = False
                                last_auto_pa_refresh = time.monotonic()
                                with self._lock:
                                    self._need_pa_refresh = True
                                should_reconnect = True
                                break
                            if not (keepalive_on and has_virtual_mic):
                                if idle_blocks >= 22:  # ~440ms idle
                                    break
                        else:
                            idle_blocks = 0

                        if not (want_mon_audio or mon_prewarm):
                            mon_idle_blocks += 1
                            # Keep Bluetooth A2DP warm for ~25s so back-to-back Dota 2 phrases
                            # avoid repeated ~450 ms cold headset wakes & clipped word starts.
                            if mon_queue is not None and mon_idle_blocks >= 1250:
                                _stop_mon(wait=False)
                                pre_mon_buf.clear()
                            elif mon_queue is None and pre_mon_buf and mon_idle_blocks >= 25:
                                pre_mon_buf.clear()
                        else:
                            mon_idle_blocks = 0

                        # Apply dedicated voice dB pre-amp (+dB / -dB) before mixing
                        if has_v and v_blk is not None and abs(voice_db) >= 0.1:
                            v_blk = _soft_limit(
                                v_blk * float(10.0 ** (voice_db / 20.0)),
                                threshold=0.78,
                                ceiling=0.98,
                            )

                        # Smooth ducking envelopes when voice speaks over background beat or window broadcast
                        target_duck = 0.42 if (has_v and has_b and bg_duck) else 1.0
                        self._duck_env += (target_duck - self._duck_env) * 0.25
                        bg_scaled = (
                            b_blk * (bg_vol * self._duck_env)
                            if (has_b and b_blk is not None)
                            else None
                        )
                        sfx_scaled = (
                            s_blk * sfx_vol if (has_s and s_blk is not None) else None
                        )

                        target_lb_duck = 0.35 if (has_v and has_l and lb_duck) else 1.0
                        self._lb_duck_env += (target_lb_duck - self._lb_duck_env) * 0.25
                        lb_scaled = (
                            l_blk * (lb_vol * self._lb_duck_env)
                            if (has_l and l_blk is not None)
                            else None
                        )

                        if active_mic:
                            mic_sum: Optional[np.ndarray] = None
                            if has_v and v_blk is not None:
                                mic_sum = v_blk * mic_vol
                            for ch_arr in (bg_scaled, sfx_scaled, lb_scaled):
                                if ch_arr is not None:
                                    if mic_sum is None:
                                        mic_sum = ch_arr
                                    else:
                                        mic_sum = mic_sum + ch_arr
                            mic_mix = _soft_limit(
                                mic_sum if mic_sum is not None else zero_block
                            )
                            if meter_enabled:
                                peak_val = float(np.max(np.abs(mic_mix)))
                                if peak_val > 1e-4:
                                    c = np.fft.rfft(mic_mix * hann)
                                    pwr = c.real * c.real + c.imag * c.imag
                                    bands_out = []
                                    for bi, (i0, i1) in enumerate(band_slices):
                                        b_energy = math.sqrt(float(np.sum(pwr[i0:i1])) * fft_scale_sq)
                                        tilt = 1.0 + 0.08 * bi
                                        db_b = 20.0 * math.log10(b_energy * tilt + 1e-6)
                                        bands_out.append(max(0.0, min(1.0, (db_b + 58.0) / 46.0)))
                                    peak_db = max(-60.0, 20.0 * math.log10(peak_val + 1e-6))
                                    self._meter_snapshot = (tuple(bands_out), peak_db, True)
                                    meter_was_active = True
                                elif meter_was_active:
                                    self._meter_snapshot = ((0.0,) * 20, -60.0, False)
                                    meter_was_active = False
                        else:
                            # Ultra-quiet -100 dBFS dither keeps VB-Cable clock alive for Discord (fixes Error 3002)
                            # without ever triggering any noise gate or being audible!
                            dither_end = dither_pos + BLOCK_SIZE
                            mic_mix = dither_buf[dither_pos:dither_end]
                            dither_pos = 0 if dither_end >= dither_len else dither_end
                            if meter_enabled and meter_was_active:
                                self._meter_snapshot = ((0.0,) * 20, -60.0, False)
                                meter_was_active = False

                        if mic_preview and active_mic:
                            # Audition mode: play the exact KokoroMicro output mix in headphones!
                            preview_gain = min(max(mon_vol, 0.25), 1.5)
                            mon_mix = _soft_limit(mic_mix * preview_gain)
                        elif mon_on and active_mon:
                            # Normal mode: voice + beat + sfx (window loopback excluded to avoid headphone echo)
                            mon_sum: Optional[np.ndarray] = None
                            if has_v and v_blk is not None:
                                mon_sum = v_blk * mon_vol
                            mon_aux_gain = min(mon_vol, 1.5)
                            for ch_arr in (bg_scaled, sfx_scaled):
                                if ch_arr is not None:
                                    scaled_aux = ch_arr * mon_aux_gain
                                    if mon_sum is None:
                                        mon_sum = scaled_aux
                                    else:
                                        mon_sum = mon_sum + scaled_aux
                            mon_mix = _soft_limit(
                                mon_sum if mon_sum is not None else zero_block
                            )
                        else:
                            mon_mix = zero_block

                        if mon_idx is not None and (mon_on or mic_preview) and (want_mon_audio or mon_prewarm or mon_queue is not None):
                            now_mono = time.monotonic()
                            if (
                                mon_queue is None
                                and want_mon_audio
                                and mon_closing_threads
                                and now_mono >= mon_retry_after
                            ):
                                m_res = mon_resampler.process(mon_mix)
                                if m_res.size > 0:
                                    pre_mon_buf.append(_to_channels(m_res, mon_ch))
                            elif (
                                mon_queue is None
                                and (want_mon_audio or mon_prewarm)
                                and not mon_closing_threads
                                and now_mono >= mon_retry_after
                            ):
                                if not pre_mon_buf or mon_resampler.dst_sr != mon_sr:
                                    mon_resampler = _ContinuousResampler(MIXER_SR, mon_sr)
                                mon_queue, mon_thread, mon_stop_ev, mon_state = _start_mon(
                                    mon_idx, mon_sr, mon_ch
                                )
                                mon_started_at = now_mono
                                while pre_mon_buf:
                                    _put_drop_oldest(mon_queue, pre_mon_buf.popleft())
                            if mon_queue is not None:
                                if (
                                    (now_mono - mon_started_at) >= 2.0
                                    and not (mon_state is not None and mon_state["failed"])
                                ):
                                    mon_backoff_sec = 1.5
                                    mon_consec_fails = 0
                                m_res = mon_resampler.process(mon_mix)
                                if m_res.size > 0:
                                    _put_drop_oldest(mon_queue, _to_channels(m_res, mon_ch))
                        elif not (mon_on or mic_preview) and (mon_queue is not None or pre_mon_buf):
                            _stop_mon(wait=False)
                            pre_mon_buf.clear()

                        p_mix = mic_mix if has_virtual_mic else mon_mix
                        p_res = primary_resampler.process(p_mix)
                        if p_res.size > 0:
                            if primary_ch <= 1:
                                mic_stream.write(p_res.reshape(-1, 1))
                            else:
                                n_p = p_res.size
                                if (
                                    primary_out_scratch is None
                                    or primary_out_scratch.shape[0] < n_p
                                    or primary_out_scratch.shape[1] != primary_ch
                                ):
                                    primary_out_scratch = np.empty(
                                        (max(n_p, BLOCK_SIZE), primary_ch), dtype=np.float32
                                    )
                                out_view = primary_out_scratch[:n_p]
                                out_view[:] = p_res[:, None]
                                mic_stream.write(out_view)
                            mic_consec_errors = 0
                except Exception as exc:
                    print(f"[AudioRouter] Mixer error: {exc}")
                    mic_consec_errors += 1
                    now_err = time.monotonic()
                    with self._lock:
                        should_reconnect = self._keepalive and not self._shutdown
                        if should_reconnect and (now_err - last_mic_pa_refresh) >= 3.0:
                            self._need_pa_refresh = True
                            last_mic_pa_refresh = now_err
                    if should_reconnect:
                        self._spk_watch_stop.wait(min(2.0, 0.4 * mic_consec_errors))
                finally:
                    _stop_mon(wait=True)
                    if mic_stream is not None:
                        try:
                            mic_stream.stop()
                            mic_stream.close()
                        except Exception:
                            pass

                if not should_reconnect:
                    break
        finally:
            _leave_mmcss_pro_audio(mmcss_handle)
            for t in list(mon_closing_threads):
                if t.is_alive():
                    t.join(timeout=0.5)
            mon_closing_threads.clear()
            with self._lock:
                self._mixer_running = False
                # Signal any lingering waiter events
                if self._active_voice_done is not None:
                    self._active_voice_done.set()
                    self._active_voice = None
                    self._active_voice_pos = 0
                    self._active_voice_done = None
                # If new audio arrived right as we closed, restart immediately
                if (self._voice_queue or self._bg_playing or self._active_sfx or self._lb_queue) and not self._shutdown:
                    self._mixer_running = True
                    self._mixer_thread = threading.Thread(
                        target=self._mixer_loop,
                        name="AudioRouterMixer",
                        daemon=True,
                    )
                    self._mixer_thread.start()
                else:
                    while self._voice_queue:
                        _, ev = self._voice_queue.popleft()
                        ev.set()
