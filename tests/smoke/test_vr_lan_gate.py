import fcntl
import ipaddress
import socket
import struct

import httpx
import pytest

import core.access_auth as access_auth
from web.vr_listener import VrListenerManager


def lan_ip():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        for _, name in socket.if_nameindex():
            try:
                result = fcntl.ioctl(sock.fileno(), 0x8915, struct.pack("256s", name.encode()[:15]))
            except OSError:
                continue
            ip = socket.inet_ntoa(result[20:24])
            if not ipaddress.ip_address(ip).is_loopback:
                return ip
    pytest.fail("找不到本機非 loopback IPv4")


def test_lan_peer_is_not_treated_as_loopback(tmp_path, monkeypatch):
    ip = lan_ip()
    assert not ipaddress.ip_address(ip).is_loopback
    monkeypatch.setattr("core.access_auth.get_db_path", lambda: tmp_path / "auth.db")
    monkeypatch.setattr("web.app.load_config", lambda: {"general": {"server_mode": True}})
    access_auth.reset_state_for_tests()
    access_auth.ensure_schema()
    access_auth.set_auth(True, "1234")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    manager = VrListenerManager()
    try:
        assert manager.start(port).running
        with httpx.Client(verify=False, trust_env=False) as client:
            url = f"https://{ip}:{port}/search"
            # [lint-guard: pytest-justified] HTTP round-trip security fingerprint.
            for headers in ({}, {"X-Forwarded-For": "127.0.0.1"}):
                response = client.get(url, headers=headers)
                assert response.status_code == 200
                assert 'id="v"' in response.text
                assert "OpenAver" not in response.text
            token = access_auth.attempt_pin("1234")
            assert token is not None
            client.cookies.set("sid", token)
            response = client.get(url)
            assert response.status_code == 200
            assert 'id="v"' not in response.text
            monkeypatch.setattr("web.app.load_config", lambda: {"general": {"server_mode": False}})
            assert client.get(url).status_code == 403
    finally:
        if hasattr(manager, "stop"):
            manager.stop()
        access_auth.reset_state_for_tests()
