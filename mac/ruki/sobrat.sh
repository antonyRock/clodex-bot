#!/bin/bash
# Собирает и подписывает «Руки mini.app». Подпись постоянная: разрешения macOS не слетают от пересборки.
# Запуск на Mac с ключом подписи: bash sobrat.sh <куда положить>; ставит на Mac mini — postavit.sh
set -euo pipefail
OUT="${1:?куда положить}"; cd "$(dirname "$0")"; APP="$OUT/Руки mini.app"
rm -rf "$APP"; mkdir -p "$APP/Contents/MacOS"
swiftc -O -swift-version 5 -target arm64-apple-macosx26.0 main.swift -o "$APP/Contents/MacOS/RukiMini"
cat > "$APP/Contents/Info.plist" <<'P'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>ru.antonyrock.ruki-mini</string>
<key>CFBundleName</key><string>Руки mini</string>
<key>CFBundleExecutable</key><string>RukiMini</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>0.1</string>
<key>CFBundleVersion</key><string>1</string>
<key>CFBundleDevelopmentRegion</key><string>ru</string>
<key>LSMinimumSystemVersion</key><string>26.0</string>
<key>LSUIElement</key><true/>
<key>NSPhotoLibraryUsageDescription</key><string>Искать снимки и присылать их вам по просьбе.</string>
<key>NSAppleEventsUsageDescription</key><string>Создавать альбомы и удалять снимки в «Фото» после вашей кнопки.</string>
<key>NSRemovableVolumesUsageDescription</key><string>Медиатека «Фото» лежит на внешнем диске.</string>
</dict></plist>
P
cat > "$OUT/ruki.entitlements" <<'P'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>com.apple.security.automation.apple-events</key><true/>
<key>com.apple.security.personal-information.photos-library</key><true/>
</dict></plist>
P
codesign --force --options runtime --entitlements "$OUT/ruki.entitlements" --sign "${RUKI_SIGN:-Apple Development}" "$APP"
codesign --verify --strict "$APP" && echo "Готово: $APP"
