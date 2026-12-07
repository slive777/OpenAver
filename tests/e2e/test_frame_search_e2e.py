"""Real video decoding and middle-frame capture through the local video route."""
import shutil
import subprocess

import pytest

pytestmark = pytest.mark.e2e


def test_capture_middle_frame(page, base_url, tmp_path):
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        pytest.skip('ffmpeg unavailable; middle-frame decoding requires T9 verification')
    video = tmp_path / 'three-colors.webm'
    subprocess.run([ffmpeg, '-hide_banner', '-loglevel', 'error', '-y',
                    '-f', 'lavfi', '-i', 'color=red:s=320x180:d=1:r=10',
                    '-f', 'lavfi', '-i', 'color=green:s=320x180:d=1:r=10',
                    '-f', 'lavfi', '-i', 'color=blue:s=320x180:d=1:r=10',
                    '-filter_complex', '[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]',
                    '-map', '[v]', '-c:v', 'libvpx', str(video)], check=True)
    data = video.read_bytes()

    def serve(route):
        url = route.request.url
        if 'missing' in url:
            route.fulfill(status=404)
        elif 'unsupported' in url:
            route.fulfill(status=403)
        elif route.request.headers.get('range') == 'bytes=0-0':
            route.fulfill(status=206, body=data[:1], headers={'Content-Range': f'bytes 0-0/{len(data)}', 'Accept-Ranges': 'bytes', 'Content-Type': 'video/webm'})
        else:
            route.fulfill(status=200, body=data, headers={'Accept-Ranges': 'bytes', 'Content-Type': 'video/webm'})

    page.route('**/api/gallery/video**', serve)
    page.goto(f'{base_url}/search')
    result = page.evaluate('''async () => {
        const { captureMidFrame } = await import('/static/js/shared/frame-search.js');
        const frame = await captureMidFrame('colors.webm');
        if (frame.kind !== 'ok') return {kind: frame.kind};
        const bitmap = await createImageBitmap(frame.blob);
        const canvas = document.createElement('canvas');
        canvas.width = bitmap.width; canvas.height = bitmap.height;
        const ctx = canvas.getContext('2d'); ctx.drawImage(bitmap, 0, 0);
        const pixel = Array.from(ctx.getImageData(Math.floor(canvas.width / 2), Math.floor(canvas.height / 2), 1, 1).data);
        return {kind: frame.kind, width: canvas.width, height: canvas.height, pixel,
            unsupported: (await captureMidFrame('unsupported.avi')).kind,
            missing: (await captureMidFrame('missing.webm')).kind};
    }''')
    assert result['kind'] == 'ok'
    assert max(result['width'], result['height']) <= 1280
    red, green, blue, _ = result['pixel']
    assert green > 90 and green > red + 60 and green > blue + 60
    assert result['unsupported'] == 'unsupported'
    assert result['missing'] == 'unreadable'
