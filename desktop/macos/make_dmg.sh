#!/usr/bin/env bash
# Assemble a macOS .dmg from the PyInstaller .app bundle.
# Prerequisites: PyInstaller build already produced dist/ElephantTavern.app
#
# Env:
#   ET_VERSION                  Version string in DMG name (default 1.0.0)
#   ELEPHANTTAVERN_SIGN_MAC=1   Codesign (+ notarize if Apple notary env set)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
APP="${ROOT}/dist/ElephantTavern.app"
STAGE="${ROOT}/dist/dmg_stage"
OUT_DIR="${ROOT}/dist/installer"
VERSION="${ET_VERSION:-1.0.0}"
ARCH="$(uname -m)"
case "$ARCH" in
  arm64|aarch64) ARCH_TAG="arm64" ;;
  x86_64|amd64) ARCH_TAG="x64" ;;
  *) ARCH_TAG="$ARCH" ;;
esac
DMG_NAME="ElephantTavern-${VERSION}-${ARCH_TAG}.dmg"

if [[ ! -d "$APP" ]]; then
  echo "Missing $APP — run PyInstaller with desktop/elephanttavern.mac.spec first."
  exit 1
fi

if [[ "${ELEPHANTTAVERN_SIGN_MAC:-}" == "1" && -n "${ELEPHANTTAVERN_APPLE_IDENTITY:-}" ]]; then
  ENTITLEMENTS="${ROOT}/desktop/macos/entitlements.plist"
  echo "Codesigning $APP"
  ARGS=(--force --deep --options runtime --timestamp --sign "$ELEPHANTTAVERN_APPLE_IDENTITY")
  if [[ -f "$ENTITLEMENTS" ]]; then
    ARGS+=(--entitlements "$ENTITLEMENTS")
  fi
  codesign "${ARGS[@]}" "$APP"
  codesign --verify --verbose=2 "$APP"
fi

rm -rf "$STAGE"
mkdir -p "$STAGE" "$OUT_DIR"
cp -R "$APP" "$STAGE/"
ln -sf /Applications "$STAGE/Applications"

DMG_PATH="${OUT_DIR}/${DMG_NAME}"
rm -f "$DMG_PATH"

hdiutil create \
  -volname "ElephantTavern" \
  -srcfolder "$STAGE" \
  -ov \
  -format UDZO \
  "$DMG_PATH"

rm -rf "$STAGE"
echo "Created $DMG_PATH"

if [[ "${ELEPHANTTAVERN_SIGN_MAC:-}" == "1" ]]; then
  chmod +x "${ROOT}/desktop/macos/sign_and_notarize.sh"
  # App already signed; this step notarizes the DMG when credentials exist.
  bash "${ROOT}/desktop/macos/sign_and_notarize.sh" "$APP" "$DMG_PATH"
fi
