import os
from types import SimpleNamespace

import pytest

from core.path_utils import to_file_uri
from core.video_nfo_locate import observe_output_set, locate_readonly_nfo


@pytest.mark.parametrize('files,cover,nfo,state,base,source', [
    (['a.nfo', 'b.nfo', 'a-poster.jpg'], 'a-poster.jpg', 'a.nfo', 'one', 'a', 'nfo'),
    (['a.nfo', 'b.nfo'], '../outside.jpg', None, 'ambiguous', None, 'refused'),
    (['a.nfo'], None, 'a.nfo', 'one', 'a', 'nfo'),
    (['movie.nfo', 'a.nfo'], None, 'a.nfo', 'one', 'a', 'nfo'),
    (['a.nfo', '._a.nfo'], None, 'a.nfo', 'one', 'a', 'nfo'),
    (['a.NFO'], None, 'a.NFO', 'one', 'a', 'nfo'),
    (['a.nfo', 'b.nfo'], None, None, 'ambiguous', None, 'refused'),
    (['a.nfo', 'a-poster.nfo', 'a-poster.jpg'], 'a-poster.jpg', None, 'ambiguous', None, 'refused'),
    (['new.nfo', 'old.jpg'], 'old.jpg', 'new.nfo', 'one', 'new', 'nfo'),
    (['movie.nfo', 'movie-fanart.jpg'], 'movie-fanart.jpg', 'movie.nfo', 'one', None, 'none'),
    (['movie.nfo', 'a-fanart.jpg'], 'a-fanart.jpg', 'movie.nfo', 'one', 'a', 'cover'),
    (['a.nfo', 'b.nfo'], 'missing.jpg', None, 'ambiguous', None, 'refused'),
    ([], None, None, 'none', None, 'none'),
])
def test_observe_output_set_branches(tmp_path, files, cover, nfo, state, base, source):
    for name in files:
        (tmp_path / name).write_text('data')
    result = observe_output_set(str(tmp_path), str(tmp_path / cover) if cover else None, str(tmp_path))
    assert (result.listing, result.nfo_name, result.nfo_state, result.base, result.base_source) == ('ok', nfo, state, base, source)


@pytest.mark.parametrize('failure,listing,error', [(FileNotFoundError, 'absent', 'no_nfo'), (OSError, 'unreadable', 'nfo_unreadable')])
def test_listing_four_states(tmp_path, monkeypatch, failure, listing, error):
    def fail(_):
        raise failure('unavailable')
    monkeypatch.setattr(os, 'scandir', fail)
    assert observe_output_set(str(tmp_path), None, None).listing == listing
    video = SimpleNamespace(output_dir=to_file_uri(str(tmp_path)), cover_path=None)
    assert locate_readonly_nfo(video, {}, to_file_uri(str(tmp_path))) == (None, error)
