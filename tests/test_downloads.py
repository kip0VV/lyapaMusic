import importlib.util, json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from downloads import Downloads, DownloadError


class DownloadTests(unittest.TestCase):
    def test_links(self):
        for url in [
            "https://soundcloud.com/artist/track",
            "https://on.soundcloud.com/abc",
            "https://snd.sc/abc",
        ]:
            self.assertEqual(Downloads.validate(url), url)
        for url in [
            "file:///etc/passwd",
            "https://soundcloud.com.evil.org/x",
            "https://user:pass@soundcloud.com/a/b",
            "https://127.0.0.1/x",
            "https://soundcloud.com:1234/a/b",
            "https://soundcloud.com/",
        ]:
            with self.assertRaises((DownloadError, ValueError)):
                Downloads.validate(url)

    def test_local_files_cannot_escape_folder(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            media = root / "Tracks"
            media.mkdir()
            outside = root / "private.mp3"
            outside.write_bytes(b"private")
            (root / "library.json").write_text(
                json.dumps([{"id": "bad", "filename": "../private.mp3"}])
            )
            downloads = Downloads(media)
            self.assertEqual(downloads.library(), [])
            self.assertIsNone(downloads.path("bad"))

    def test_downloader_records_actual_file(self):
        with tempfile.TemporaryDirectory() as d:
            downloads = Downloads(Path(d) / "Tracks")

            class FakeYDL:
                def __init__(self, options):
                    self.options = options

                def __enter__(self):
                    return self

                def __exit__(self, *_):
                    pass

                def extract_info(self, url, download=False):
                    return {
                        "id": "123",
                        "title": "Example",
                        "uploader": "Artist",
                        "ext": "mp3",
                    }

                def process_ie_result(self, info, download=True):
                    Path(self.prepare_filename(info)).write_bytes(b"test-audio")
                    return info

                def prepare_filename(self, info):
                    return str(downloads.folder / "example.mp3")

            with patch("downloads.YoutubeDL", FakeYDL):
                downloads.worker("https://soundcloud.com/artist/track")
            self.assertEqual(downloads.state["status"], "done")
            self.assertEqual(len(downloads.library()), 1)
            restored = Downloads(downloads.folder)
            self.assertTrue(restored.path("sc-123").is_file())

    def test_playlist_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            downloads = Downloads(Path(d) / "Tracks")

            class Fake:
                def __init__(self, *_):
                    pass

                def __enter__(self):
                    return self

                def __exit__(self, *_):
                    pass

                def extract_info(self, *a, **kw):
                    return {"_type": "playlist", "entries": []}

            with patch("downloads.YoutubeDL", Fake):
                downloads.worker("https://soundcloud.com/artist/sets/album")
            self.assertEqual(downloads.state["status"], "error")
            self.assertEqual(downloads.library(), [])


if __name__ == "__main__":
    unittest.main()
