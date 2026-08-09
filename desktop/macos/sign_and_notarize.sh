#!/usr/bin/env bash
# Optional codesign + notarize for ElephantTavern.app / .dmg
#
# Env (required for signing):
#   ELEPHANTTAVERN_APPLE_IDENTITY   e.g. "Developer ID Application: OrhoDev (TEAMID)"
# Env (required for notarize):
#   ELEPHANTTAVERN_APPLE_ID         Apple ID email
#   ELEPHANTTAVERN_APPLE_TEAM_ID    10-char Team ID
#   ELEPHANTTAVERN_APPLE_APP_PASSWORD  App-specific password (or use keychain profile)
#   ELEPHANTTAVERN_NOTARY_PROFILE   Optional notarytool keychain profile name
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
APP="${1:-${ROOT}/dist/ElephantTavern.app}"
DMG="${2:-}"

if [[ ! -d "$APP" ]]; then
  echo "Missing app bundle: $APP"
  exit 1
fi

IDENTITY="${ELEPHANTTAVERN_APPLE_IDENTITY:-}"
if [[ -z "$IDENTITY" ]]; then
  echo "ELEPHANTTAVERN_APPLE_IDENTITY not set — skipping codesign."
  exit 0
fi

echo "Codesigning $APP"
# Entitlements: hardened runtime for notarization
ENTITLEMENTS="${ROOT}/desktop/macos/entitlements.plist"
CODESIGN_ARGS=(
  --force
  --deep
  --options runtime
  --timestamp
  --sign "$IDENTITY"
)
if [[ -f "$ENTITLEMENTS" ]]; then
  CODESIGN_ARGS+=(--entitlements "$ENTITLEMENTS")
fi

# Sign nested binaries first (deep should cover, but be explicit on the bundle)
codesign "${CODESIGN_ARGS[@]}" "$APP"
codesign --verify --verbose=2 "$APP"
echo "Codesign OK"

notarize_target() {
  local target="$1"
  local profile="${ELEPHANTTAVERN_NOTARY_PROFILE:-}"
  if [[ -n "$profile" ]]; then
    echo "Notarizing $target via profile $profile"
    xcrun notarytool submit "$target" --keychain-profile "$profile" --wait
  else
    local apple_id="${ELEPHANTTAVERN_APPLE_ID:-}"
    local team="${ELEPHANTTAVERN_APPLE_TEAM_ID:-}"
    local pass="${ELEPHANTTAVERN_APPLE_APP_PASSWORD:-}"
    if [[ -z "$apple_id" || -z "$team" || -z "$pass" ]]; then
      echo "Notary credentials missing — codesigned but not notarized."
      echo "  Set ELEPHANTTAVERN_NOTARY_PROFILE or APPLE_ID + TEAM_ID + APP_PASSWORD"
      return 0
    fi
    echo "Notarizing $target"
    xcrun notarytool submit "$target" \
      --apple-id "$apple_id" \
      --team-id "$team" \
      --password "$pass" \
      --wait
  fi
  xcrun stapler staple "$target"
  echo "Notarized + stapled: $target"
}

# Prefer notarizing the DMG when provided (Gatekeeper-friendly).
if [[ -n "$DMG" && -f "$DMG" ]]; then
  notarize_target "$DMG"
else
  # Zip app for notarytool when no DMG yet
  ZIP="${APP%.app}.zip"
  ditto -c -k --keepParent "$APP" "$ZIP"
  notarize_target "$ZIP"
  rm -f "$ZIP"
fi
