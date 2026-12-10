import logging
import xml.etree.ElementTree as ET

import pytest

from core.ai_services import post_ingest
from core.cloud_translate import TranslateError
from core.database import Video, VideoRepository, init_db
from core.path_utils import to_file_uri

JP = 'これは日本語のあらすじです。' * 8
ZH = '這是一段完整的中文簡介。' * 8


class Service:
    def __init__(self):
        self.titles = 0
        self.plots = 0
        self.on_plot = lambda: None
        self.title_error = False
        self.plot_error = False
        self.result = ZH

    async def translate_or_raise(self, text, context=None):
        self.titles += 1
        if self.title_error:
            raise ValueError('title')
        return '翻譯後標題'

    async def translate_plot_or_raise(self, text, context=None):
        self.plots += 1
        self.on_plot()
        if self.plot_error:
            raise TranslateError('unreachable', None, 'test', 'plot')
        return self.result


def setup_case(tmp_path, monkeypatch, *, title='日本語のタイトル', original=None, plot=JP, has_plot=True, original_plot=''):
    db = tmp_path / 'test.db'
    init_db(db)
    mp4 = tmp_path / 'AI-001.mp4'
    mp4.write_bytes(b'x')
    nfo = mp4.with_suffix('.nfo')
    root = ET.Element('movie')
    for key, value in [('title', title), ('num', 'AI-001'), ('plot', plot)]:
        ET.SubElement(root, key).text = value
    if original_plot:
        ET.SubElement(root, 'originalplot').text = original_plot
    ET.ElementTree(root).write(nfo, encoding='utf-8')
    uri = to_file_uri(str(mp4))
    repo = VideoRepository(db)
    repo.upsert(Video(path=uri, number='AI-001', title=title, original_title=title if original is None else original, nfo_mtime=1.0, has_plot=has_plot))
    cfg = {'translate': {'enabled': True}, 'general': {'locale': 'zh-TW'}, 'gallery': {}, 'ai_services': {}}
    svc = Service()
    monkeypatch.setattr(post_ingest, 'load_config', lambda: cfg)
    monkeypatch.setattr(post_ingest, 'VideoRepository', lambda: repo)
    monkeypatch.setattr(post_ingest, 'create_translate_service', lambda *args: svc)
    monkeypatch.setattr(post_ingest, '_submit', lambda item, job: job())
    return uri, repo, nfo, cfg, svc


def entry(uri, route='scrape_single', **kwargs):
    post_ingest.run_after_ingest(uri, route=route, skip_faces=True, **kwargs)


def fields(nfo):
    root = ET.parse(nfo).getroot()
    return root.findtext('title'), root.findtext('plot'), root.findtext('originalplot')


@pytest.mark.parametrize('change', ['nfo', 'db'])
def test_plot_writeback_uses_pre_call_snapshot(tmp_path, monkeypatch, caplog, change):
    uri, repo, nfo, cfg, svc = setup_case(tmp_path, monkeypatch)
    def edit():
        if change == 'nfo':
            tree = ET.parse(nfo)
            tree.getroot().find('plot').text = '使用者修改的簡介'
            tree.write(nfo, encoding='utf-8')
        else:
            repo.update_titles(uri, '手動標題', '舊原文', 1.0)
    svc.on_plot = edit
    with caplog.at_level(logging.INFO, logger=post_ingest.logger.name):
        entry(uri)
    assert svc.plots == 1
    title, plot, original = fields(nfo)
    assert original is None
    if change == 'nfo':
        assert plot == '使用者修改的簡介'
        assert title == '[AI-001]翻譯後標題'
        assert not [r for r in caplog.records if r.levelno >= logging.WARNING and '[post_ingest]' in r.message]
    else:
        assert plot == JP and title == '日本語のタイトル'
        assert repo.get_by_path(uri).title == '手動標題'


@pytest.mark.parametrize('failure', ['plot', 'title', 'none'])
def test_title_and_plot_failures_are_isolated(tmp_path, monkeypatch, failure):
    uri, repo, nfo, cfg, svc = setup_case(tmp_path, monkeypatch)
    svc.title_error = failure == 'title'
    svc.plot_error = failure == 'plot'
    entry(uri)
    title, plot, original = fields(nfo)
    assert svc.titles == svc.plots == 1
    assert (title == '[AI-001]翻譯後標題') == (failure != 'title')
    assert (repo.get_by_path(uri).title == '翻譯後標題') == (failure != 'title')
    assert (plot == ZH and original == JP) == (failure != 'plot')


