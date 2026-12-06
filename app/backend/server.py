#!/usr/bin/env python3
"""Loopback music API. Credentials only cross the private native parent pipe."""

import json, secrets, threading, time, sys, os, argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from yandex_music import Client
from downloads import Downloads, DownloadError
from media import StreamResolver, PlaybackError
from recommendations import Recommendations

RECOMMENDATIONS = Recommendations()

STREAMS = StreamResolver()

YM_IO = threading.RLock()

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
WEB = ROOT / "web" / "index.html"
DOWNLOADS = Downloads(
    ffmpeg=str(ROOT / "bin" / "ffmpeg") if getattr(sys, "frozen", False) else None
)
KEY = secrets.token_urlsafe(32)
LOCK = threading.RLock()
STATE = {"status": "disconnected"}
CLIENT = None
GENERATION = 0
NATIVE_AUTH = False
RESTORE_TOKEN = ""
PIPE_LOCK = threading.Lock()


def native_event(event, **values):
    # Private parent-child pipe only. Never include these events in HTTP responses.
    if NATIVE_AUTH:
        with PIPE_LOCK:
            print(json.dumps({"event": event, **values}), flush=True)


def connected(generation, client, save=False):
    global CLIENT, RESTORE_TOKEN
    with LOCK:
        if generation != GENERATION:
            return
        account = client.me.account
        CLIENT = client
        RESTORE_TOKEN = client.token
        STATE.clear()
        STATE.update(
            status="connected",
            account=account.display_name or account.login or "Яндекс Музыка",
            likes_status="idle",
            tracks=[],
        )
        if save and client.token:
            native_event("session", token=client.token)


def restore_session(token, generation):
    global CLIENT, RESTORE_TOKEN
    for attempt in range(5):
        with LOCK:
            if generation != GENERATION:
                return
        try:
            client = Client(token).init()
            connected(generation, client)
            return
        except Exception as exc:
            with LOCK:
                if generation != GENERATION:
                    return
                if type(exc).__name__ == "UnauthorizedError":
                    RESTORE_TOKEN = ""
                    CLIENT = None
                    STATE.clear()
                    STATE.update(
                        status="error",
                        message="Яндекс отозвал сессию. Подтвердите вход заново.",
                    )
                    native_event("expired")
                    return
                STATE.update(
                    status="restoring", message="Подключаем сохранённый аккаунт…"
                )
            if attempt < 4:
                time.sleep(min(2**attempt * 2, 20))
    with LOCK:
        if generation == GENERATION:
            STATE.update(
                status="offline",
                message="Нет связи с Яндексом. Сохранённый вход не удалён.",
            )


def read_saved_session():
    global RESTORE_TOKEN
    try:
        command = json.loads(sys.stdin.readline(32768))
        token = command.get("token")
        if not isinstance(token, str) or len(token) > 16000:
            raise ValueError()
    except Exception:
        token = ""
    with LOCK:
        generation = GENERATION
        RESTORE_TOKEN = token
        if not token:
            STATE.clear()
            STATE.update(status="disconnected")
            return
    restore_session(token, generation)


def clean_error(exc):
    # Never return exception text: upstream exceptions may contain credentials.
    name = type(exc).__name__
    return {
        "UnauthorizedError": "Яндекс отклонил сессию. Войдите заново.",
        "NetworkError": "Нет связи с Яндексом. Попробуйте ещё раз.",
        "TimedOutError": "Яндекс не ответил вовремя.",
    }.get(name, "Не удалось завершить запрос к Яндексу. Попробуйте снова.")


