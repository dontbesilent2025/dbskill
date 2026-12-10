#!/usr/bin/env bash
# 用法：probe_video.sh <视频> [时间点（秒）...]
# 输出时长、帧率、分辨率、总帧数；给了时间点时，按顺序抽帧拼成一张图（每帧缩到 270 宽，等距 4 倍还原坐标）。
set -eu
source "$(cd "$(dirname "$0")" && pwd)/env.sh"
V="$1"; shift || true
[ -f "$V" ] || { echo "找不到视频：$V" >&2; exit 1; }
info=$(ffprobe -v error -select_streams v:0 -show_entries stream=width,height,r_frame_rate,nb_frames:format=duration -of default=nw=1 "$V")
echo "$info"
dur=$(printf '%s\n' "$info" | awk -F= '/^duration=/{print $2}')
fr=$(printf '%s\n' "$info" | awk -F= '/^r_frame_rate=/{print $2}')
fps=$(python3 -c "n,d='$fr'.split('/');print(round(int(n)/int(d),3))")
echo "fps=$fps"
nb=$(printf '%s\n' "$info" | awk -F= '/^nb_frames=/{print $2}')
if [ -n "$nb" ] && [ "$nb" != "N/A" ]; then echo "frames=$nb   ← 写进 plan.json 的 frames"; else python3 -c "print('frames=%d   ← 按时长估算，写进 plan.json 的 frames' % round($dur*$fps))"; fi
if [ "$#" -gt 0 ]; then
  out="${PROBE_OUT:-$(dirname "$V")}"; tmp=$(mktemp -d)
  i=0; for t in "$@"; do ffmpeg -v error -y -ss "$t" -i "$V" -frames:v 1 -vf "scale=270:-1" "$tmp/$(printf %02d $i).jpg"; i=$((i+1)); done
  ffmpeg -v error -y -i "$tmp/%02d.jpg" -vf "tile=${i}x1" -frames:v 1 "$tmp/sheet.jpg"
  sheet="${PROBE_SHEET:-$tmp/sheet.jpg}"; [ "$sheet" != "$tmp/sheet.jpg" ] && cp "$tmp/sheet.jpg" "$sheet"
  echo "contact_sheet=$sheet"
  echo "顺序：$*（每帧宽 270，坐标乘以 $(python3 -c "print(round(${WIDTH:-1080}/270,3))") 还原到原尺寸）"
fi
