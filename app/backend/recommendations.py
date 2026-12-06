"""Read-only catalogue recommendations, independent of the user's liked collection."""

import time
import unicodedata


def normalized(value):
    return " ".join(unicodedata.normalize("NFKC", value or "").casefold().split())


class Recommendations:
    def __init__(self):
        self.cache = {}

    def get(self, client, provider, track_id, title="", artist="", same_artist=False):
        key = (id(client), provider, str(track_id), bool(same_artist))
        cached = self.cache.get(key)
        if cached and cached[0] > time.monotonic():
            return cached[1]
        if provider == "yandex":
            seeds = client.tracks(track_id) or []
            seed = seeds[0] if seeds else None
        else:
            # Local files have no Yandex ID. Match metadata before using a catalogue seed.
            result = client.search(f"{artist} {title}".strip(), type_="track")
            options = result.tracks.results if result and result.tracks else []
            seed = next(
                (
                    t
                    for t in options
                    if normalized(t.title) == normalized(title)
                    and any(normalized(a.name) == normalized(artist) for a in t.artists)
                ),
                None,
            )
        if seed is None:
            return []
        if same_artist:
            page = (
                client.artists_tracks(seed.artists[0].id, page_size=50)
                if seed.artists
                else None
            )
            rows = page.tracks if page else []
        else:
            response = client.tracks_similar(seed.id)
            rows = response.similar_tracks if response else []
        seen = {str(seed.id)}
        result = []
        for track in rows:
            identity = str(track.id)
            if identity in seen or not track.available:
                continue
            seen.add(identity)
            result.append(
                {
                    "provider": "yandex",
                    "providerId": identity,
                    "title": track.title or "Без названия",
                    "artist": ", ".join(a.name for a in track.artists),
                    "artistIds": [str(a.id) for a in track.artists],
                    "url": "https://music.yandex.ru/track/" + identity,
                    "duration": (getattr(track, "duration_ms", None) or 0) / 1000,
                }
            )
            if len(result) >= 50:
                break
        self.cache[key] = (time.monotonic() + 300, result)
        self.cache = {k: v for k, v in self.cache.items() if v[0] > time.monotonic()}
        if len(self.cache) > 24:
            self.cache.pop(next(iter(self.cache)))
        return result
