#!/usr/bin/env bash
set -euo pipefail

# Build TXHYMeetingSummary macOS .app bundle and .dmg disk image (without bundled models).

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FRONTEND_DIR="$PROJECT_ROOT/frontend"
DESKTOP_DIR="$PROJECT_ROOT/desktop"
BUILD_DIR="$PROJECT_ROOT/build"
DIST_DIR="$PROJECT_ROOT/dist"
PY_WORK_DIR="$BUILD_DIR/pyinstaller_work_mac"
PY_DIST_DIR="$BUILD_DIR/pyinstaller_dist_mac"
SPEC_FILE="$BUILD_DIR/txhy-server.spec"
WAILS_JSON="$DESKTOP_DIR/wails.json"
TAP_SWIFT="$PROJECT_ROOT/scripts/macos/txhy_audio_tap.swift"
MAC_BUILD_DIR="$BUILD_DIR/macos"

PYTHON_EXE="${PYTHON_EXE:-python3}"
ARCH="${ARCH:-$(uname -m)}"
if [[ "$ARCH" == "x86_64" ]]; then
  GO_ARCH="amd64"
else
  GO_ARCH="arm64"
fi
VERSION=""
DMG_NAME=""
SKIP_FRONTEND_BUILD=false
KEEP_WORK_DIRS=false

while [[ $# -gt 0 ]]; do
  case "$1" in
    --python)
      PYTHON_EXE="$2"; shift 2 ;;
    --arch)
      GO_ARCH="$2"; shift 2 ;;
    --version)
      VERSION="$2"; shift 2 ;;
    --dmg-name)
      DMG_NAME="$2"; shift 2 ;;
    --skip-frontend-build)
      SKIP_FRONTEND_BUILD=true; shift ;;
    --keep-work-dirs)
      KEEP_WORK_DIRS=true; shift ;;
    *)
      echo "未知参数: $1" >&2; exit 1 ;;
  esac
done

if [[ -z "$VERSION" ]]; then
  VERSION="$("$PYTHON_EXE" -c "import json; print(json.load(open('$WAILS_JSON', encoding='utf-8'))['info']['productVersion'])")"
fi
DISPLAY_VERSION="${VERSION#v}"
DISPLAY_VERSION="${DISPLAY_VERSION#V}"
if [[ ! "$DISPLAY_VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+ ]]; then
  echo "版本号格式无效: $VERSION" >&2
  exit 1
fi

if [[ -z "$DMG_NAME" ]]; then
  DMG_NAME="TXHYMeetingSummary-v${DISPLAY_VERSION}-darwin-${GO_ARCH}.dmg"
fi
DMG_OUT="$DIST_DIR/$DMG_NAME"

echo "构建 macOS 版本: v$DISPLAY_VERSION ($GO_ARCH) -> $DMG_NAME"

echo "[1/6] 检查工具链..."
"$PYTHON_EXE" -m PyInstaller --version >/dev/null
wails version >/dev/null

if [[ "$SKIP_FRONTEND_BUILD" == "false" ]]; then
  echo "[2/6] 构建 React 前端产物 (frontend/dist)..."
  (cd "$FRONTEND_DIR" && npm run build)
else
  echo "[2/6] 跳过前端构建，复用已有 frontend/dist"
fi

echo "[3/6] 尝试编译 macOS 14.2+ CoreAudio Process Tap 原生助手..."
mkdir -p "$MAC_BUILD_DIR"
rm -f "$MAC_BUILD_DIR/txhy-audio-tap"
if command -v swiftc >/dev/null 2>&1 && [[ -f "$TAP_SWIFT" ]]; then
  SWIFT_TARGET="arm64-apple-macos14.2"
  if [[ "$GO_ARCH" == "amd64" ]]; then
    SWIFT_TARGET="x86_64-apple-macos14.2"
  fi
  if swiftc -O -target "$SWIFT_TARGET" -framework CoreAudio -framework AudioToolbox -o "$MAC_BUILD_DIR/txhy-audio-tap" "$TAP_SWIFT"; then
    chmod +x "$MAC_BUILD_DIR/txhy-audio-tap"
    echo "已生成 CoreAudio Process Tap 助手: $MAC_BUILD_DIR/txhy-audio-tap"
  else
    echo "警告: swiftc 编译 txhy-audio-tap 失败，将回退至 sounddevice + 虚拟声卡模式" >&2
    rm -f "$MAC_BUILD_DIR/txhy-audio-tap"
  fi
else
  echo "未检测到 swiftc，将跳过原生 Process Tap 助手编译（使用 sounddevice + 虚拟声卡模式）"
fi

echo "[4/6] 使用 PyInstaller (--onedir) 打包 Python 后端 Sidecar..."
rm -rf "$PY_WORK_DIR" "$PY_DIST_DIR"
"$PYTHON_EXE" -m PyInstaller --noconfirm --clean --workpath "$PY_WORK_DIR" --distpath "$PY_DIST_DIR" "$SPEC_FILE"
BACKEND_DIR="$PY_DIST_DIR/txhy-server"
if [[ ! -x "$BACKEND_DIR/txhy-server" ]]; then
  echo "未找到 PyInstaller 输出文件: $BACKEND_DIR/txhy-server" >&2
  exit 1
fi

echo "[5/6] 使用 Wails v2 构建 macOS .app..."
(
  cd "$DESKTOP_DIR"
  wails build -clean -platform "darwin/${GO_ARCH}" -ldflags "-X main.buildVersion=$DISPLAY_VERSION"
)

APP_BUNDLE="$DESKTOP_DIR/build/bin/TXHYMeetingSummary.app"
if [[ ! -d "$APP_BUNDLE" ]]; then
  echo "未找到 Wails .app 产物: $APP_BUNDLE" >&2
  exit 1
fi

RESOURCES_BACKEND="$APP_BUNDLE/Contents/Resources/backend"
rm -rf "$RESOURCES_BACKEND"
mkdir -p "$RESOURCES_BACKEND"
cp -R "$BACKEND_DIR/." "$RESOURCES_BACKEND/"
chmod +x "$RESOURCES_BACKEND/txhy-server"

ENTITLEMENTS="$DESKTOP_DIR/build/darwin/entitlements.plist"
SIGN_IDENTITY="${CODESIGN_IDENTITY:--}"
echo "对 .app 执行代码签名 (identity=$SIGN_IDENTITY)..."
if [[ -f "$ENTITLEMENTS" ]]; then
  codesign --force --deep --options runtime --entitlements "$ENTITLEMENTS" --sign "$SIGN_IDENTITY" "$APP_BUNDLE" || \
    codesign --force --deep --sign - "$APP_BUNDLE"
else
  codesign --force --deep --sign "$SIGN_IDENTITY" "$APP_BUNDLE"
fi

echo "[6/6] 生成 macOS .dmg 安装镜像..."
mkdir -p "$DIST_DIR"
STAGE_DIR="$BUILD_DIR/dmg_stage"
rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR"
cp -R "$APP_BUNDLE" "$STAGE_DIR/"
ln -s /Applications "$STAGE_DIR/Applications"
rm -f "$DMG_OUT"
hdiutil create -volname "AI 会议笔记" -srcfolder "$STAGE_DIR" -ov -format UDZO "$DMG_OUT"

if [[ "$KEEP_WORK_DIRS" == "false" ]]; then
  rm -rf "$PY_WORK_DIR" "$STAGE_DIR"
fi

echo "macOS 打包完成！产物位置: $DMG_OUT"
