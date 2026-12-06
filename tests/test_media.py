from types import SimpleNamespace as N
import unittest
from media import PlaybackError, StreamResolver


class MediaTests(unittest.TestCase):
    def test_mp3_preferred_and_cached(self):
        calls = []

        def link():
            calls.append(1)
            return "https://audio.example/track"

        client = N(
            tracks_download_info=lambda _: [
                N(
                    codec="aac",
                    bitrate_in_kbps=320,
                    get_direct_link=lambda: "https://audio.example/aac",
                ),
                N(codec="mp3", bitrate_in_kbps=192, get_direct_link=link),
            ]
        )
        resolver = StreamResolver()
        first = resolver.resolve(client, "123")
        self.assertEqual(first.content_type, "audio/mpeg")
        self.assertIs(first, resolver.resolve(client, "123"))
        self.assertEqual(len(calls), 1)

    def test_falls_back_to_unencrypted_stream(self):
        client = N(
            tracks_download_info=lambda _: [],
            tracks_file_info=lambda *a, **k: N(
                download_info=N(
                    transport="raw", codec="aac-mp4", url="https://audio.example/aac"
                )
            ),
        )
        self.assertEqual(
            StreamResolver().resolve(client, "123").content_type, "audio/mp4"
        )
        client.tracks_file_info = lambda *a, **k: N(
            download_info=N(
                transport="encraw", codec="aac", url="https://audio.example/aac"
            )
        )
        with self.assertRaises(PlaybackError):
            StreamResolver().resolve(client, "123")

    def test_errors_do_not_expose_upstream_details(self):
        def fail(*a, **k):
            raise RuntimeError("private-token-do-not-return")

        client = N(tracks_download_info=fail, tracks_file_info=fail)
        with self.assertRaises(PlaybackError) as error:
            StreamResolver().resolve(client, "123")
        self.assertNotIn("private-token", str(error.exception))
        with self.assertRaises(PlaybackError):
            StreamResolver().resolve(None, "123")
