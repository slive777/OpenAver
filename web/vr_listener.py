"""Independent HTTPS listener for VR clients."""

import threading
import time
from dataclasses import dataclass
from pathlib import Path

import uvicorn

from core.logger import get_logger
from web.lan_listener import lan_listener

logger = get_logger(__name__)
_TLS_DIR = Path(__file__).resolve().parent.parent / "core" / "vr_tls"


@dataclass
class VrStatus:
    running: bool
    port: int | None
    last_error: str | None


class VrListenerManager:
    def __init__(self):
        self._lock = threading.RLock()
        self._operation = threading.RLock()
        self._server = None
        self._thread = None
        self._port = None
        self._last_error = None
        self._app = None
        self._main_port = None

    def wire(self, app, main_port):
        with self._operation:
            self._app = app
            self._main_port = main_port

    @property
    def port(self):
        return self.status().port

    def status(self):
        with self._lock:
            running = bool(self._server and self._thread and self._thread.is_alive()
                           and self._server.started and not self._server.should_exit)
            return VrStatus(running, self._port if running else None, self._last_error)

    def start(self, port: int | None = None) -> VrStatus:
        with self._operation:
            current = self.status()
            if current.running:
                return current
            self.stop()
            try:
                if self._app is None:
                    from web.app import app
                    self._app = app
                candidates = [port] if port is not None else range(8443, 8543)
                for candidate in candidates:
                    if port is None and candidate in (self._main_port, lan_listener.lan_port):
                        continue
                    result = self._start_one(candidate)
                    if result.running or result.last_error != "port_in_use":
                        return result
                return self.status()
            except Exception:
                logger.exception("VR listener startup failed")
                self.stop()
                with self._lock:
                    self._last_error = "bind_failed"
                return self.status()

    def _start_one(self, port):
        config = uvicorn.Config(
            self._app,
            host="0.0.0.0",
            port=port,
            ssl_certfile=str(_TLS_DIR / "vr-cert.pem"),
            ssl_keyfile=str(_TLS_DIR / "vr-key.pem"),
            lifespan="off",
            proxy_headers=False,
            access_log=False,
            log_level="warning",
            timeout_graceful_shutdown=2,
        )
        server = uvicorn.Server(config)
        failed = threading.Event()

        thread = threading.Thread(
            target=self._run, args=(server, failed), daemon=True, name=f"vr-listener-{port}"
        )
        with self._lock:
            self._server, self._thread, self._port = server, thread, port
            self._last_error = None
        thread.start()
        deadline = time.monotonic() + 5
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.01)
        if server.started and thread.is_alive():
            return self.status()
        error = "port_in_use" if failed.is_set() else (
            "start_timeout" if thread.is_alive() else "bind_failed"
        )
        self.stop()
        with self._lock:
            self._last_error = error
        return self.status()

    @staticmethod
    def _run(server, failed):
        try:
            server.run()
        except SystemExit:
            failed.set()
        except Exception:
            logger.exception("VR listener thread failed")

    def stop(self):
        with self._operation:
            with self._lock:
                server, thread = self._server, self._thread
                self._server = self._thread = self._port = None
            if server is None:
                return
            self._stop_server(server, thread)

    def _stop_server(self, server, thread):
        server.should_exit = True
        if thread and thread.is_alive():
            thread.join(timeout=5)
            if thread.is_alive():
                server.force_exit = True
                thread.join(timeout=2)
                if thread.is_alive():
                    logger.error("VR listener thread did not stop")

    def sync(self, desired: bool, port: int | None = None) -> VrStatus:
        with self._operation:
            current = self.status()
            if not desired:
                self.stop()
                return self.status()
            if current.running and (port is None or port == current.port):
                return current
            self.stop()
            return self.start(port)


vr_listener = VrListenerManager()


def is_vr_request(request):
    port = vr_listener.port
    server = request.scope.get("server")
    return port is not None and server is not None and server[1] == port
