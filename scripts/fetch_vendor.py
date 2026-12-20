#!/usr/bin/env python3
"""Restore verified third-party assets from the manifest."""
import argparse
import contextlib
import hashlib
import http.client
import json
import os
import tempfile
from time import sleep as _sleep
from pathlib import Path, PurePosixPath
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def download(url):
    if not url.startswith('https://'):
        raise ValueError('upstream URL must use HTTPS')
    for attempt in range(3):
        try:
            with urlopen(Request(url, headers={'User-Agent': 'OpenAver vendor fetcher'}), timeout=30) as response:
                return response.read()
        except (OSError, http.client.IncompleteRead, http.client.HTTPException) as exc:
            if attempt == 2:
                raise ValueError(f"{type(exc).__name__}: {exc}") from exc
            _sleep(attempt + 1)
    raise RuntimeError('download failed')


def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix='.vendor-')
    try:
        mask = os.umask(0)
        os.umask(mask)
        os.chmod(name, 0o644 & ~mask)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
        os.replace(name, path)
    finally:
        with contextlib.suppress(OSError):
            os.unlink(name)


def write_cache(cache, upstream_hash, data):
    atomic_write(cache / upstream_hash, data)


def target(root, entry):
    path = PurePosixPath(entry['path'])
    if not entry['path'].startswith('web/static/vendor/') or '..' in path.parts or '\\' in entry['path']:
        raise ValueError('invalid vendor path')
    return root.joinpath(*path.parts)


def local_bytes(entry, data):
    if entry['banner_added'] is True:
        name = 'Alpine.js' if entry['package'] == 'alpinejs' else entry['package']
        banner = f"/*! {name} v{entry['version']} | {entry['license']} License | https://alpinejs.dev | {entry['upstream_url']} */\n"
        return banner.encode('utf-8') + data
    if entry['banner_added'] is not False:
        raise ValueError('invalid banner flag')
    return data


def restore(entry, path, cache):
    upstream_hash = entry['upstream_sha256']
    cache_file = cache / upstream_hash
    data = cache_file.read_bytes() if cache_file.is_file() else None
    if data is None or digest(data) != upstream_hash:
        data = download(entry['upstream_url'])
        if digest(data) != entry['upstream_sha256']:
            raise ValueError('upstream hash mismatch')
        write_cache(cache, upstream_hash, data)
    result = local_bytes(entry, data)
    if digest(result) != entry['local_sha256']:
        raise ValueError('local hash mismatch')
    atomic_write(path, result)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--cache', type=Path, default=Path(os.environ.get('OPENAVER_VENDOR_CACHE', ROOT / '.vendor_cache')))
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args(argv)
    try:
        entries = json.loads((args.root / 'web/static/vendor/manifest.json').read_bytes())['vendor']
        paths = [(entry, target(args.root, entry)) for entry in entries]
        missing, mismatched = [], []
        for entry, path in paths:
            if not path.exists():
                missing.append((entry, path))
            elif digest(path.read_bytes()) != entry['local_sha256']:
                mismatched.append((entry, path))
        if args.check:
            if missing or mismatched:
                print(f'[fetch_vendor] {len(missing)} missing, {len(mismatched)} mismatched -- run: python scripts/fetch_vendor.py')
                for entry, _ in (missing + mismatched)[:5]:
                    print(ascii(entry['path']))
                return 1
            return 0
        for entry, path in mismatched:
            try:
                path.unlink()
            except OSError:
                print(f'[fetch_vendor] cannot remove {ascii(entry["path"])}')
                return 1
        for entry, path in missing + mismatched:
            restore(entry, path, args.cache)
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f'[fetch_vendor] failed: {ascii(str(exc))}')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
