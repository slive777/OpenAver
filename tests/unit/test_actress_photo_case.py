import os

from core import actress_photo


def test_lookup_hits_case_variant_when_fs_case_insensitive(tmp_path, monkeypatch):
    monkeypatch.setattr(actress_photo, "GFRIENDS_DIR", tmp_path)
    monkeypatch.setattr(actress_photo, "_glob_case_insensitive", lambda: True)
    photo = tmp_path / "ALICE.jpg"
    photo.write_bytes(b"image")
    entry = actress_photo.lookup_scanned_photo(actress_photo.scan_local_photos(), "Alice")
    assert entry == (photo, photo.stat().st_mtime_ns, photo.stat().st_size)


def test_lookup_tiebreak_matches_get_local_photo_path(tmp_path, monkeypatch):
    monkeypatch.setattr(actress_photo, "GFRIENDS_DIR", tmp_path)
    monkeypatch.setattr(actress_photo, "_glob_case_insensitive", lambda: True)
    for name in ("ALICE.jpg", "alice.png"):
        path = tmp_path / name
        path.write_bytes(b"image")
        os.utime(path, ns=(1_000_000_000, 1_000_000_000))
    oracle = max(tmp_path.glob("Alice.*", case_sensitive=False),
                 key=lambda p: (p.stat().st_mtime_ns, p.name))
    scanned = actress_photo.scan_local_photos()
    photos = dict(sorted(scanned.items(), key=lambda item: item[1][0] == oracle))
    assert list(photos.values())[-1][0] == oracle
    assert actress_photo.lookup_scanned_photo(photos, "Alice")[0] == oracle
    older_name = next(path for path in tmp_path.iterdir() if path != oracle)
    os.utime(older_name, ns=(2_000_000_000, 2_000_000_000))
    assert actress_photo.lookup_scanned_photo(actress_photo.scan_local_photos(), "Alice")[0] == older_name


def test_lookup_exact_only_when_fs_case_sensitive(tmp_path, monkeypatch):
    monkeypatch.setattr(actress_photo, "GFRIENDS_DIR", tmp_path)
    monkeypatch.setattr(actress_photo, "_glob_case_insensitive", lambda: False)
    (tmp_path / "ALICE.jpg").write_bytes(b"image")
    assert actress_photo.lookup_scanned_photo(actress_photo.scan_local_photos(), "Alice") is None
    exact = tmp_path / "Alice.jpg"
    exact.write_bytes(b"image")
    assert actress_photo.lookup_scanned_photo(actress_photo.scan_local_photos(), "Alice")[0] == exact
