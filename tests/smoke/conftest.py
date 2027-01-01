"""共用 fixtures — smoke 測試層（外部服務管理）"""
import json
import socket
import shutil
import subprocess
import time
import tempfile
from contextlib import ExitStack
import os
import pytest
import requests as req_lib
from pathlib import Path
from tests.server_data_dir import isolated_data_dir


def is_port_in_use(port: int) -> bool:
    """檢查 port 是否被占用"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(('localhost', port)) == 0


def is_ollama_available() -> bool:
    """檢查 Ollama 服務是否可用"""
    try:
        resp = req_lib.get("http://localhost:11434/api/tags", timeout=3)
        return resp.status_code == 200
    except Exception:
        return False


def is_gemini_configured() -> bool:
    """檢查 Gemini API key 是否已設定"""
    config_path = Path(__file__).parent.parent.parent / "web" / "config.json"
    if not config_path.exists():
        return False
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        api_key = cfg.get("translate", {}).get("gemini", {}).get("api_key", "")
        return bool(api_key and len(api_key) > 10)
    except Exception:
        return False


@pytest.fixture(scope="session")
def ensure_api_server():
    """
    確保 API 服務可用（smoke tests 專用）

    - 如果 port 8000 已有服務：直接使用（不會關閉）
    - 如果沒有服務：啟動 uvicorn，測試完後關閉
    """
    port = 8000
    if is_port_in_use(port):
        yield f"http://localhost:{port}"
        return

    from core import config, data_root

    repo = Path(__file__).resolve().parents[2]
    root = isolated_data_dir(data_root._test_original_data_dir, repo)
    with ExitStack() as stack:
        if root is None:
            root = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="openaver-smoke-")))
            shutil.copy2(config.CONFIG_DEFAULT_PATH, root / config.CONFIG_PATH.name)
            (root / data_root.LAYOUT_MARKER_NAME).write_text(
                json.dumps({"version": data_root.LAYOUT_VERSION, "complete": True}), encoding="utf-8"
            )
        env = os.environ.copy()
        env["OPENAVER_DATA_DIR"] = str(root)
        venv_uvicorn = repo / "venv" / "bin" / "uvicorn"
        process = subprocess.Popen(
            [str(venv_uvicorn), "web.app:app", "--port", str(port)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            cwd=str(repo), env=env,
        )
        try:
            for _ in range(30):
                if is_port_in_use(port):
                    break
                time.sleep(0.5)
            else:
                pytest.skip("無法啟動 API 服務")
            yield f"http://localhost:{port}"
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


# Smoke test skip 條件
def skip_if_no_ollama():
    """Ollama 不可用時 skip"""
    return pytest.mark.skipif(
        not is_ollama_available(),
        reason="Ollama 未啟動（Windows 請開啟 Ollama 應用程式）"
    )


def skip_if_no_gemini():
    """Gemini 未設定時 skip"""
    return pytest.mark.skipif(
        not is_gemini_configured(),
        reason="Gemini API key 未設定（請在設定頁面填入）"
    )