def auth_worker(generation):
    global CLIENT
    client = Client()

    def cancelled():
        with LOCK:
            return generation != GENERATION

    def on_code(code):
        url = code.verification_url
        if urlparse(url).scheme != "https" or urlparse(url).hostname not in {
            "ya.ru",
            "id.yandex.ru",
            "id.yandex.com",
            "oauth.yandex.ru",
            "oauth.yandex.com",
            "passport.yandex.ru",
            "passport.yandex.com",
        }:
            raise ValueError("Unexpected verification host")
        with LOCK:
            if not cancelled():
                STATE.update(
                    status="waiting",
                    code=code.user_code,
                    url=url,
                    expires_at=time.time() + code.expires_in,
                )

    try:
        client.device_auth(
            on_code=on_code, should_cancel=cancelled, device_name="lyapa", timeout=600
        )
        if cancelled():
            return
        client.init()
        connected(generation, client, save=True)
    except Exception as exc:
        with LOCK:
            if not cancelled():
                STATE.clear()
                STATE.update(status="error", message=clean_error(exc))


def import_worker(generation, client):
    try:
        likes = client.users_likes_tracks()
        refs = likes.tracks if likes else []
        items = []
        for start in range(0, len(refs), 50):
            with LOCK:
                if generation != GENERATION:
                    return
            batch = refs[start : start + 50]
            result = client.tracks([str(t.id) for t in batch])
            for track in result:
                if not track:
                    continue
                items.append(
                    {
                        "providerId": str(track.id),
                        "title": track.title or "Без названия",
                        "artistIds": [
                            str(a.id)
                            for a in track.artists
                            if getattr(a, "id", None) is not None
                        ],
                        "artist": ", ".join(a.name for a in track.artists)
                        or "Неизвестный артист",
                        "url": "https://music.yandex.ru/track/" + str(track.id),
                        "available": bool(track.available),
                        "liked": True,
                        "likedAt": next(
                            (r.timestamp for r in batch if str(r.id) == str(track.id)),
                            None,
                        ),
                    }
                )
            with LOCK:
                if generation != GENERATION:
                    return
                STATE.update(imported=len(items), total=len(refs))
        with LOCK:
            if generation == GENERATION:
                STATE.update(
                    tracks=items,
                    likes_status="ready",
                    imported=len(items),
                    total=len(refs),
                )
    except Exception as exc:
        with LOCK:
            if generation == GENERATION:
                STATE.update(likes_status="error", message=clean_error(exc))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def headers_common(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")

    def reply(self, value, status=200):
        data = json.dumps(value, ensure_ascii=False).encode()
        self.send_response(status)
        self.headers_common()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(data)

    def host_ok(self):
        return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

    def api_ok(self):
        origin = self.headers.get("Origin")
        return (
            self.host_ok()
            and secrets.compare_digest(self.headers.get("X-Muzychka-Key", ""), KEY)
            and (not origin or origin == f"http://127.0.0.1:{self.server.server_port}")
        )

    def send_media_file(self, path):
        import mimetypes

        size = path.stat().st_size
        start = 0
        end = size - 1
        value = self.headers.get("Range", "")
        if value:
            import re

            match = re.fullmatch(r"bytes=(\d*)-(\d*)", value)
            if not match:
                return self.reply({"error": "Invalid range"}, 416)
            if match[1]:
                start = int(match[1])
                end = min(int(match[2]) if match[2] else end, end)
            elif match[2]:
                start = max(0, size - int(match[2]))
            if start > end or start >= size:
                return self.reply({"error": "Invalid range"}, 416)
        self.send_response(206 if value else 200)
        self.headers_common()
        self.send_header(
            "Content-Type",
            mimetypes.guess_type(path.name)[0] or "application/octet-stream",
        )
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if value:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        try:
            with path.open("rb") as f:
                f.seek(start)
                remaining = end - start + 1
                while remaining:
                    chunk = f.read(min(65536, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        if not self.host_ok():
            return self.reply({"error": "Forbidden"}, 403)
        parsed = urlparse(self.path)
        if parsed.path == "/api/downloads":
            if not self.api_ok():
                return self.reply({"error": "Forbidden"}, 403)
            return self.reply(
                {"download": DOWNLOADS.state, "library": DOWNLOADS.library()}
            )
        if parsed.path == "/api/recommendations":
            if not self.api_ok():
                return self.reply({"error": "Forbidden"}, 403)
            if CLIENT is None:
                return self.reply(
                    {"error": "Подключите Яндекс для подбора из каталога."}, 409
                )
            params = parse_qs(parsed.query)
            provider = params.get("provider", ["yandex"])[0]
            track_id = params.get("id", [""])[0]
            if provider not in ("yandex", "local") or (
                provider == "yandex" and not track_id.isdigit()
            ):
                return self.reply({"error": "Неподдерживаемый трек"}, 400)
            title = artist = ""
            if provider == "local":
                item = next(
                    (t for t in DOWNLOADS.library() if str(t["id"]) == track_id), None
                )
                if item is None:
                    return self.reply({"error": "Файл не найден"}, 404)
                title, artist = item.get("title", ""), item.get("artist", "")
            try:
                with YM_IO:
                    rows = RECOMMENDATIONS.get(
                        CLIENT,
                        provider,
                        track_id,
                        title,
                        artist,
                        params.get("sameArtist", ["0"])[0] == "1",
                    )
                with LOCK:
                    liked = {
                        str(t["providerId"]): t.get("likedAt")
                        for t in STATE.get("tracks", [])
                    }
                return self.reply(
                    {
                        "tracks": [
                            {
                                **t,
                                "liked": t["providerId"] in liked,
                                "likedAt": liked.get(t["providerId"]),
                            }
                            for t in rows
                        ]
                    }
                )
            except Exception as exc:
                return self.reply({"error": clean_error(exc)}, 502)
        if parsed.path == "/api/playback/resolve":
            if not self.api_ok():
                return self.reply({"error": "Forbidden"}, 403)
            params = parse_qs(parsed.query)
            provider = params.get("provider", [""])[0]
            track_id = params.get("id", [""])[0]
            if provider == "local":
                if not DOWNLOADS.path(track_id):
                    return self.reply(
                        {"error": "Файл не найден. Возможно, он был перемещён."}, 404
                    )
            elif provider == "yandex" and track_id.isdigit():
                try:
                    with YM_IO:
                        STREAMS.resolve(CLIENT, track_id)
                except PlaybackError as exc:
                    return self.reply({"error": str(exc)}, 409)
            else:
                return self.reply({"error": "Неподдерживаемый трек"}, 400)
            from urllib.parse import urlencode

            path = (
                "/api/media/" + provider + "?" + urlencode({"id": track_id, "key": KEY})
            )
            return self.reply({"url": path})
        if parsed.path == "/api/media/yandex":
            if not self.host_ok() or not secrets.compare_digest(
                parse_qs(parsed.query).get("key", [""])[0], KEY
            ):
                return self.reply({"error": "Forbidden"}, 403)
            track_id = parse_qs(parsed.query).get("id", [""])[0]
            if not track_id.isdigit():
                return self.reply({"error": "Invalid track"}, 400)
            headers_sent = False
            try:
                import requests

                with YM_IO:
                    stream = STREAMS.resolve(CLIENT, track_id)
                headers = {"Accept-Encoding": "identity"}
                if self.headers.get("Range"):
                    headers["Range"] = self.headers["Range"]
                with requests.get(
                    stream.url, headers=headers, stream=True, timeout=30
                ) as media:
                    if media.status_code not in (200, 206):
                        return self.reply(
                            {
                                "error": "Аудиопоток временно недоступен. Выберите трек ещё раз."
                            },
                            502,
                        )
                    self.send_response(media.status_code)
                    self.headers_common()
                    # CDN commonly returns application/octet-stream. WebKit/AVPlayer
                    # must receive the actual audio codec, not that generic MIME type.
                    self.send_header("Content-Type", stream.content_type)
                    for key in ("Content-Length", "Content-Range", "Accept-Ranges"):
                        if media.headers.get(key):
                            self.send_header(key, media.headers[key])
                    self.end_headers()
                    headers_sent = True
                    for chunk in media.iter_content(65536):
                        if chunk:
                            self.wfile.write(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass
            except PlaybackError as exc:
                if not headers_sent:
                    self.reply({"error": str(exc)}, 409)
            except Exception:
                if not headers_sent:
                    self.reply(
                        {"error": "Не удалось получить аудиопоток Яндекса."}, 502
                    )
                else:
                    self.close_connection = True
            return
        if parsed.path == "/api/media/local":
            if not self.host_ok() or not secrets.compare_digest(
                parse_qs(parsed.query).get("key", [""])[0], KEY
            ):
                return self.reply({"error": "Forbidden"}, 403)
            path = DOWNLOADS.path(parse_qs(parsed.query).get("id", [""])[0])
            if not path:
                return self.reply({"error": "Not found"}, 404)
            return self.send_media_file(path)
        if parsed.path == "/api/search":
            if not self.api_ok():
                return self.reply({"error": "Forbidden"}, 403)
            params = parse_qs(parsed.query)
            q = params.get("q", [""])[0][:200]
            provider = params.get("provider", ["all"])[0]
            results = []
            errors = {}
            if q.strip():
                from concurrent.futures import ThreadPoolExecutor

                def ym_search():
                    if CLIENT is None:
                        return []
                    with YM_IO:
                        result = CLIENT.search(q, type_="track")
                    liked = {t["providerId"] for t in STATE.get("tracks", [])}
                    return [
                        {
                            "provider": "yandex",
                            "providerId": str(t.id),
                            "title": t.title,
                            "artist": ", ".join(a.name for a in t.artists),
                            "artistIds": [
                                str(a.id)
                                for a in t.artists
                                if getattr(a, "id", None) is not None
                            ],
                            "url": "https://music.yandex.ru/track/" + str(t.id),
                            "liked": str(t.id) in liked,
                            "available": bool(t.available),
                        }
                        for t in (
                            result.tracks.results if result and result.tracks else []
                        )
                    ]

                jobs = {}
                with ThreadPoolExecutor(max_workers=2) as pool:
                    if provider in ("all", "yandex"):
                        if CLIENT:
                            jobs["yandex"] = pool.submit(ym_search)
                        else:
                            errors["yandex"] = "Подключите Яндекс"
                    for name, job in jobs.items():
                        try:
                            results.extend(
                                {**t, "provider": name} for t in job.result()
                            )
                        except Exception:
                            errors[name] = "Не удалось выполнить поиск"
            return self.reply({"tracks": results, "errors": errors})
        if not self.host_ok():
            return self.reply({"error": "Forbidden"}, 403)
        if self.path == "/":
            data = (
                WEB.read_text()
                .replace(
                    "/*AUTH_BOOTSTRAP*/", "window.MUZYCHKA_KEY=" + json.dumps(KEY) + ";"
                )
                .encode()
            )
            self.send_response(200)
            self.headers_common()
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(data)
            return
        if self.path in ("/app.js", "/app.css"):
            path = WEB.parent / self.path[1:]
            self.send_response(200)
            self.headers_common()
            self.send_header(
                "Content-Type",
                (
                    "text/javascript; charset=utf-8"
                    if self.path.endswith(".js")
                    else "text/css; charset=utf-8"
                ),
            )
            self.end_headers()
            self.wfile.write(path.read_bytes())
            return
        if self.path == "/api/session":
            if not self.api_ok():
                return self.reply({"error": "Forbidden"}, 403)
            with LOCK:
                return self.reply(STATE)
        return self.reply({"error": "Not found"}, 404)

    def do_POST(self):
        global GENERATION, CLIENT, RESTORE_TOKEN
        if not self.api_ok():
            return self.reply({"error": "Forbidden"}, 403)
        if self.path in ("/api/download", "/api/like"):
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length < 0 or length > 8192:
                    return self.reply({"error": "Invalid request"}, 400)
                body = json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError()
                if self.path == "/api/download":
                    return self.reply(DOWNLOADS.start(body.get("url")))
                if self.path == "/api/like":
                    provider = body.get("provider")
                    track_id = str(body.get("id", ""))
                    value = body.get("liked")
                    if not isinstance(value, bool):
                        raise ValueError()
                    if (
                        provider == "yandex"
                        and CLIENT is not None
                        and track_id.isdigit()
                    ):
                        with YM_IO:
                            action = (
                                CLIENT.users_likes_tracks_add
                                if value
                                else CLIENT.users_likes_tracks_remove
                            )
                            if not action(track_id):
                                raise ValueError()
                            if value:
                                t = CLIENT.tracks(track_id)[0]
                                item = {
                                    "providerId": str(t.id),
                                    "title": t.title,
                                    "artist": ", ".join(a.name for a in t.artists),
                                    "artistIds": [
                                        str(a.id)
                                        for a in t.artists
                                        if getattr(a, "id", None) is not None
                                    ],
                                    "url": "https://music.yandex.ru/track/" + str(t.id),
                                    "liked": True,
                                    "likedAt": __import__("datetime")
                                    .datetime.now(__import__("datetime").timezone.utc)
                                    .isoformat(),
                                    "available": bool(t.available),
                                }
                                STATE["tracks"] = [item] + [
                                    x
                                    for x in STATE.get("tracks", [])
                                    if x["providerId"] != track_id
                                ]
                            else:
                                STATE["tracks"] = [
                                    x
                                    for x in STATE.get("tracks", [])
                                    if x["providerId"] != track_id
                                ]
                            STATE["imported"] = len(STATE["tracks"])
                    else:
                        return self.reply({"error": "Подключите сервис"}, 409)
                    return self.reply({"ok": True, "liked": value})
                return self.reply({"error": "Not found"}, 404)
            except DownloadError as exc:
                return self.reply({"error": str(exc)}, 400)
            except Exception:
                return self.reply(
                    {"error": "Изменение не сохранено. Проверьте подключение."}, 400
                )
        if self.headers.get("Content-Length", "0") != "0":
            return self.reply({"error": "No body expected"}, 400)
        with LOCK:
            if self.path == "/api/start":
                if STATE["status"] in {"starting", "waiting", "connected", "restoring"}:
                    return self.reply(STATE)
                GENERATION += 1
                CLIENT = None
                STATE.clear()
                STATE.update(status="starting")
                threading.Thread(
                    target=auth_worker, args=(GENERATION,), daemon=True
                ).start()
            elif self.path == "/api/reconnect":
                if not RESTORE_TOKEN:
                    return self.reply({"error": "Сохранённый вход не найден"}, 409)
                GENERATION += 1
                STATE.update(status="restoring")
                threading.Thread(
                    target=restore_session,
                    args=(RESTORE_TOKEN, GENERATION),
                    daemon=True,
                ).start()
            elif self.path == "/api/logout":
                GENERATION += 1
                RESTORE_TOKEN = ""
                CLIENT = None
                STATE.clear()
                STATE.update(status="disconnected")
                native_event("logout")
            elif self.path == "/api/import":
                if CLIENT is None:
                    return self.reply({"error": "Сначала войдите"}, 409)
                if STATE.get("likes_status") != "loading":
                    STATE.update(likes_status="loading", imported=0)
                    threading.Thread(
                        target=import_worker, args=(GENERATION, CLIENT), daemon=True
                    ).start()
            else:
                return self.reply({"error": "Not found"}, 404)
            return self.reply(STATE)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8768)
    parser.add_argument("--native-auth", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    NATIVE_AUTH = args.native_auth
    if NATIVE_AUTH:
        STATE.update(status="restoring")
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(
        json.dumps(
            {
                "port": server.server_port,
                "url": f"http://127.0.0.1:{server.server_port}/",
                "key": KEY,
            }
        ),
        flush=True,
    )
    if NATIVE_AUTH:
        threading.Thread(target=read_saved_session, daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()
