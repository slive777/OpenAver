import threading
from PIL import Image
from core.actor_avatars import AvatarJob
from core.actor_avatar_queue import ActorAvatarQueue
from core import actress_collect as ac
from core.database.actress import Actress, ActressRepository
from core.database.alias import AliasRepository
from core.database.connection import init_db
def cfg():
    return {'actor_avatars': True, 'external_manager': 'kodi', 'create_folder': True}
def job(path, name='A'):
    return AvatarJob(name, str(path / '.actors'), name + '.jpg')
def photo(path):
    Image.new('RGB', (2, 2)).save(path, 'JPEG')
    return path
def queue(**kw):
    return ActorAvatarQueue(load_cfg=cfg, on_drain=lambda: None, **kw)
def context(tmp_path, monkeypatch):
    db = tmp_path / 'test.db'
    init_db(db)
    repo = ActressRepository(db)
    monkeypatch.setattr(ac, 'ActressRepository', lambda: repo)
    monkeypatch.setattr(ac, 'AliasRepository', lambda: AliasRepository(db))
    monkeypatch.setattr(ac, 'get_local_photo_path', lambda n: (tmp_path / n) if (tmp_path / n).exists() else None)
    monkeypatch.setattr(ac, 'invalidate_actress', lambda n: None)
    return repo
def test_submit_returns_while_fetch_blocked(tmp_path):
    entered, release = threading.Event(), threading.Event()
    def fetch(name):
        entered.set()
        assert release.wait(5)
    q = queue(collect=lambda n, fetch: (fetch(n), ac.CollectOutcome('no_data'))[1], fetch=fetch)
    try:
        q.submit([job(tmp_path)])
        assert entered.wait(2)
    finally:
        release.set()
        assert q.wait_idle(5)
def test_same_name_fetched_once_all_destinations_filled_and_throttled(tmp_path):
    entered, release = threading.Event(), threading.Event()
    calls, sleeps = [], []
    src = photo(tmp_path / 'source.jpg')
    def fetch(name):
        calls.append(name)
        if len(calls) == 1:
            entered.set()
            assert release.wait(5)
        return src
    def collect(name, fetch):
        return ac.CollectOutcome('collected', fetch(name))
    q = queue(collect=collect, fetch=fetch, sleep=sleeps.append, clock=lambda: 0, interval=2)
    dirs = [tmp_path / str(i) for i in range(4)]
    for d in dirs:
        d.mkdir()
    try:
        q.submit([job(dirs[0])])
        assert entered.wait(2)
        assert sleeps == []
        q.submit([job(dirs[1], 'a'), job(dirs[2]), job(dirs[3], 'B')])
    finally:
        release.set()
        assert q.wait_idle(5)
    assert calls == ['A', 'B']
    assert sleeps == [2]
    for d, name in zip(dirs, ['A', 'a', 'A', 'B']):
        with Image.open(d / '.actors' / (name + '.jpg')) as im:
            assert im.format == 'JPEG'
def test_moved_movie_dir_not_recreated(tmp_path):
    entered, release = threading.Event(), threading.Event()
    src = photo(tmp_path / 'source.jpg')
    movie = tmp_path / 'movie'
    movie.mkdir()
    def collect(name, fetch):
        entered.set()
        assert release.wait(5)
        return ac.CollectOutcome('collected', src)
    q = queue(collect=collect)
    try:
        q.submit([job(movie)])
        assert entered.wait(2)
        movie.rename(tmp_path / 'moved')
        before = {str(p) for p in tmp_path.rglob('*') if p.is_dir()}
    finally:
        release.set()
        assert q.wait_idle(5)
    assert {str(p) for p in tmp_path.rglob('*') if p.is_dir()} == before
def test_one_failure_does_not_stop_worker_and_leaves_no_memory(tmp_path):
    entered, release = threading.Event(), threading.Event()
    calls = []
    src = photo(tmp_path / 'source.jpg')
    def collect(name, fetch):
        calls.append(name)
        if len(calls) == 1:
            entered.set()
            assert release.wait(5)
            raise ValueError('failure')
        return ac.CollectOutcome('collected', src)
    q = queue(collect=collect)
    try:
        q.submit([job(tmp_path)])
        assert entered.wait(2)
        q.submit([job(tmp_path, 'B')])
    finally:
        release.set()
        assert q.wait_idle(5)
    assert (tmp_path / '.actors' / 'B.jpg').exists()
    q.submit([job(tmp_path)])
    assert q.wait_idle(5)
    assert calls == ['A', 'B', 'A']
def test_job_never_overwrites_existing_avatar(tmp_path):
    src = photo(tmp_path / 'source.jpg')
    target = tmp_path / '.actors' / 'A.jpg'
    target.parent.mkdir()
    target.write_bytes(b'existing')
    before = target.read_bytes(), target.stat().st_mtime_ns
    q = queue(collect=lambda n, fetch: ac.CollectOutcome('existing_with_photo', src))
    q.submit([job(tmp_path)])
    assert q.wait_idle(5)
    assert (target.read_bytes(), target.stat().st_mtime_ns) == before
def test_favorite_without_photo_retried_each_time_with_photo_zero_fetch(tmp_path, monkeypatch):
    repo = context(tmp_path, monkeypatch)
    repo.save(Actress(name='A'))
    calls = []
    q = queue(fetch=lambda n: calls.append(n), sleep=lambda n: None)
    for _ in range(2):
        q.submit([job(tmp_path)])
        assert q.wait_idle(5)
    assert calls == ['A', 'A']
    photo(tmp_path / 'A')
    q.submit([job(tmp_path)])
    assert q.wait_idle(5)
    assert calls == ['A', 'A']
    assert (tmp_path / '.actors' / 'A.jpg').exists()
def test_disabling_mid_flight_skips_card_and_file_then_reenable_works(tmp_path, monkeypatch):
    repo = context(tmp_path, monkeypatch)
    enabled = cfg()
    entered, release = threading.Event(), threading.Event()
    def fetch(name):
        entered.set()
        assert release.wait(5)
        return ac.CollectedProfile(name=name)
    q = ActorAvatarQueue(fetch=fetch, load_cfg=lambda: enabled, on_drain=lambda: None, sleep=lambda n: None)
    try:
        q.submit([job(tmp_path)])
        assert entered.wait(2)
        enabled['actor_avatars'] = False
    finally:
        release.set()
        assert q.wait_idle(5)
    assert repo.get_all() == []
    assert not (tmp_path / '.actors').exists()
    enabled['actor_avatars'] = True
    photo(tmp_path / 'A')
    q.submit([job(tmp_path)])
    assert q.wait_idle(5)
    assert len(repo.get_all()) == 1
    assert (tmp_path / '.actors' / 'A.jpg').exists()
