"""In-app NVIDIA GPU CUDA runtime detector & on-demand downloader.

Allows ZhanulVoice to open immediately as a full working desktop app (running on lightweight CPU
out of the box) while automatically checking in the background:
  1. Does this PC have an NVIDIA GPU?
  2. Are NVIDIA CUDA / PyTorch-CUDA / ONNX-GPU libraries ALREADY installed (either in the active
     Python environment or in `<VoiceModels>/.cuda_runtime`)? -> If yes, NEVER download twice!
  3. If NVIDIA GPU is present and CUDA libs are missing, downloads & installs ONLY the missing
     NVIDIA CUDA components right into `<VoiceModels>/.cuda_runtime` (for frozen `.exe`) or into
     the active `.venv`, reporting smooth progress to the inline banner inside the main window.
"""
from __future__ import annotations

import importlib.metadata as importlib_metadata
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable, Optional

from app.config import VOICE_MODELS_ROOT

UV_DOWNLOAD_URL = "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip"
TORCH_CUDA_INDEX = "https://download.pytorch.org/whl/cu128"

CUDA_RUNTIME_DIR = VOICE_MODELS_ROOT / ".cuda_runtime"
TOOLS_DIR = VOICE_MODELS_ROOT / ".tools"

NVIDIA_ORT_PACKAGES: list[tuple[str, str]] = [
    ("onnxruntime-gpu", "onnxruntime-gpu>=1.20"),
    ("nvidia-cublas-cu12", "nvidia-cublas-cu12"),
    ("nvidia-cuda-nvrtc-cu12", "nvidia-cuda-nvrtc-cu12"),
    ("nvidia-cudnn-cu12", "nvidia-cudnn-cu12"),
]


def _no_window_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if os.name == "nt" else 0


_REGISTERED_DLL_DIRS: set[str] = set()


def register_cuda_dll_paths(extra_roots: tuple[Path, ...] = ()) -> None:
    """Register CUDA DLL directories once in safe priority order (`torch/lib` BEFORE `nvidia/*/bin`)."""
    if os.name != "nt":
        return
    roots: list[Path] = []
    if CUDA_RUNTIME_DIR.is_dir():
        roots.append(CUDA_RUNTIME_DIR)
    for r in extra_roots:
        if r and Path(r).is_dir():
            roots.append(Path(r))
    if not roots:
        return

    dll_dirs: list[Path] = []
    for root in roots:
        torch_lib = root / "torch" / "lib"
        if torch_lib.is_dir():
            dll_dirs.append(torch_lib)
    for root in roots:
        nv_root = root / "nvidia"
        if nv_root.is_dir():
            for bin_dir in sorted(nv_root.glob("*/bin")):
                if bin_dir.is_dir():
                    dll_dirs.append(bin_dir)
    for root in roots:
        ort_capi = root / "onnxruntime" / "capi"
        if ort_capi.is_dir():
            dll_dirs.append(ort_capi)

    path_parts = os.environ.get("PATH", "").split(os.pathsep)
    new_prefix: list[str] = []
    for d in dll_dirs:
        ds = str(d)
        if ds not in _REGISTERED_DLL_DIRS:
            _REGISTERED_DLL_DIRS.add(ds)
            try:
                os.add_dll_directory(ds)
            except Exception:
                pass
        if ds not in path_parts and ds not in new_prefix:
            new_prefix.append(ds)
    if new_prefix:
        os.environ["PATH"] = os.pathsep.join(new_prefix + path_parts)


def register_external_cuda_runtime() -> bool:
    """Prepend `<VoiceModels>/.cuda_runtime` to sys.path & Windows DLL search path before ML imports.

    Call this at the very start of `app/main.py` before importing `torch` or `onnxruntime`.
    Returns True if an external CUDA runtime overlay was found and activated.
    """
    marker = CUDA_RUNTIME_DIR / ".cuda_ready.json"
    if not CUDA_RUNTIME_DIR.is_dir() or not marker.is_file():
        return False

    rt_str = str(CUDA_RUNTIME_DIR.resolve())
    if rt_str not in sys.path:
        sys.path.insert(0, rt_str)

    register_cuda_dll_paths()
    return True


