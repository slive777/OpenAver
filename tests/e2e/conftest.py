"""共用 fixtures — e2e 測試層（瀏覽器 + FastAPI server 管理）"""
import socket
import os
import subprocess
import sys
import time
import pytest
from pathlib import Path


def is_port_in_use(port: int) -> bool:
    """檢查 port 是否被占用"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(('localhost', port)) == 0


@pytest.fixture(scope="session")
def ensure_e2e_server():
    """
    確保 E2E 用 API 服務可用（e2e tests 專用，port 8001）

    - 如果 port 8001 已有服務：直接使用（不會關閉）
    - 如果沒有服務：啟動 uvicorn，測試完後關閉
    """
    port = 8001
    started_by_us = False
    process = None

    if not is_port_in_use(port):
        from core import data_root

        repo = Path(__file__).resolve().parents[2]
        raw = (data_root._test_original_data_dir or "").strip()
        root = Path(raw).expanduser() if raw else None
        if root is not None and not root.is_absolute():
            root = repo / root
        if root is None or root.resolve() == (repo / "output").resolve():
            pytest.exit("請設定 OPENAVER_DATA_DIR 為隔離資料夾；資料夾須為空或已定版（.layout.json 和 config.json）。", returncode=1)
        env = os.environ.copy()
        env["OPENAVER_DATA_DIR"] = str(root.resolve())
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "web.app:app", "--port", str(port)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            cwd=str(repo), env=env,
        )
        started_by_us = True
        # 等待服務啟動（最多 15 秒）
        for _ in range(30):
            if is_port_in_use(port):
                break
            time.sleep(0.5)
        else:
            process.terminate()
            process.wait(timeout=5)
            pytest.exit("無法啟動 e2e server（port 8001）；請檢查隔離資料夾是否為空或已定版（.layout.json 和 config.json）。", returncode=1)

    yield f"http://localhost:{port}"

    # 只關閉我們啟動的服務
    if started_by_us and process:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()


@pytest.fixture(scope="session")
def base_url(ensure_e2e_server):
    """提供 e2e 測試用 base URL（http://localhost:8001）"""
    return ensure_e2e_server
