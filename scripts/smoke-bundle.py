"""Smoke-test the packaged backend with an empty HOME. No accounts or network."""

import json, os, re, subprocess, sys, tempfile, time
from pathlib import Path
from urllib.request import Request, urlopen

app = Path(sys.argv[1] if len(sys.argv) > 1 else "build/lyapa.app").resolve()
with tempfile.TemporaryDirectory(prefix="lyapa-smoke-") as home:
    process = subprocess.Popen(
        [
            str(app / "Contents/Resources/backend/lyapa-backend"),
            "--port",
            "0",
            "--native-auth",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env={"HOME": home, "PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8"},
    )
    try:
        ready = json.loads(process.stdout.readline())
        url = ready["url"]
        html = urlopen(url).read().decode()
        key = json.loads(re.search(r'window.MUZYCHKA_KEY=("[^"]+");', html).group(1))

        assert ready["key"] == key

        def api(path):
            return json.load(
                urlopen(
                    Request(url.rstrip("/") + path, headers={"X-Muzychka-Key": key})
                )
            )

        process.stdin.write('{"token":""}\n')
        process.stdin.flush()
        process.stdin.close()
        deadline = time.monotonic() + 3
        while (
            api("/api/session")["status"] == "restoring" and time.monotonic() < deadline
        ):
            time.sleep(0.05)
        assert api("/api/session")["status"] == "disconnected"
        assert api("/api/downloads")["library"] == []
        assert "lyapa" in html
        assert len(urlopen(url + "app.js").read()) > 1000
        assert len(urlopen(url + "app.css").read()) > 1000
        result = subprocess.run(
            [str(app / "Contents/Resources/backend/_internal/bin/ffmpeg"), "-version"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert result.returncode == 0 and "ffmpeg version" in result.stdout
        assert not list(Path(home).rglob("*.json"))
        print(
            "PASS: packaged backend starts without system Python, native auth pipe, empty session/library, UI resource, bundled FFmpeg"
        )
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
