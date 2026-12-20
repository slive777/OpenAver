import hashlib
import http.client
import importlib.util
import json
import stat
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location("fetch_vendor", Path(__file__).resolve().parents[2] / "scripts/fetch_vendor.py")
fetch_vendor = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(fetch_vendor)


def _fixture(root):
    entries = []
    bodies = [b'alpine', b'persist', b'plain', b'\xff\x00binary']
    for i, (package, body) in enumerate(zip(['alpinejs', '@alpinejs/persist', 'plain', 'binary'], bodies, strict=True)):
        url = f'https://example.test/{i}'
        banner = f'/*! {"Alpine.js" if package == "alpinejs" else package} v1 | MIT License | https://alpinejs.dev | {url} */\n'.encode() if i < 2 else b''
        entries.append(dict(path=f'web/static/vendor/{i}.bin', package=package, version='1', license='MIT', upstream_url=url, upstream_sha256=hashlib.sha256(body).hexdigest(), local_sha256=hashlib.sha256(banner + body).hexdigest(), banner_added=i < 2))
    vendor = root / 'web/static/vendor'
    vendor.mkdir(parents=True)
    (vendor / 'manifest.json').write_text(json.dumps({'vendor': entries}))
    return entries, bodies


@pytest.mark.parametrize('failure', ['download-upstream', 'download-local', 'cache'])
def test_failure_removes_all_mismatches_before_side_effects(tmp_path, monkeypatch, capsys, failure):
    entries, bodies = _fixture(tmp_path)
    if failure == 'download-local':
        entries[0]['local_sha256'] = '0' * 64
        (tmp_path / 'web/static/vendor/manifest.json').write_text(json.dumps({'vendor': entries}))
    bad = tmp_path / entries[-1]['path']
    bad.write_bytes(b'wrong')
    def download(url):
        assert not bad.exists()
        return b'wrong' if failure == 'download-upstream' else bodies[0]
    def cache(*args):
        assert not bad.exists()
        if failure == 'cache':
            raise OSError('cache failure')
    monkeypatch.setattr(fetch_vendor, 'download', download)
    monkeypatch.setattr(fetch_vendor, 'write_cache', cache)
    assert fetch_vendor.main(['--root', str(tmp_path), '--cache', str(tmp_path / 'cache')]) != 0
    assert not bad.exists()
    if failure.startswith('download-'):
        assert f'{failure.split("-")[1]} hash mismatch' in capsys.readouterr().out
    assert {p.name for p in bad.parent.iterdir()} <= {'manifest.json'} | {Path(e['path']).name for e in entries}


def test_complete_is_offline_and_check_is_read_only(tmp_path, monkeypatch, capsys):
    entries, bodies = _fixture(tmp_path)
    monkeypatch.setattr(fetch_vendor, 'download', lambda url: pytest.fail('network used'))
    for entry, body in zip(entries, bodies, strict=True):
        name = 'Alpine.js' if entry['package'] == 'alpinejs' else entry['package']
        banner = f'/*! {name} v1 | MIT License | https://alpinejs.dev | {entry["upstream_url"]} */\n'.encode() if entry['banner_added'] else b''
        (tmp_path / entry['path']).write_bytes(banner + body)
    args = ['--root', str(tmp_path), '--cache', str(tmp_path / 'cache')]
    assert fetch_vendor.main(args) == 0
    path = tmp_path / entries[0]['path']
    path.write_bytes(b'wrong')
    assert fetch_vendor.main(args + ['--check']) != 0
    assert path.read_bytes() == b'wrong'
    assert '1 mismatched' in capsys.readouterr().out.splitlines()[0]
    assert not (tmp_path / 'cache').exists()
    path.unlink()
    assert fetch_vendor.main(args + ['--check']) != 0
    assert '1 missing, 0 mismatched -- run: python scripts/fetch_vendor.py' in capsys.readouterr().out.splitlines()[0]
    assert not (tmp_path / 'cache').exists()


def test_reconstructs_binary_and_banners(tmp_path, monkeypatch):
    entries, bodies = _fixture(tmp_path)
    monkeypatch.setattr(fetch_vendor, 'download', lambda url: bodies[int(url.rsplit('/', 1)[1])])
    assert fetch_vendor.main(['--root', str(tmp_path), '--cache', str(tmp_path / 'cache')]) == 0
    for entry in entries:
        path = tmp_path / entry['path']
        assert hashlib.sha256(path.read_bytes()).hexdigest() == entry['local_sha256']
        assert stat.S_IMODE(path.stat().st_mode) == 0o644 & ~_umask()


def _umask():
    import os
    mask = os.umask(0)
    os.umask(mask)
    return mask


def test_incomplete_download_retries_and_reports_failure(tmp_path, monkeypatch, capsys):
    _fixture(tmp_path)
    calls = []
    waits = []
    def incomplete(*args, **kwargs):
        calls.append(1)
        raise http.client.IncompleteRead(b'partial')
    monkeypatch.setattr(fetch_vendor, 'urlopen', incomplete)
    monkeypatch.setattr(fetch_vendor, '_sleep', waits.append, raising=False)
    assert fetch_vendor.main(['--root', str(tmp_path), '--cache', str(tmp_path / 'cache')]) == 1
    assert len(calls) == 3
    assert waits == [1, 2]
    assert 'IncompleteRead' in capsys.readouterr().out
