from _app_sandbox import color_of, jpeg
from core.path_utils import to_file_uri, uri_to_fs_path
from core.scrapers.models import Video


def _found(sid, *sample_images):
    return lambda number: Video(number=number, title=sid, source=sid, sample_images=list(sample_images))


def test_readonly_fetch_samples_skips_no_sample_source_and_stops(client, app_sandbox):
    folder = app_sandbox.folder(readonly=True)
    video = app_sandbox.film(folder / "SONE-205.mp4")
    app_sandbox.sources()  # 唯讀來源更新片庫時會上網查，先全部查無
    assert '"type": "done"' in client.get("/api/gallery/generate").text
    app_sandbox.asked.clear()
    app_sandbox.sources(
        dmm=_found("dmm"),
        javbus=_found("javbus", "https://example.com/jb1.jpg"),
        jav321=_found("jav321", "https://example.com/j321.jpg"),
    )
    app_sandbox.images(lambda url: jpeg("green" if "jb1" in url else "blue"))

    response = client.post("/api/scraper/fetch-samples",
                           json={"file_path": str(video), "number": "SONE-205"})

    assert response.status_code == 200
    assert app_sandbox.asked == [("dmm", "SONE-205"), ("javbus", "SONE-205")]
    assert response.json()["source_used"] == "javbus"
    samples = app_sandbox.repo().get_by_path(to_file_uri(str(video))).sample_images
    assert [color_of(uri_to_fs_path(uri)) for uri in samples] == ["green"]
