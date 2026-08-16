from __future__ import annotations

import os
import shutil
import subprocess
import threading
import socket
from pathlib import Path
from typing import Any


class NativeModelServiceSupervisor:
    """Starts and owns the optional Windows-native Uvicorn child process.

    A compatible service already exposed through Windows localhost (for example
    from WSL2) is adopted by the API layer and is never terminated here.
    """

    def __init__(self, root: Path, data_dir: Path) -> None:
        self.root = root
        self.data_dir = data_dir
        self._lock = threading.RLock()
        self._process: subprocess.Popen[bytes] | None = None
        self._ocr_process: subprocess.Popen[bytes] | None = None
        self._ocr_log_handle: Any = None
        self._log_handle: Any = None
        self.requested = False
        self.last_error = ""
        self.launcher = ""

    @property
    def log_path(self) -> Path:
        return self.data_dir / "model-service.log"

    def start(self, *, base_model_path: str, adapter_path: str, port: int = 8001) -> int:
        with self._lock:
            self.requested = True
            if self._process is not None and self._process.poll() is None:
                return self._process.pid

            python = self.root / "native_model_server" / ".venv" / "Scripts" / "python.exe"
            self.data_dir.mkdir(parents=True, exist_ok=True)
            self._log_handle = self.log_path.open("ab", buffering=0)
            environment = os.environ.copy()
            if python.is_file():
                environment.update(
                    {
                        "PIPEVISION_BASE_MODEL": base_model_path,
                        "PIPEVISION_ADAPTER": adapter_path,
                        "PIPEVISION_PRELOAD": "classifier",
                        "PYTHONUNBUFFERED": "1",
                    }
                )
                command = [
                    str(python), "-m", "uvicorn", "native_model_server.app:app",
                    "--host", "0.0.0.0", "--port", str(port), "--workers", "1", "--app-dir", str(self.root),
                ]
                self.launcher = "windows"
            else:
                wsl = shutil.which("wsl.exe")
                if not wsl:
                    self._close_log()
                    raise RuntimeError(
                        "No model runtime is installed. Run .\\scripts\\start-native-model-server.ps1 -Install once."
                    )
                distro = os.getenv("PIPESCOPE_WSL_DISTRO", "Ubuntu")
                def wsl_path(value: str) -> str:
                    # Avoid starting a helper process for ordinary absolute Windows
                    # paths. This also keeps one-click startup deterministic when
                    # WSL is still warming up.
                    drive, tail = os.path.splitdrive(os.path.abspath(value))
                    if drive and len(drive) == 2:
                        normalized_tail = tail.lstrip("\\/").replace(os.sep, "/")
                        return f"/mnt/{drive[0].lower()}/{normalized_tail}"
                    result = subprocess.run(
                        [wsl, "-d", distro, "-e", "wslpath", "-a", value],
                        check=True, capture_output=True, text=True, timeout=10,
                    )
                    return result.stdout.strip()

                wsl_dir = os.getenv("PIPESCOPE_WSL_APP_DIR") or wsl_path(str(self.root))
                wsl_python = os.getenv("PIPESCOPE_WSL_PYTHON", "/root/vllm/.venv/bin/python3")
                wsl_base = wsl_path(base_model_path)
                wsl_adapter = wsl_path(adapter_path)
                command = [
                    wsl, "-d", distro, "--cd", wsl_dir, "--",
                    "env", f"PIPEVISION_BASE_MODEL={wsl_base}", f"PIPEVISION_ADAPTER={wsl_adapter}",
                    "PIPEVISION_PRELOAD=classifier", "PYTHONUNBUFFERED=1",
                    wsl_python, "-m", "uvicorn", "native_model_server.app:app",
                    "--host", "0.0.0.0", "--port", str(port), "--workers", "1",
                ]
                self.launcher = "wsl"
            try:
                self._process = subprocess.Popen(
                    command,
                    cwd=self.root,
                    env=environment,
                    stdin=subprocess.DEVNULL,
                    stdout=self._log_handle,
                    stderr=subprocess.STDOUT,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except Exception:
                self._close_log()
                raise
            self._start_ocr_worker()
            self.last_error = ""
            return self._process.pid

    def stop(self) -> bool:
        """Stop only a child process created by this backend."""
        with self._lock:
            self.requested = False
            process = self._process
            if process is None:
                return False
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            self._process = None
            if self._ocr_process is not None and self._ocr_process.poll() is None:
                self._ocr_process.terminate()
                try:
                    self._ocr_process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    self._ocr_process.kill()
            self._ocr_process = None
            if self._ocr_log_handle is not None:
                self._ocr_log_handle.close()
                self._ocr_log_handle = None
            self._close_log()
            return True

    def process_status(self) -> dict[str, Any]:
        with self._lock:
            if self._process is None:
                return {"owned": False, "pid": None, "running": False, "exit_code": None, "launcher": None, "ocr": self._ocr_status()}
            exit_code = self._process.poll()
            if exit_code is not None and exit_code != 0 and not self.last_error:
                self.last_error = f"Native model service exited with code {exit_code}."
            return {
                "owned": True,
                "pid": self._process.pid,
                "running": exit_code is None,
                "exit_code": exit_code,
                "launcher": self.launcher,
                "ocr": self._ocr_status(),
            }

    def _start_ocr_worker(self) -> None:
        with socket.socket() as probe:
            probe.settimeout(0.2)
            if probe.connect_ex(("127.0.0.1", 8002)) == 0:
                return
        python = self.root / "ocr_service" / ".venv" / "Scripts" / "python.exe"
        if not python.is_file():
            self.last_error = "GPU OCR runtime is not installed; CPU fallback will be marked as degraded. Run .\\scripts\\start-ocr-service.ps1 -Install once."
            return
        self._ocr_log_handle = (self.data_dir / "ocr-service.log").open("ab", buffering=0)
        environment = os.environ.copy()
        environment["PIPEDEFECT_OCR_DEVICE"] = "gpu:0"
        self._ocr_process = subprocess.Popen(
            [str(python), "-m", "uvicorn", "ocr_service.app:app", "--host", "127.0.0.1", "--port", "8002", "--workers", "1", "--app-dir", str(self.root)],
            cwd=self.root, env=environment, stdin=subprocess.DEVNULL,
            stdout=self._ocr_log_handle, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    def _ocr_status(self) -> dict[str, Any]:
        if self._ocr_process is None:
            return {"owned": False, "pid": None, "running": False, "exit_code": None}
        exit_code = self._ocr_process.poll()
        return {"owned": True, "pid": self._ocr_process.pid, "running": exit_code is None, "exit_code": exit_code}

    def log_tail(self, lines: int = 80) -> list[str]:
        if not self.log_path.is_file():
            return []
        return self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:]

    def _close_log(self) -> None:
        if self._log_handle is not None:
            self._log_handle.close()
            self._log_handle = None