def detect_nvidia_gpu() -> Optional[str]:
    """Return NVIDIA GPU model name if present, else None (fast Win32 registry lookup first)."""
    if os.name == "nt":
        try:
            import winreg

            class_key = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, class_key) as root:
                i = 0
                while True:
                    try:
                        sub_name = winreg.EnumKey(root, i)
                    except OSError:
                        break
                    i += 1
                    if not sub_name.isdigit():
                        continue
                    try:
                        with winreg.OpenKey(root, sub_name) as sub:
                            desc, _ = winreg.QueryValueEx(sub, "DriverDesc")
                            desc_str = str(desc or "").strip()
                            if "nvidia" in desc_str.lower():
                                return desc_str
                    except OSError:
                        continue
            return None
        except Exception:
            pass

    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=4,
            creationflags=_no_window_flags(),
        ).strip()
        if out:
            return out.splitlines()[0].strip()
    except Exception:
        pass

    try:
        out = subprocess.check_output(
            [
                "powershell.exe",
                "-NoProfile",
                "-Command",
                "(Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name) -join \"`n\"",
            ],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
            creationflags=_no_window_flags(),
        )
        for line in out.splitlines():
            name = line.strip()
            if "nvidia" in name.lower():
                return name
    except Exception:
        pass
    return None


def _installed_dist_versions() -> dict[str, str]:
    """Targeted lookup of CUDA-related packages across Python env + `.cuda_runtime`."""
    target_names = ["torch"] + [dist_name for dist_name, _ in NVIDIA_ORT_PACKAGES]
    found: dict[str, str] = {}
    search_paths = list(sys.path)
    if CUDA_RUNTIME_DIR.is_dir():
        rt = str(CUDA_RUNTIME_DIR.resolve())
        if rt not in search_paths:
            search_paths.insert(0, rt)
    for pkg in target_names:
        norm = pkg.lower().replace("_", "-")
        try:
            for dist in importlib_metadata.Distribution.discover(
                name=pkg, path=search_paths
            ):
                ver = dist.version or ""
                if ver:
                    found[norm] = ver
                    break
        except Exception:
            continue
    return found


def inspect_cuda_status() -> dict:
    """Check what NVIDIA CUDA pieces are ALREADY installed so nothing is ever downloaded twice."""
    dists = _installed_dist_versions()
    torch_ver = dists.get("torch", "")
    has_torch_cuda = "+cu" in torch_ver.lower()
    if not has_torch_cuda and torch_ver:
        # Also verify via external marker if previously downloaded
        marker = CUDA_RUNTIME_DIR / ".cuda_ready.json"
        if marker.is_file():
            has_torch_cuda = True

    missing_ort = [
        spec
        for dist_name, spec in NVIDIA_ORT_PACKAGES
        if dist_name.lower() not in dists
    ]
    ready = has_torch_cuda and len(missing_ort) == 0
    return {
        "ready": ready,
        "has_torch_cuda": has_torch_cuda,
        "missing_ort": missing_ort,
        "torch_version": torch_ver,
    }


def find_existing_uv() -> Optional[Path]:
    """Reuse uv.exe if already present anywhere on the user's PC or in VoiceModels/.tools."""
    candidates = [
        TOOLS_DIR / "uv.exe",
        Path.home() / ".local" / "bin" / "uv.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "uv" / "uv.exe",
    ]
    which_uv = shutil.which("uv")
    if which_uv:
        candidates.insert(1, Path(which_uv))
    for p in candidates:
        if p and p.is_file():
            return p
    return None


