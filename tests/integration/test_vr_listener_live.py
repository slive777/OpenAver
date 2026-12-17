import socket
import threading
import time

import httpx
import pytest
import uvicorn

from web.app import app
from web.vr_listener import VrListenerManager


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def manager():
    instance = VrListenerManager()
    yield instance
    if hasattr(instance, "stop"):
        instance.stop()


@pytest.fixture
def http_server():
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port,
                                          lifespan="off", log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 5
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert server.started
        yield f"http://127.0.0.1:{port}/api/health"
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        assert not thread.is_alive()


def test_https_start_stop_cycle_keeps_http_alive(manager, http_server):
    port = free_port()
    url = f"https://127.0.0.1:{port}/api/health"
    with httpx.Client(verify=False, trust_env=False) as client:
        for _ in range(5):
            assert client.get(http_server).status_code == 200
            assert manager.start(port).running
            assert client.get(url).status_code == 200
            assert client.get(http_server).status_code == 200
            manager.stop()
            with pytest.raises(httpx.ConnectError):
                client.get(url)
            assert client.get(http_server).status_code == 200


def test_port_in_use_reports_error_without_leaking(manager):
    with socket.socket() as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen()
        result = manager.start(occupied.getsockname()[1])
        assert not result.running
        assert result.last_error == "port_in_use"
        assert not manager.status().running
        assert manager._thread is None or not manager._thread.is_alive()
    port = free_port()
    assert manager.start(port).running
    with httpx.Client(verify=False, trust_env=False) as client:
        assert client.get(f"https://127.0.0.1:{port}/api/health").status_code == 200