@pytest.mark.parametrize('route', ['scrape_single', 'auto_organize'])
@pytest.mark.parametrize('state', ['translated', 'japanese', 'chinese'])
def test_background_plot_wiring_after_front_stage(tmp_path, monkeypatch, caplog, route, state):
    plot = {'translated': '中文簡介保留ミサキ名字', 'japanese': JP, 'chinese': '中文簡介'}[state]
    uri, repo, nfo, cfg, svc = setup_case(tmp_path, monkeypatch, title='中文標題', plot=plot, original_plot=JP if state == 'translated' else '')
    before = nfo.read_bytes()
    with caplog.at_level(logging.INFO, logger=post_ingest.logger.name):
        entry(uri, route)
        if state == 'japanese':
            assert svc.plots == 1
            assert fields(nfo)[1:] == (ZH, JP)
            entry(uri, route)
        else:
            assert nfo.read_bytes() == before
    assert svc.plots == (1 if state == 'japanese' else 0)
    assert svc.titles == 0
    assert '[post_ingest] translate parts' in caplog.text
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING and '[post_ingest]' in r.message]


@pytest.mark.parametrize('bad', ['I’m unable to translate this content.', '短摘要'])
def test_bad_plot_translation_not_written(tmp_path, monkeypatch, caplog, bad):
    uri, repo, nfo, cfg, svc = setup_case(tmp_path, monkeypatch, title='中文標題')
    svc.result = bad
    with caplog.at_level(logging.WARNING, logger=post_ingest.logger.name):
        entry(uri)
    assert svc.plots == 1
    assert fields(nfo)[1:] == (JP, None)
    assert 'bad_plot_translation' in caplog.text and 'AI-001' in caplog.text


@pytest.mark.parametrize('case', ['A', 'B_false', 'B_none', 'C', 'C_fresh', 'ambiguous'])
def test_title_gate_from_entry(tmp_path, monkeypatch, caplog, case):
    title = '中文標題' if case in ('A', 'ambiguous') else '日本語のタイトル'
    has_plot = {'B_false': False, 'B_none': None}.get(case, True)
    uri, repo, nfo, cfg, svc = setup_case(tmp_path, monkeypatch, title=title, original='古いタイトル' if case == 'C_fresh' else None, has_plot=has_plot)
    if case == 'ambiguous':
        monkeypatch.setattr(post_ingest, 'locate_video_nfo', lambda *args: (None, 'nfo_ambiguous'), raising=False)
    route = 'enrich_rescrape' if case in ('C', 'C_fresh') else 'scrape_single'
    with caplog.at_level(logging.INFO, logger=post_ingest.logger.name):
        entry(uri, route, skip_translate=case == 'C')
    title_runs = case in ('B_false', 'B_none', 'C_fresh')
    plot_runs = case in ('A', 'C', 'C_fresh')
    assert svc.titles == int(title_runs)
    assert svc.plots == int(plot_runs)
    assert fields(nfo)[0] == ('[AI-001]翻譯後標題' if title_runs else title)
    assert repo.get_by_path(uri).title == ('翻譯後標題' if title_runs else title)
    assert fields(nfo)[1] == (ZH if plot_runs else JP)
    if case == 'ambiguous':
        assert not [r for r in caplog.records if r.levelno >= logging.WARNING and '[post_ingest]' in r.message]


@pytest.mark.parametrize('route', ['readonly_scan', 'enrich_first_ingest'])
@pytest.mark.parametrize('state', ['run', 'false', 'none', 'off', 'ja'])
def test_first_ingest_entry_schedules_on_has_plot(tmp_path, monkeypatch, route, state):
    uri, repo, nfo, cfg, svc = setup_case(tmp_path, monkeypatch, title='中文標題', has_plot={'false': False, 'none': None}.get(state, True))
    cfg['translate']['enabled'] = state != 'off'
    cfg['general']['locale'] = 'ja' if state == 'ja' else 'zh-TW'
    before = nfo.read_bytes()
    post_ingest.run_translate_after_first_ingest(uri, route=route)
    assert svc.plots == int(state == 'run')
    assert svc.titles == 0
    if state != 'run':
        assert nfo.read_bytes() == before
