"""Check native drag hit regions without opening or operating a window."""

from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
source = (root / "app/macos/Lyapa.swift").read_text()
panel = source[
    source.index("final class PlayerPanel:") : source.index("final class AppDelegate:")
]
driver = """
for size in [NSSize(width: 350, height: 245), NSSize(width: 510, height: 630), NSSize(width: 800, height: 700)] {
    let bounds=NSRect(origin:.zero,size:size)
    for flipped in [true,false] {
        let topY:CGFloat=flipped ? 15 : size.height-15
        let bodyY:CGFloat=flipped ? 80 : size.height-80
        precondition(PlayerPanel.isHeaderPoint(NSPoint(x:20,y:topY),bounds:bounds,flipped:flipped))
        precondition(PlayerPanel.isHeaderPoint(NSPoint(x:size.width-120,y:topY),bounds:bounds,flipped:flipped))
        precondition(!PlayerPanel.isHeaderPoint(NSPoint(x:size.width-30,y:topY),bounds:bounds,flipped:flipped),"buttons must remain clickable")
        precondition(!PlayerPanel.isHeaderPoint(NSPoint(x:20,y:bodyY),bounds:bounds,flipped:flipped),"content must not drag")
    }
}
print("PASS native header: compact, search, resized, both coordinate orientations; buttons and body excluded")
"""
with tempfile.TemporaryDirectory(prefix="lyapa-header-") as temporary:
    work = Path(temporary)
    swift = work / "check.swift"
    swift.write_text("import AppKit\n" + panel + driver)
    executable = work / "check"
    subprocess.run(
        ["xcrun", "swiftc", "-framework", "AppKit", str(swift), "-o", str(executable)],
        check=True,
    )
    subprocess.run([str(executable)], check=True)
