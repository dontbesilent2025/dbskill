#!/usr/bin/env bash
# 检查并准备 dbs-video-info-overlay 需要的工具。
# FFmpeg / FFprobe 通过 npm 安装到固定缓存目录，不改动系统环境。
set -u
CACHE="${DBS_VIO_CACHE:-$HOME/.cache/dbs-video-info-overlay/tools}"
ok=1
say() { printf '%s\n' "$*"; }

if command -v node >/dev/null 2>&1; then
  major=$(node -p 'process.versions.node.split(".")[0]')
  if [ "$major" -ge 22 ]; then say "✓ Node.js $(node -v)"; else say "✗ Node.js 版本过低（需要 22 以上）：$(node -v)"; ok=0; fi
else say "✗ 没有 Node.js"; ok=0; fi

if command -v swift >/dev/null 2>&1; then say "✓ swift"; else say "✗ 没有 swift（需要 Xcode 命令行工具：xcode-select --install）"; ok=0; fi

if [ -d "/Applications/Google Chrome.app" ]; then say "✓ Google Chrome"; else say "✗ 没有 Google Chrome（HyperFrames 渲染需要）"; ok=0; fi

if [ ! -x "$CACHE/node_modules/ffmpeg-static/ffmpeg" ] || [ ! -x "$CACHE/node_modules/@ffprobe-installer/darwin-arm64/ffprobe" ] && [ ! -x "$CACHE/node_modules/@ffprobe-installer/darwin-x64/ffprobe" ]; then
  say "… 安装 FFmpeg 到 $CACHE"
  mkdir -p "$CACHE"
  ( cd "$CACHE" && { [ -f package.json ] || npm init -y >/dev/null; } && npm install ffmpeg-static @ffprobe-installer/ffprobe --no-audit --no-fund >/dev/null 2>&1 )
fi
FF="$CACHE/node_modules/ffmpeg-static/ffmpeg"
if [ -x "$FF" ]; then say "✓ ffmpeg $("$FF" -version | head -1 | cut -d' ' -f3)"; else say "✗ FFmpeg 安装失败"; ok=0; fi
FP=$(ls "$CACHE"/node_modules/@ffprobe-installer/darwin-*/ffprobe 2>/dev/null | head -1)
if [ -n "$FP" ] && "$FP" -version >/dev/null 2>&1; then say "✓ ffprobe"; else say "✗ FFprobe 安装失败或无法运行"; ok=0; fi

if [ "$ok" -eq 1 ]; then say "全部就绪。每个新终端先执行：source \"$(cd "$(dirname "$0")" && pwd)/env.sh\""; exit 0; else exit 1; fi