def _ensure_uv(
    progress_cb: Callable[[int, str], None],
    cancel_event: threading.Event,
) -> Path:
    existing = find_existing_uv()
    if existing is not None:
        return existing

    TOOLS_DIR.mkdir(parents=True, exist_ok=True)
    uv_exe = TOOLS_DIR / "uv.exe"
    zip_path = TOOLS_DIR / "uv.zip"

    req = urllib.request.Request(UV_DOWNLOAD_URL, headers={"User-Agent": "ZhanulVoice/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        got = 0
        with open(zip_path, "wb") as f:
            while True:
                if cancel_event.is_set():
                    raise RuntimeError("CANCELLED")
                chunk = resp.read(65536)
                if not chunk:
                    break
                f.write(chunk)
                got += len(chunk)
                if total > 0:
                    pct = 3 + int((got / total) * 8)
                    progress_cb(pct, f"uv ({got / 1048576:.1f}/{total / 1048576:.1f} MB)")

    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.namelist():
            if member.lower().endswith("uv.exe"):
                with zf.open(member) as src, open(uv_exe, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                break
    zip_path.unlink(missing_ok=True)
    if not uv_exe.is_file():
        raise RuntimeError("uv.exe not found in archive")
    return uv_exe


def _run_uv_streaming(
    cmd: list[str],
    *,
    progress_cb: Callable[[int, str], None],
    cancel_event: threading.Event,
    base_pct: int,
    span_pct: int,
    label_prefix: str,
) -> None:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        creationflags=_no_window_flags(),
    )
    lines = 0
    tail: list[str] = []
    assert proc.stdout is not None
    try:
        for raw in proc.stdout:
            if cancel_event.is_set():
                proc.terminate()
                raise RuntimeError("CANCELLED")
            line = raw.strip()
            if not line:
                continue
            lines += 1
            tail.append(line)
            if len(tail) > 8:
                tail.pop(0)
            pct = min(base_pct + span_pct - 1, base_pct + int(span_pct * (1 - 1 / (1 + lines / 16.0))))
            short = line if len(line) <= 58 else line[:55] + "…"
            progress_cb(pct, f"{label_prefix}{short}")
        rc = proc.wait()
        if cancel_event.is_set():
            raise RuntimeError("CANCELLED")
        if rc != 0:
            raise RuntimeError("\n".join(tail[-5:]) or f"uv exited with code {rc}")
    finally:
        if proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass


def install_cuda_runtime(
    progress_cb: Callable[[int, str], None],
    cancel_event: threading.Event,
) -> bool:
    """Install ONLY missing NVIDIA CUDA packages. Returns True if new packages were installed."""
    status = inspect_cuda_status()
    if status["ready"]:
        progress_cb(100, "NVIDIA CUDA ready")
        return False

    uv_exe = _ensure_uv(progress_cb, cancel_event)
    frozen = getattr(sys, "frozen", False)
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}"

    if frozen:
        CUDA_RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        target_args = ["--target", str(CUDA_RUNTIME_DIR), "--python-version", py_ver]
    else:
        target_args = ["--python", sys.executable]

    if not status["has_torch_cuda"]:
        progress_cb(12, "PyTorch + NVIDIA CUDA…")
        _run_uv_streaming(
            [
                str(uv_exe),
                "pip",
                "install",
                *target_args,
                "--index-url",
                TORCH_CUDA_INDEX,
                "torch",
                "torchaudio",
            ],
            progress_cb=progress_cb,
            cancel_event=cancel_event,
            base_pct=14,
            span_pct=56,
            label_prefix="NVIDIA CUDA: ",
        )

    if status["missing_ort"]:
        progress_cb(72, "ONNX Runtime GPU + cuDNN…")
        _run_uv_streaming(
            [
                str(uv_exe),
                "pip",
                "install",
                *target_args,
                *status["missing_ort"],
            ],
            progress_cb=progress_cb,
            cancel_event=cancel_event,
            base_pct=72,
            span_pct=25,
            label_prefix="cuDNN / ONNX: ",
        )

    if frozen:
        (CUDA_RUNTIME_DIR / ".cuda_ready.json").write_text(
            json.dumps({"py": py_ver, "installed_at": int(time.time())}, indent=2),
            encoding="utf-8",
        )

    progress_cb(100, "NVIDIA CUDA ready")
    return True
