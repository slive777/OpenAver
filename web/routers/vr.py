"""VR listener settings and status."""
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool

from core.config import load_config, mutate_config
from core.loopback import is_loopback_host
from core.platform_info import is_headless_server
from web.lan_listener import get_lan_ip
from web.routers.access import can_edit_access
from web.routers.config import _server_mode_toggle_lock, _vr_sync_config  # noqa: PLC2701 — 共用切換交易
from web.vr_listener import vr_listener

router = APIRouter(prefix='/api/vr', tags=['vr'])


class ModeRequest(BaseModel):
    enabled: StrictBool


def can_edit_vr(request: Request) -> bool:
    if is_headless_server():
        return can_edit_access(request)
    return is_loopback_host(request.client.host if request.client else None)


def _status(request):
    general = load_config().get('general', {})
    available = bool(is_headless_server() or general.get('server_mode'))
    status = vr_listener.status()
    ip = get_lan_ip() if status.port else None
    return {'available': available, 'enabled': bool(general.get('vr_mode')),
            'running': status.running, 'url': f'https://{ip}:{status.port}' if ip and status.port else None,
            'port': status.port, 'error': status.last_error, 'can_edit': can_edit_vr(request)}


def _deny(request):
    if not can_edit_vr(request):
        return JSONResponse({'success': False, 'reason': 'forbidden'}, status_code=403)
    if not (is_headless_server() or load_config().get('general', {}).get('server_mode')):
        return JSONResponse({'success': False, 'reason': 'unavailable'}, status_code=409)
    return None


@router.get('/status')
def status(request: Request):
    return _status(request)


@router.put('/mode')
def mode(body: ModeRequest, request: Request):
    with _server_mode_toggle_lock:
        denied = _deny(request)
        if denied is not None:
            return denied
        mutate_config(lambda cfg: cfg.setdefault('general', {}).update(vr_mode=body.enabled))
        _vr_sync_config()
        return {'success': True, **_status(request)}


@router.post('/port')
def change_port(request: Request):
    with _server_mode_toggle_lock:
        denied = _deny(request)
        if denied is not None:
            return denied
        general = load_config().get('general', {})
        if not general.get('vr_mode'):
            return {'success': False, 'reason': 'not_enabled'}
        old = general.get('vr_port') or vr_listener.port
        vr_listener.stop()
        mutate_config(lambda cfg: cfg.setdefault('general', {}).update(vr_port=None))
        result = vr_listener.start(exclude={old})
        if result.running:
            mutate_config(lambda cfg: cfg.setdefault('general', {}).update(vr_port=result.port))
        return {'success': True, **_status(request)}
