#!/usr/bin/env bash
#
# Builds a portable Linux AppImage for Malka.
#
# Requirements:
#   * uv (https://docs.astral.sh/uv/) and the project dependencies
#   * appimagetool — either on PATH or via APPIMAGETOOL=/path/to/appimagetool
#
# The resulting file is written to release/Malka-<version>-x86_64.AppImage.
#
# NOTE: an AppImage cannot bundle glibc. The binary compatibility floor is the
# glibc of the machine that runs this script (PyQt6 6.11+ itself needs >= 2.34).
# Build on the oldest distribution you want to support — e.g. an Ubuntu 22.04
# chroot/container — otherwise the AppImage will refuse to start on older
# systems with "GLIBC_2.xx not found".
set -euo pipefail
cd "$(dirname "$0")"

APPIMAGETOOL="${APPIMAGETOOL:-appimagetool}"
if ! command -v "$APPIMAGETOOL" >/dev/null 2>&1 && [ ! -x "$APPIMAGETOOL" ]; then
    echo "error: appimagetool not found (set APPIMAGETOOL=/path/to/appimagetool)" >&2
    exit 1
fi

VERSION="${VERSION:-$(uv run python -c 'from importlib.metadata import version; print(version("malka"))')}"
echo "Building Malka ${VERSION} AppImage"

rm -rf build dist AppDir release
mkdir -p release

# 1. PyInstaller one-folder bundle (Qt plugins, FFmpeg, resources included).
uv run pyinstaller --noconfirm --clean --distpath dist --workpath build malka_onedir.spec

# 2. AppDir layout.
mkdir -p AppDir/usr/bin AppDir/usr/share/applications \
         AppDir/usr/share/icons/hicolor/256x256/apps
cp -a dist/Malka/. AppDir/usr/bin/
chmod +x AppDir/usr/bin/Malka

cat > AppDir/AppRun <<'SH'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
export APPDIR="$HERE"
exec "$HERE/usr/bin/Malka" "$@"
SH
chmod +x AppDir/AppRun

cat > AppDir/malka.desktop <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=Malka
GenericName=Music Library Organizer
Comment=Personal music library organizer
Exec=Malka
Icon=malka
Terminal=false
Categories=AudioVideo;Audio;Player;Music;
Keywords=music;audio;library;flac;mp3;alac;aac;
StartupWMClass=Malka
DESKTOP
cp AppDir/malka.desktop AppDir/usr/share/applications/malka.desktop

uv run python - <<'PY'
from PIL import Image

Image.open("resources/malka.ico").convert("RGBA").resize(
    (256, 256), Image.Resampling.LANCZOS
).save("AppDir/malka.png", "PNG")
PY
cp AppDir/malka.png AppDir/usr/share/icons/hicolor/256x256/apps/malka.png

# 3. Squash the AppDir into a single executable file.
ARCH=x86_64 VERSION="$VERSION" "$APPIMAGETOOL" AppDir \
    "release/Malka-${VERSION}-x86_64.AppImage"

cd release
sha256sum "Malka-${VERSION}-x86_64.AppImage" > "Malka-${VERSION}-x86_64.AppImage.sha256"
ls -lh
