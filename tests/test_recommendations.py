from types import SimpleNamespace as N
import unittest
from recommendations import Recommendations


def track(id, artist="Artist", available=True):
    return N(
        id=id, title=f"Track {id}", artists=[N(id=10, name=artist)], available=available
    )


class RecommendationTests(unittest.TestCase):
    def test_catalogue_is_not_a_likes_filter_and_is_cached(self):
        calls = []

        def similar(id):
            calls.append(id)
            return N(
                similar_tracks=[track(1), track(2), track(2), track(3, available=False)]
            )

        client = N(tracks=lambda _: [track(1)], tracks_similar=similar)
        service = Recommendations()
        rows = service.get(client, "yandex", "1")
        self.assertEqual([t["providerId"] for t in rows], ["2"])
        self.assertEqual(rows[0]["artistIds"], ["10"])
        self.assertEqual(service.get(client, "yandex", "1"), rows)
        self.assertEqual(calls, [1])

    def test_same_artist_uses_catalogue_discography(self):
        client = N(
            tracks=lambda _: [track(1)],
            artists_tracks=lambda *a, **k: N(tracks=[track(1), track(4)]),
        )
        self.assertEqual(
            Recommendations().get(client, "yandex", "1", same_artist=True)[0][
                "providerId"
            ],
            "4",
        )

    def test_local_file_requires_matching_metadata(self):
        client = N(
            search=lambda *a, **k: N(tracks=N(results=[track(1)])),
            tracks_similar=lambda _: N(similar_tracks=[track(2)]),
        )
        service = Recommendations()
        self.assertEqual(
            service.get(client, "local", "unknown", "Wrong title", "Artist"), []
        )
        self.assertEqual(
            service.get(client, "local", "matched", "Track 1", "Artist")[0][
                "providerId"
            ],
            "2",
        )
