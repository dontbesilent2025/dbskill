#!/usr/bin/env bash
# 用法：make_preview.sh <最终视频> <透明叠加.mov> <输出目录> [抽帧时间点（秒）...]
# 生成：整条动画_绿幕备用.mp4、叠加效果预览.mp4、抽帧检查.jpg。已存在的文件不覆盖。
set -eu
source "$(cd "$(dirname "$0")" && pwd)/env.sh"
V="$1"; OV="$2"; OUT="$3"; shift 3
for f in "$OUT/整条动画_绿幕备用.mp4" "$OUT/叠加效果预览.mp4" "$OUT/抽帧检查.jpg"; do
  [ -e "$f" ] && { echo "已存在，不覆盖：$f" >&2; exit 3; }
done
dur=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$V")
size=$(ffprobe -v error -select_streams v:0 -show_entries stream=width,height -of csv=s=x:p=0 "$V")
rate=$(ffprobe -v error -select_streams v:0 -show_entries stream=r_frame_rate -of csv=p=0 "$V")
ffmpeg -v error -n -f lavfi -i "color=c=0x00FF00:s=$size:r=$rate:d=$dur" -i "$OV" \
  -filter_complex "[0:v][1:v]overlay=0:0:eof_action=pass[v]" -map "[v]" -c:v libx264 -crf 16 -pix_fmt yuv420p -t "$dur" "$OUT/整条动画_绿幕备用.mp4"
ffmpeg -v error -n -i "$V" -i "$OV" -filter_complex "[0:v][1:v]overlay=0:0:eof_action=pass[v]" \
  -map "[v]" -map '0:a?' -c:v libx264 -crf 23 -pix_fmt yuv420p -c:a aac "$OUT/叠加效果预览.mp4"
if [ "$#" -gt 0 ]; then
  tmp=$(mktemp -d); i=0
  for t in "$@"; do ffmpeg -v error -y -ss "$t" -i "$OUT/叠加效果预览.mp4" -frames:v 1 -vf "scale=360:-1" "$tmp/$(printf %02d $i).jpg"; i=$((i+1)); done
  ffmpeg -v error -n -i "$tmp/%02d.jpg" -vf "tile=${i}x1" -frames:v 1 "$OUT/抽帧检查.jpg"
fi
echo "✓ $OUT/整条动画_绿幕备用.mp4"; echo "✓ $OUT/叠加效果预览.mp4"; [ "$#" -gt 0 ] && echo "✓ $OUT/抽帧检查.jpg（时间点：$*）"
