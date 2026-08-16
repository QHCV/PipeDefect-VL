from pathlib import Path

from app.model_service import NativeModelServiceSupervisor


class FakeProcess:
    pid = 4321

    def poll(self):
        return None


def test_supervisor_uses_single_worker_wsl_fallback(tmp_path: Path, monkeypatch) -> None:
    captured: dict[str, object] = {}

    def fake_popen(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        return FakeProcess()

    monkeypatch.setattr("app.model_service.shutil.which", lambda name: "C:/Windows/System32/wsl.exe")
    monkeypatch.setattr("app.model_service.subprocess.Popen", fake_popen)
    supervisor = NativeModelServiceSupervisor(tmp_path / "workspace", tmp_path / "data")
    pid = supervisor.start(base_model_path="C:/models/base", adapter_path="C:/models/adapter", port=8001)
    command = captured["command"]
    assert pid == 4321
    assert supervisor.launcher == "wsl"
    assert command[-4:] == ["--port", "8001", "--workers", "1"]
    assert "native_model_server.app:app" in command
    assert any("PIPEVISION_BASE_MODEL=/mnt/c/models/base" == item for item in command)
    assert any("PIPEVISION_ADAPTER=/mnt/c/models/adapter" == item for item in command)
