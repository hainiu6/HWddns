#!/usr/bin/env bash
set -euo pipefail

VERSION=0.4.7
REPOSITORY=https://github.com/hainiu6/HWddns
APPLICATIONS="$HOME/Applications"
APP="$APPLICATIONS/HWddns.app"
EXECUTABLE="$APP/Contents/MacOS/HWddns"

if (( $# != 1 )); then
  echo "用法：bash install.sh {install|start|upgrade|uninstall}" >&2
  exit 2
fi

if [[ "$(uname -s)" != Darwin || "$(sysctl -n hw.optional.arm64 2>/dev/null || true)" != 1 ]]; then
  echo "需要搭载 Apple 芯片的 Mac。" >&2
  exit 1
fi

mac_version="$(sw_vers -productVersion)"
if (( ${mac_version%%.*} < 13 )); then
  echo "需要 macOS 13 Ventura 或更新版本。" >&2
  exit 1
fi

start_app() {
  if [[ ! -x "$EXECUTABLE" ]]; then
    echo "请先运行 install 安装 HWddns。" >&2
    return 1
  fi
  open -a "$APP"
  echo "已请求启动 HWddns。请从屏幕顶部菜单栏打开管理面板。"
}

install_app() {
  local stage
  mkdir -p "$APPLICATIONS"
  stage="$(mktemp -d "$APPLICATIONS/.hwddns.XXXXXXXX")"
  (
    set -e
    cleanup() {
      if [[ -e "$stage/previous.app" ]]; then
        echo "旧版应用备份位于：$stage/previous.app" >&2
      else
        rm -rf -- "$stage"
      fi
    }
    trap cleanup EXIT

    curl -fSL --retry 2 "$REPOSITORY/releases/download/macos-v$VERSION/HWddns-macOS-arm64.zip" \
      -o "$stage/HWddns.zip"
    ditto -x -k "$stage/HWddns.zip" "$stage"
    local incoming="$stage/HWddns.app"
    local info="$incoming/Contents/Info.plist"
    [[ -x "$incoming/Contents/MacOS/HWddns" ]]
    [[ "$(plutil -extract CFBundleIdentifier raw "$info")" == io.github.hainiu6.hwddns ]]
    [[ "$(plutil -extract CFBundleShortVersionString raw "$info")" == "$VERSION" ]]
    codesign --verify --deep --strict "$incoming"

    if [[ -e "$APP" || -L "$APP" ]]; then
      "$EXECUTABLE" --stop
      mv "$APP" "$stage/previous.app"
    fi
    if ! mv "$incoming" "$APP"; then
      if [[ -e "$stage/previous.app" ]]; then
        mv -n "$stage/previous.app" "$APP"
      fi
      exit 1
    fi
    if [[ -e "$stage/previous.app" ]]; then
      rm -rf -- "$stage/previous.app"
    fi
    echo "HWddns $VERSION 已安装到 $APP"
  )
  start_app
}

case "$1" in
  install|upgrade) install_app ;;
  start) start_app ;;
  uninstall)
    if [[ -e "$APP" || -L "$APP" ]]; then
      "$EXECUTABLE" --remove
      rm -rf -- "$APP"
    fi
    echo "HWddns 已卸载。配置、任务和日志仍保存在 ~/Library/Application Support/HWddns。"
    ;;
  *)
    echo "用法：bash install.sh {install|start|upgrade|uninstall}" >&2
    exit 2
    ;;
esac
