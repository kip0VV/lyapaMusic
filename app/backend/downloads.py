"""One-track SoundCloud link downloads. No account or API credentials."""

import json, threading, time, uuid
from pathlib import Path
from urllib.parse import urlparse
from yt_dlp import YoutubeDL


class DownloadError(Exception):
    pass


class Downloads:
    def __init__(self, folder=None, ffmpeg=None):
        self.folder = Path(folder or Path.home() / "Music" / "lyapa" / "Tracks")
        self.ffmpeg = ffmpeg
        self.lock = threading.RLock()
        self.state = {"status": "idle"}
        self.entries = {}
        self.index = self.folder.parent / "library.json"
        if self.index.exists():
            try:
                for entry in json.loads(self.index.read_text()):
                    path = (self.folder / entry["filename"]).resolve()
                    if path.is_relative_to(self.folder.resolve()) and path.is_file():
                        self.entries[entry["id"]] = entry
            except (ValueError, KeyError, TypeError, OSError):
                pass

    @staticmethod
    def validate(url):
        if not isinstance(url, str) or len(url) > 4096:
            raise DownloadError("Вставьте ссылку на трек SoundCloud")
        url = url.strip()
        parsed = urlparse(url)
        if (
            parsed.scheme not in ("https", "http")
            or parsed.hostname
            not in {
                "soundcloud.com",
                "www.soundcloud.com",
                "m.soundcloud.com",
                "on.soundcloud.com",
                "snd.sc",
            }
            or parsed.username
            or parsed.password
            or parsed.port not in (443, 80, None)
        ):
            raise DownloadError(
                "Нужна ссылка soundcloud.com, on.soundcloud.com или snd.sc"
            )
        if not parsed.path.strip("/"):
            raise DownloadError("Вставьте ссылку на конкретный трек")
        return url

    def start(self, url):
        url = self.validate(url)
        with self.lock:
            if self.state["status"] in {"resolving", "downloading", "processing"}:
                raise DownloadError("Дождитесь текущей загрузки")
            self.state = {"status": "resolving", "percent": 0}
            threading.Thread(target=self.worker, args=(url,), daemon=True).start()
            return dict(self.state)

    def worker(self, url):
        class Quiet:
            def debug(self, *_):
                pass

            def warning(self, *_):
                pass

            def error(self, *_):
                pass

        def progress(data):
            total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
            with self.lock:
                self.state.update(
                    status=(
                        "downloading"
                        if data["status"] == "downloading"
                        else "processing"
                    ),
                    percent=(
                        min(99, round(100 * data.get("downloaded_bytes", 0) / total))
                        if total
                        else 0
                    ),
                )

        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            options = {
                "quiet": True,
                "no_warnings": True,
                "logger": Quiet(),
                "noplaylist": True,
                "socket_timeout": 20,
                "retries": 2,
                "format": "bestaudio/best",
                "outtmpl": str(
                    self.folder / "%(uploader).80s - %(title).140s [sc-%(id)s].%(ext)s"
                ),
                "windowsfilenames": True,
                "trim_file_name": 200,
                "overwrites": False,
                "progress_hooks": [progress],
                "ffmpeg_location": self.ffmpeg,
                "allowed_extractors": ["soundcloud.*"],
                "extract_flat": False,
                "writethumbnail": False,
                "writeinfojson": False,
                "match_filter": lambda info, **_: (
                    "Нужна ссылка на один трек, не на плейлист"
                    if info.get("_type") in ("playlist", "multi_video")
                    else None
                ),
            }
            with YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=False)
                if (
                    not info
                    or info.get("_type") in ("playlist", "multi_video")
                    or "entries" in info
                ):
                    raise DownloadError("Вставьте ссылку на один трек из плейлиста")
                # Refuse paid previews: do not present a short preview as a complete track.
                if info.get("availability") in (
                    "premium_only",
                    "subscriber_only",
                    "needs_auth",
                ):
                    raise DownloadError("Для этого трека нужен доступ SoundCloud")
                if info.get("formats"):
                    info["formats"] = [
                        f
                        for f in info["formats"]
                        if "preview" not in f.get("format_id", "").lower()
                    ]
                    if not info["formats"]:
                        raise DownloadError(
                            "Доступен только короткий фрагмент, полный трек не скачан"
                        )
                info = ydl.process_ie_result(info, download=True)
                path = Path(ydl.prepare_filename(info)).resolve()
                if (
                    not path.is_relative_to(self.folder.resolve())
                    or not path.is_file()
                    or path.stat().st_size == 0
                ):
                    raise DownloadError("Файл не получен")
            asset = "sc-" + str(info["id"])
            entry = {
                "id": asset,
                "filename": path.name,
                "title": info.get("title") or path.stem,
                "artist": info.get("uploader") or "SoundCloud",
                "duration": info.get("duration", 0),
                "added_at": time.time(),
            }
            with self.lock:
                self.entries[asset] = entry
                tmp = self.index.with_suffix(".tmp")
                tmp.write_text(
                    json.dumps(
                        list(self.entries.values()), ensure_ascii=False, indent=2
                    )
                )
                tmp.replace(self.index)
                self.state = {
                    "status": "done",
                    "title": entry["title"],
                    "asset": asset,
                    "percent": 100,
                }
        except DownloadError as exc:
            with self.lock:
                self.state = {"status": "error", "message": str(exc)}
        except Exception:
            with self.lock:
                self.state = {
                    "status": "error",
                    "message": "Не удалось скачать трек. Он может быть приватным, удалённым или недоступным в регионе.",
                }

    def library(self):
        with self.lock:
            return [
                dict(e)
                for e in self.entries.values()
                if (self.folder / e["filename"]).is_file()
            ]

    def path(self, asset):
        with self.lock:
            e = self.entries.get(asset)
        if not e:
            return None
        path = (self.folder / e["filename"]).resolve()
        return (
            path
            if path.is_relative_to(self.folder.resolve()) and path.is_file()
            else None
        )
