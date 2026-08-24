#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ANDROID_DIR="$ROOT/android"
SDK_DIR="${ANDROID_SDK_ROOT:-${ANDROID_HOME:-$ROOT/.android-sdk}}"
GRADLE_VERSION="${GRADLE_VERSION:-8.7}"
CMDLINE_VERSION="${CMDLINE_VERSION:-11076708}"
BUILD_TOOLS="${BUILD_TOOLS:-34.0.0}"
PLATFORM="${PLATFORM:-android-34}"

mkdir -p "$SDK_DIR"
export ANDROID_SDK_ROOT="$SDK_DIR"
export ANDROID_HOME="$SDK_DIR"

if [ ! -x "$SDK_DIR/cmdline-tools/latest/bin/sdkmanager" ]; then
  echo "Installing Android command-line tools..."
  tmp="$(mktemp -d)"
  curl --retry 4 --retry-delay 4 -fsSL "https://dl.google.com/android/repository/commandlinetools-linux-${CMDLINE_VERSION}_latest.zip" -o "$tmp/cmdline.zip"
  unzip -q "$tmp/cmdline.zip" -d "$tmp"
  mkdir -p "$SDK_DIR/cmdline-tools/latest"
  cp -R "$tmp/cmdline-tools/"* "$SDK_DIR/cmdline-tools/latest/"
  rm -rf "$tmp"
fi

set +o pipefail
yes | "$SDK_DIR/cmdline-tools/latest/bin/sdkmanager" --sdk_root="$SDK_DIR" --licenses >/dev/null
set -o pipefail

"$SDK_DIR/cmdline-tools/latest/bin/sdkmanager" --sdk_root="$SDK_DIR" \
  "platform-tools" \
  "platforms;$PLATFORM" \
  "build-tools;$BUILD_TOOLS" \
  "ndk;26.1.10909125"

printf 'sdk.dir=%s\n' "$SDK_DIR" > "$ANDROID_DIR/local.properties"

bash "$ROOT/scripts/sync-android-runtime.sh"

GRADLE_DIR="${GRADLE_HOME:-$ROOT/.gradle-dist/gradle-$GRADLE_VERSION}"
if [ ! -x "$GRADLE_DIR/bin/gradle" ]; then
  echo "Installing Gradle $GRADLE_VERSION..."
  mkdir -p "$ROOT/.gradle-dist"
  tmp="$(mktemp -d)"
  curl --retry 4 --retry-delay 4 -fsSL "https://services.gradle.org/distributions/gradle-${GRADLE_VERSION}-bin.zip" -o "$tmp/gradle.zip"
  unzip -q "$tmp/gradle.zip" -d "$ROOT/.gradle-dist"
  rm -rf "$tmp"
fi

cd "$ANDROID_DIR"
"$GRADLE_DIR/bin/gradle" --no-daemon assembleDebug assembleRelease

APK="$ANDROID_DIR/app/build/outputs/apk/debug/app-debug.apk"
RELEASE_APK="$ANDROID_DIR/app/build/outputs/apk/release/app-release-unsigned.apk"
if [ -f "$ANDROID_DIR/app/build/outputs/apk/release/app-release.apk" ]; then
  RELEASE_APK="$ANDROID_DIR/app/build/outputs/apk/release/app-release.apk"
fi
if [ -f "$APK" ]; then
  echo "Debug APK built: $APK"
else
  echo "Gradle finished but debug APK was not found at $APK" >&2
  exit 1
fi
if [ -f "$RELEASE_APK" ]; then
  echo "Release APK built: $RELEASE_APK"
else
  echo "Release APK was not found under android/app/build/outputs/apk/release/" >&2
  exit 1
fi
