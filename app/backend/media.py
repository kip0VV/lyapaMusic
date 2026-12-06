"""Resolve playable, unencrypted audio streams without exposing service tokens."""

from dataclasses import dataclass
import time
from urllib.parse import urlparse


class PlaybackError(Exception):
    pass


MIME_TYPES = {
    "mp3": "audio/mpeg",
    "aac": "audio/aac",
    "he-aac": "audio/aac",
    "aac-mp4": "audio/mp4",
    "he-aac-mp4": "audio/mp4",
    "flac": "audio/flac",
    "flac-mp4": "audio/mp4",
}


@dataclass
class Stream:
    url: str
    content_type: str
    expires: float


class StreamResolver:
    def __init__(self):
        self.cache = {}

    def resolve(self, client, track_id, refresh=False):
        if client is None:
            raise PlaybackError("Войдите в Яндекс Музыку заново.")
        key = (id(client), str(track_id))
        cached = self.cache.get(key)
        if not refresh and cached and cached.expires > time.monotonic():
            return cached
        failures = []
        try:
            variants = client.tracks_download_info(track_id) or []
            variants = sorted(
                variants,
                key=lambda x: (x.codec == "mp3", x.bitrate_in_kbps or 0),
                reverse=True,
            )
            for variant in variants:
                if variant.codec not in MIME_TYPES:
                    continue
                try:
                    return self._remember(key, variant.get_direct_link(), variant.codec)
                except Exception as exc:
                    failures.append(type(exc).__name__)
        except Exception as exc:
            failures.append(type(exc).__name__)
        try:
            info = client.tracks_file_info(
                track_id,
                quality="hq",
                codecs=["mp3", "aac-mp4", "aac"],
                transport="raw",
            )
            download = info.download_info if info else None
            if (
                download
                and download.transport == "raw"
                and download.codec in MIME_TYPES
            ):
                return self._remember(key, download.url, download.codec)
        except Exception as exc:
            failures.append(type(exc).__name__)
        if "UnauthorizedError" in failures:
            raise PlaybackError("Яндекс отклонил сессию. Войдите заново.")
        if any(name in failures for name in ("NetworkError", "TimedOutError")):
            raise PlaybackError("Нет ответа от Яндекса. Проверьте соединение.")
        raise PlaybackError(
            "Яндекс не предоставил доступный аудиопоток для этого трека. Проверьте подписку и доступность трека."
        )

    def _remember(self, key, url, codec):
        parsed = urlparse(url)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
        ):
            raise PlaybackError("Яндекс вернул неподдерживаемый адрес аудио.")
        stream = Stream(url, MIME_TYPES[codec], time.monotonic() + 40)
        self.cache[key] = stream
        # Keep only a small number of short-lived signed URLs in memory.
        self.cache = {
            k: v for k, v in self.cache.items() if v.expires > time.monotonic()
        }
        if len(self.cache) > 16:
            self.cache.pop(next(iter(self.cache)))
        return stream
