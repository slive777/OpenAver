from _app_sandbox import color_of, jpeg
from core.enricher import fetch_samples_only
from core.scrapers.models import Video


def _found(sid, *sample_images):
    return lambda number: Video(number=number, title=sid, source=sid, sample_images=list(sample_images))


def test_fetch_samples_skips_no_sample_source_and_stops(app_sandbox, tmp_path):
    app_sandbox.sources(
        dmm=_found("dmm"),
        javbus=_found("javbus", "https://example.com/jb1.jpg"),
        jav321=_found("jav321", "https://example.com/j321.jpg"),
    )
    app_sandbox.images(lambda url: jpeg("green" if "jb1" in url else "blue"))
    video = app_sandbox.film(tmp_path / "SONE-205.mp4")

    result = fetch_samples_only(str(video), "SONE-205")

    assert app_sandbox.asked == [("dmm", "SONE-205"), ("javbus", "SONE-205")]
    assert (result.success, result.source_used, result.extrafanart_written) == (True, "javbus", 1)
    assert color_of(tmp_path / "extrafanart" / "fanart1.jpg") == "green"


def test_fetch_samples_all_sources_without_samples_is_success_zero(app_sandbox, tmp_path):
    app_sandbox.sources(dmm=_found("dmm"), javbus=_found("javbus"), jav321=_found("jav321"))
    video = app_sandbox.film(tmp_path / "SONE-205.mp4")

    result = fetch_samples_only(str(video), "SONE-205")

    assert [sid for sid, _ in app_sandbox.asked] == ["dmm", "javbus", "jav321"]
    assert (result.success, result.source_used, result.extrafanart_written) == (True, "dmm", 0)
    assert not result.error
