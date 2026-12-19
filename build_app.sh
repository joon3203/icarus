#!/usr/bin/env bash
# 맥 앱 묶기: dist/ICARUS_<버전>_Mac.zip 안에 ICARUS.app 을 만든다. 저장소 루트에서 bash build_app.sh
set -euo pipefail
cd "$(dirname "$0")"
V=$(python3 -c "import mac;print(mac.VERSION)")
rm -rf dist && mkdir -p "dist/ICARUS.app/Contents/MacOS" "dist/ICARUS.app/Contents/Resources/icarus"
sed "s/__VERSION__/$V/g" macapp/Info.plist > dist/ICARUS.app/Contents/Info.plist
cp macapp/ICARUS dist/ICARUS.app/Contents/MacOS/ICARUS && chmod +x dist/ICARUS.app/Contents/MacOS/ICARUS
git ls-files -z | grep -zv '^\(macapp/\|docs/\|\.github/\|build_app.sh\|\.gitignore\)' | xargs -0 -I{} cp --parents {} dist/ICARUS.app/Contents/Resources/icarus/
cp README.md dist/
# files must stay writable: macOS needs it to clear the download flag, and the launcher updates code in place
chmod -R u+rwX,go+rX dist/ICARUS.app && chmod 755 dist/ICARUS.app/Contents/MacOS/ICARUS
(cd dist && zip -qr "ICARUS_${V}_Mac.zip" ICARUS.app README.md)
echo "dist/ICARUS_${V}_Mac.zip"
