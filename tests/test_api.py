import importlib.util
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace as N
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch


class FakeClient:
    def __init__(self):
        self.actions = []

    def search(self, q, type_):
        return N(
            tracks=N(
                results=[
                    N(id=123, title="Song", artists=[N(name="Artist")], available=True)
                ]
            )
        )

    def users_likes_tracks_add(self, id):
        self.actions.append(("add", id))
        return True

    def users_likes_tracks_remove(self, id):
        self.actions.append(("remove", id))
        return True

    def tracks(self, id):
        return [N(id=123, title="Song", artists=[N(name="Artist")], available=True)]


class APITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        with patch("pathlib.Path.home", return_value=self.root):
            spec = importlib.util.spec_from_file_location(
                "lyapa_test_server", Path(__file__).parents[1] / "app/backend/server.py"
            )
            self.module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.module)
        m = self.module
        m.CLIENT = FakeClient()
        m.STATE.update(status="connected", tracks=[], imported=0)
        m.DOWNLOADS.folder.mkdir(parents=True)
        (m.DOWNLOADS.folder / "sample.mp3").write_bytes(b"0123456789")
        m.DOWNLOADS.entries["sample"] = {"id": "sample", "filename": "sample.mp3"}
        self.server = m.ThreadingHTTPServer(("127.0.0.1", 0), m.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:" + str(self.server.server_port)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.temp.cleanup()

    def request(self, path, body=None, headers=None):
        return urllib.request.urlopen(
            urllib.request.Request(
                self.url + path,
                data=json.dumps(body).encode() if body is not None else None,
                headers={
                    "X-Muzychka-Key": self.module.KEY,
                    "Content-Type": "application/json",
                    **(headers or {}),
                },
            )
        )

    def test_catalogue_recommendations_and_live_like_flags(self):
        m = self.module
        with patch.object(
            m.RECOMMENDATIONS,
            "get",
            return_value=[
                {"provider": "yandex", "providerId": "999", "title": "Not in likes"}
            ],
        ):
            rows = json.load(
                self.request("/api/recommendations?provider=yandex&id=123")
            )["tracks"]
            self.assertEqual(rows[0]["providerId"], "999")
            self.assertFalse(rows[0]["liked"])
            m.STATE["tracks"] = [{"providerId": "999", "likedAt": 123}]
            self.assertTrue(
                json.load(self.request("/api/recommendations?provider=yandex&id=123"))[
                    "tracks"
                ][0]["liked"]
            )
        m.CLIENT = None
        with self.assertRaises(urllib.error.HTTPError) as response:
            self.request("/api/recommendations?provider=yandex&id=123")
        self.assertEqual(response.exception.code, 409)

    def test_saved_session_restores_without_device_login(self):
        m = self.module
        client = N(
            token="fake-test-token",
            init=lambda: client,
            me=N(account=N(display_name="Test", login="test")),
        )
        with (
            patch.object(m, "Client", return_value=client) as factory,
            patch.object(m, "native_event") as event,
        ):
            m.restore_session("fake-test-token", m.GENERATION)
            factory.assert_called_once_with("fake-test-token")
            self.assertEqual(m.STATE["status"], "connected")
            self.assertNotIn(
                "fake-test-token", json.dumps(json.load(self.request("/api/session")))
            )
            event.assert_not_called()
        with patch.object(m, "native_event") as event:
            # POST endpoints without a body follow the native client's wire format.
            request = urllib.request.Request(
                self.url + "/api/logout",
                method="POST",
                headers={"X-Muzychka-Key": m.KEY, "Content-Length": "0"},
            )
            urllib.request.urlopen(request).close()
            event.assert_called_once_with("logout")
            self.assertEqual(m.RESTORE_TOKEN, "")

    def test_expired_session_is_removed_but_network_failure_is_not(self):
        m = self.module
        unauthorized = type("UnauthorizedError", (Exception,), {})
        with (
            patch.object(m, "Client", side_effect=unauthorized()),
            patch.object(m, "native_event") as event,
        ):
            m.restore_session("fake-test-token", m.GENERATION)
            event.assert_called_once_with("expired")
        with (
            patch.object(m, "Client", side_effect=OSError()),
            patch.object(m.time, "sleep"),
            patch.object(m, "native_event") as event,
        ):
            m.restore_session("fake-test-token", m.GENERATION)
            event.assert_not_called()
            self.assertEqual(m.STATE["status"], "offline")

    def test_search_and_single_like(self):
        self.assertEqual(
            json.load(self.request("/api/search?q=song&provider=all"))["tracks"][0][
                "title"
            ],
            "Song",
        )
        for value in (True, False):
            self.assertTrue(
                json.load(
                    self.request(
                        "/api/like", {"provider": "yandex", "id": "123", "liked": value}
                    )
                )["ok"]
            )
        self.assertEqual(
            self.module.CLIENT.actions, [("add", "123"), ("remove", "123")]
        )

    def test_origin_guard(self):
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request("/api/session", headers={"Origin": "https://example.invalid"})
        self.assertEqual(error.exception.code, 403)

    def test_local_media_ranges(self):
        response = self.request(
            "/api/media/local?id=sample&key=" + self.module.KEY,
            headers={"Range": "bytes=2-5"},
        )
        self.assertEqual(response.status, 206)
        self.assertEqual(response.read(), b"2345")

    def test_resolve_local_and_protected_yandex_mime(self):
        m = self.module
        with self.request("/api/playback/resolve?provider=local&id=sample") as response:
            path = json.load(response)["url"]
        with self.request(path) as response:
            self.assertEqual(response.read(), b"0123456789")
        stream = N(url="https://audio.example/test", content_type="audio/mpeg")
        upstream = N(
            status_code=206,
            headers={
                "Content-Type": "application/octet-stream",
                "Content-Length": "4",
                "Content-Range": "bytes 0-3/10",
            },
            iter_content=lambda _: iter([b"0123"]),
        )

        class Response:
            def __enter__(self):
                return upstream

            def __exit__(self, *args):
                pass

        with (
            patch.object(m.STREAMS, "resolve", return_value=stream),
            patch("requests.get", return_value=Response()),
        ):
            with self.request(
                "/api/media/yandex?id=123&key=" + m.KEY, headers={"Range": "bytes=0-3"}
            ) as response:
                self.assertEqual(response.status, 206)
                self.assertEqual(response.headers["Content-Type"], "audio/mpeg")
                self.assertEqual(response.read(), b"0123")

    def test_bad_download_link(self):
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request("/api/download", {"url": "https://example.invalid/a"})
        self.assertEqual(error.exception.code, 400)

    def test_no_bulk_mutation_endpoint(self):
        self.assertNotIn("cleanup_worker", vars(self.module))
        self.assertNotIn("restoration", vars(self.module))
        with self.assertRaises(urllib.error.HTTPError):
            self.request("/api/bulk-delete", {})

    def test_no_credentials_in_session(self):
        data = json.load(self.request("/api/session"))
        for key in ("access_token", "refresh_token", "device_code"):
            self.assertNotIn(key, data)


if __name__ == "__main__":
    unittest.main()
