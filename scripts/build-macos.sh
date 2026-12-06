#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
BUILD_PYTHON="${LYAPA_PYTHON:-python3}"
VERSION="0.1.2"
ARCH="$(uname -m)"
if [[ "$ARCH" != "arm64" ]]; then
  echo "This release targets Apple Silicon (arm64)." >&2
  exit 1
fi
mkdir -p build dist build/AppIcon.iconset
for size in 16 32 128 256 512; do
  sips -z "$size" "$size" assets/lyapa-icon.png --out "build/AppIcon.iconset/icon_${size}x${size}.png" >/dev/null
  doubled=$((size * 2))
  sips -z "$doubled" "$doubled" assets/lyapa-icon.png --out "build/AppIcon.iconset/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns build/AppIcon.iconset -o build/AppIcon.icns
FFMPEG_PATH="$("$BUILD_PYTHON" -c 'import imageio_ffmpeg;print(imageio_ffmpeg.get_ffmpeg_exe())')"
"$BUILD_PYTHON" -m PyInstaller --noconfirm --clean --onedir --name lyapa-backend \
  --collect-all yandex_music --collect-all yt_dlp \
  --add-data "$PWD/app/web:web" --add-binary "$FFMPEG_PATH:bin" \
  --distpath build/backend-dist --workpath build/pyinstaller --specpath build \
  app/backend/server.py
# Give the media converter a stable bundled name.
BUNDLED_FFMPEG="build/backend-dist/lyapa-backend/_internal/bin/$(basename "$FFMPEG_PATH")"
mv "$BUNDLED_FFMPEG" build/backend-dist/lyapa-backend/_internal/bin/ffmpeg
APP="build/lyapa.app"
# Build into a fresh staging directory; never copy a user's data directory.
if [[ -e "$APP" ]]; then mv "$APP" "build/lyapa-previous-$(date +%s).app"; fi
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
xcrun swiftc -O -target arm64-apple-macosx14.0 -framework AppKit -framework WebKit -framework Carbon -framework AVFoundation -framework Security app/macos/Lyapa.swift -o "$APP/Contents/MacOS/lyapa"
cp app/macos/Info.plist "$APP/Contents/Info.plist"
cp build/AppIcon.icns "$APP/Contents/Resources/AppIcon.icns"
ditto build/backend-dist/lyapa-backend "$APP/Contents/Resources/backend"
cp THIRD_PARTY_NOTICES.md "$APP/Contents/Resources/THIRD_PARTY_NOTICES.md"
ditto assets/licenses "$APP/Contents/Resources/licenses"
codesign --force --deep --sign - "$APP"
codesign --verify --deep --strict "$APP"
STAGE="build/dmg-stage"
mkdir -p "$STAGE"
if [[ -e "$STAGE/lyapa.app" ]]; then mv "$STAGE/lyapa.app" "build/dmg-previous-$(date +%s).app"; fi
ditto "$APP" "$STAGE/lyapa.app"
if [[ ! -e "$STAGE/Applications" ]]; then ln -s /Applications "$STAGE/Applications"; fi
cp docs/INSTALL-ru.txt "$STAGE/Установка.txt"
DMG="dist/lyapa-${VERSION}-macos-${ARCH}.dmg"
hdiutil create -volname lyapa -srcfolder "$STAGE" -ov -format UDZO "$DMG"
hdiutil verify "$DMG"
(cd dist && shasum -a 256 "$(basename "$DMG")") > "$DMG.sha256"
echo "Built: $DMG"
