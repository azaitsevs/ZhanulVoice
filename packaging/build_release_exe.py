"""Build script for the portable CPU-ready Windows release of ZhanulVoice.

Produces `dist/ZhanulVoice/ZhanulVoice.exe` and `dist/ZhanulVoice-Windows.zip` (~450-550 MB,
well under GitHub Releases' 2 GB file limit):
  - Automatically prepares a clean reusable CPU build venv (`.build_cpu_venv`) with official
    CPU PyTorch + CPU ONNX Runtime so your main CUDA `.venv` is never touched AND `torch` never
    suffers broken CUDA DLL imports on CPU-only PCs!
  - Opens directly into the full ZhanulVoice application (ZERO separate installer wizard!).
  - Works immediately out of the box on CPU on any Windows 10/11 PC.
  - Inside the app, an inline progress banner automatically downloads the voice model into
    `VoiceModels/` beside `ZhanulVoice.exe` and (if an NVIDIA GPU is detected without CUDA)
    downloads NVIDIA CUDA acceleration once in the background!

Run via: packaging\build_release_exe.bat
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

PACKAGING_DIR = Path(__file__).resolve().parent
ROOT = PACKAGING_DIR.parent
ICON = ROOT / "app" / "zhanulvoice.ico"
CPU_VENV = ROOT / ".build_cpu_venv"

CPU_BASE_PACKAGES = [
    "pyinstaller>=6.10",
    "PySide6>=6.8",
    "numpy>=1.26",
    "scipy>=1.13",
    "sounddevice>=0.5",
    "soundfile>=0.12",
    "pycaw>=20240210",
    "comtypes>=1.4",
    "psutil>=6.0",
    "huggingface-hub>=0.26,<1.0",
    "onnxruntime>=1.20",
    "espeakng-loader>=0.2.4",
    "phonemizer>=3.3",
    "ruaccent>=1.5.8",
    "misaki>=0.7",
    "num2words>=0.5.13",
    "librosa>=0.10.2",
    "soxr>=0.5",
    "safetensors>=0.4",
    "sentencepiece>=0.2",
    "tokenizers>=0.20",
    "transformers>=4.48,<5.0",
    "accelerate>=1.0",
    "einops>=0.8",
    "pocket-tts>=3.0",
    "qwen-tts>=0.1",
]

HIDDEN_IMPORTS = [
    "sounddevice",
    "soundfile",
    "scipy.signal",
    "pycaw",
    "comtypes",
    "huggingface_hub",
    "onnxruntime",
    "num2words",
    "espeakng_loader",
    "phonemizer",
    "psutil",
    "ruaccent",
    "misaki",
    "librosa",
    "soxr",
    "torch",
    "torchaudio",
    "safetensors",
    "sentencepiece",
    "tokenizers",
    "transformers",
    "accelerate",
    "einops",
    "pocket_tts",
    "qwen_tts",
    "app.pocket_fast",
    "app.ruaccent_shared",
]


def _run(cmd: list[str], cwd: Path = ROOT) -> None:
    print(">>", " ".join(cmd), flush=True)
    rc = subprocess.call(cmd, cwd=str(cwd))
    if rc != 0:
        raise SystemExit(rc)


def _ensure_cpu_build_venv() -> Path:
    """Create/reuse `.build_cpu_venv` with official CPU PyTorch + CPU ONNX Runtime."""
    venv_py = CPU_VENV / "Scripts" / "python.exe"
    marker = CPU_VENV / ".ready_v1"
    if venv_py.is_file() and marker.is_file():
        print(f"Reusing existing CPU build venv: {CPU_VENV}", flush=True)
        return venv_py

    if not venv_py.is_file():
        print(f"Creating clean CPU build venv at {CPU_VENV} ...", flush=True)
        _run([sys.executable, "-m", "venv", str(CPU_VENV)])

    print("Installing official CPU PyTorch + torchaudio into .build_cpu_venv ...", flush=True)
    _run([str(venv_py), "-m", "pip", "install", "--upgrade", "pip"])
    _run([
        str(venv_py),
        "-m",
        "pip",
        "install",
        "torch",
        "torchaudio",
        "--index-url",
        "https://download.pytorch.org/whl/cpu",
    ])
    print("Installing ZhanulVoice dependencies + PyInstaller into .build_cpu_venv ...", flush=True)
    _run([str(venv_py), "-m", "pip", "install", *CPU_BASE_PACKAGES])
    marker.write_text("ok", encoding="utf-8")
    return venv_py


def main() -> int:
    # Ensure fresh multi-size Windows .ico generated from icon/icon.png if PySide6 is available
    # (on fresh PCs / GitHub Actions runners, app/zhanulvoice.ico is already committed in repo)
    sys.path.insert(0, str(ROOT))
    if not ICON.is_file() or os.environ.get("ZHANUL_REGEN_ICO", "1") == "1":
        try:
            os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
            from PySide6.QtGui import QGuiApplication
            from app.icons import save_windows_ico

            _app = QGuiApplication.instance() or QGuiApplication([])
            save_windows_ico(ICON)
        except Exception as exc:
            if not ICON.is_file():
                raise RuntimeError(f"Missing icon {ICON} and failed to generate it: {exc}") from exc
            print(f"Using existing committed icon: {ICON}", flush=True)

    build_py = _ensure_cpu_build_venv()

    cmd = [
        str(build_py),
        "-m",
        "PyInstaller",
        "--noconfirm",
        *(["--clean"] if "--clean" in sys.argv else []),
        "--windowed",
        "--onedir",
        "--name",
        "ZhanulVoice",
        "--distpath",
        str(ROOT / "dist"),
        "--workpath",
        str(ROOT / "build"),
        "--specpath",
        str(ROOT / "build"),
        f"--icon={ICON}",
        "--add-data",
        f"{ROOT / 'scripts' / 'setup_kokoromicro.ps1'};scripts",
        "--add-data",
        f"{ROOT / 'setup_zhanulmicro.bat'};.",
        "--add-data",
        f"{ROOT / 'icon' / 'icon.png'};icon",
        "--add-data",
        f"{ROOT / 'app' / 'fonts' / 'Inter-Variable.ttf'};app/fonts",
        "--collect-data",
        "espeakng_loader",
        "--collect-binaries",
        "espeakng_loader",
        "--collect-data",
        "pocket_tts",
        "--collect-data",
        "qwen_tts",
        "--exclude-module",
        "tkinter",
        "--exclude-module",
        "matplotlib",
        "--exclude-module",
        "pandas",
        "--exclude-module",
        "sklearn",
        "--exclude-module",
        "IPython",
        "--exclude-module",
        "jupyter",
        "--exclude-module",
        "notebook",
        "--exclude-module",
        "pytest",
        "--exclude-module",
        "tensorboard",
        "--exclude-module",
        "gradio",
        "--exclude-module",
        "fastapi",
        "--exclude-module",
        "uvicorn",
        "--exclude-module",
        "starlette",
        "--exclude-module",
        "python_multipart",
        "--exclude-module",
        "PySide6.QtWebEngineCore",
        "--exclude-module",
        "PySide6.QtWebEngineWidgets",
        "--exclude-module",
        "PySide6.Qt3DCore",
        "--exclude-module",
        "PySide6.QtQuick",
        "--exclude-module",
        "PySide6.QtQml",
        "--exclude-module",
        "PySide6.QtMultimedia",
        "--exclude-module",
        "PySide6.QtCharts",
        "--exclude-module",
        "PySide6.QtPdf",
    ]
    for mod in HIDDEN_IMPORTS:
        cmd.extend(["--hidden-import", mod])
    cmd.append(str(ROOT / "app" / "main.py"))

    print("Building portable ZhanulVoice.exe ...", flush=True)
    _run(cmd)

    dist_dir = ROOT / "dist" / "ZhanulVoice"
    iss_path = PACKAGING_DIR / "installer.iss"
    iscc_candidates = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
        Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
        Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
    ]
    iscc_exe = next((p for p in iscc_candidates if p.is_file()), None)

    if iscc_exe and iss_path.is_file() and dist_dir.is_dir():
        print(f"Building single-file Windows installer via Inno Setup ({iscc_exe}) ...", flush=True)
        iscc_cmd = [str(iscc_exe)]
        ver_override = os.environ.get("ZHANUL_APP_VERSION", "").strip().lstrip("v")
        if ver_override:
            iscc_cmd.append(f"/DMyAppVersion={ver_override}")
        iscc_cmd.append(str(iss_path))
        _run(iscc_cmd)
        setup_exe = ROOT / "dist" / "ZhanulVoice-Setup.exe"
        if setup_exe.is_file():
            mb = setup_exe.stat().st_size / (1024 * 1024)
            print(f"\nDONE! Built {setup_exe} ({mb:.1f} MB)", flush=True)
            print("Upload dist/ZhanulVoice-Setup.exe directly to GitHub Releases!", flush=True)
            return 0

    zip_base = ROOT / "dist" / "ZhanulVoice-Windows"
    if dist_dir.is_dir():
        print(f"Creating portable release archive: {zip_base}.zip ...", flush=True)
        shutil.make_archive(str(zip_base), "zip", root_dir=str(ROOT / "dist"), base_dir="ZhanulVoice")
        zip_path = Path(f"{zip_base}.zip")
        mb = zip_path.stat().st_size / (1024 * 1024)
        print(f"\nDONE! Built {zip_path} ({mb:.1f} MB)", flush=True)
        print("Tip: Install Inno Setup 6 (winget install JRSoftware.InnoSetup) to build ZhanulVoice-Setup.exe!", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
