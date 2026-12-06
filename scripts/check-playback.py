#!/usr/bin/env python3
"""macOS integration check: actual AVPlayer decodes loopback audio without WebKit."""

import importlib.util
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import threading
import wave
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "app/backend"))
with tempfile.TemporaryDirectory(prefix="lyapa-playback-") as temporary:
    work = Path(temporary)
    with patch("pathlib.Path.home", return_value=work):
        spec = importlib.util.spec_from_file_location(
            "playback_server", root / "app/backend/server.py"
        )
        server = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(server)
    folder = server.DOWNLOADS.folder
    folder.mkdir(parents=True)
    with wave.open(str(folder / "fixture.wav"), "wb") as audio:
        audio.setparams((1, 2, 22050, 0, "NONE", "not compressed"))
        audio.writeframes(
            b"".join(
                struct.pack("<h", int(2000 * math.sin(i * 2 * math.pi * 440 / 22050)))
                for i in range(22050 * 3)
            )
        )
    server.DOWNLOADS.entries["fixture"] = {"filename": "fixture.wav"}
    http = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    source = (root / "app/macos/Lyapa.swift").read_text()
    player = source[
        source.index("final class Playback {") : source.index(
            "final class TitleDragView"
        )
    ]
    driver = r"""
let engine = Playback()
engine.baseURL = URL(string: CommandLine.arguments[1])!
engine.key = CommandLine.arguments[2]
engine.player.isMuted = true
let one: [String:Any] = ["id":1,"provider":"local","providerId":"fixture","title":"Fixture 1"]
let two: [String:Any] = ["id":2,"provider":"local","providerId":"fixture","title":"Fixture 2"]
engine.queue = [two]
engine.play(one)
var stage = 0
let deadline = Date().addingTimeInterval(20)
while Date() < deadline {
    RunLoop.main.run(until: Date().addingTimeInterval(0.05))
    if !engine.error.isEmpty { fatalError(engine.error) }
    let state = engine.state
    if stage == 0 && (state["time"] as? Double ?? 0) > 0.3 {
        engine.toggle()
        precondition(engine.player.rate == 0, "pause failed")
        engine.toggle()
        stage = 1
    }
    if stage == 1 && (engine.track["id"] as? Int) == 2 && (state["time"] as? Double ?? 0) > 0.2 {
        precondition(engine.queue.isEmpty, "queue did not advance")
        engine.previous()
        precondition((engine.track["id"] as? Int) == 1, "history failed")
        precondition((engine.queue.first?["id"] as? Int) == 2, "previous lost next track")
        engine.stop()
        precondition(engine.player.currentItem == nil, "stop did not release audio")
        print("PASS native playback: decode, progress, pause/resume, automatic queue, history, stop; no WebKit")
        exit(0)
    }
}
fatalError("Playback timed out at stage \(stage)")
"""
    swift = work / "check.swift"
    swift.write_text("import Foundation\nimport AVFoundation\n" + player + driver)
    executable = work / "check"
    try:
        subprocess.run(
            [
                "xcrun",
                "swiftc",
                "-framework",
                "AVFoundation",
                str(swift),
                "-o",
                str(executable),
            ],
            check=True,
        )
        # Session key is generated for this disposable fixture, never a service credential.
        subprocess.run(
            [str(executable), f"http://127.0.0.1:{http.server_port}/", server.KEY],
            check=True,
            timeout=30,
        )
    finally:
        http.shutdown()
        http.server_close()
