"""Trim quiet gaps on a common frame grid. Python 3.9+, FFmpeg 6+."""
import argparse
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile


def probe(path):
    return json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_streams", "-of", "json", path
    ]))["streams"]


def detect(path, level, align):
    result = subprocess.run([
        "ffmpeg", "-nostdin", "-nostats", "-hide_banner", "-i", path,
        "-map", "0:a:0", "-af", f"{align},silencedetect=n={level}dB:d=0.08",
        "-f", "null", "-"
    ], stderr=subprocess.PIPE, check=True)
    log = result.stderr.decode(errors="replace")
    starts = re.findall(r"silence_start: ([0-9.]+)", log)
    ends = re.findall(r"silence_end: ([0-9.]+)", log)
    if len(starts) != len(ends):
        raise ValueError("静音边界不完整")
    return [(float(a), float(b)) for a, b in zip(starts, ends)]


def plan(gaps, fps, frames):
    cuts = []
    for a, b in gaps:
        if b - a < 0.12 - 1e-6:
            continue
        # Only remove whole frames strictly inside the quiet interval.
        start = math.ceil(a * fps)
        stop = min(frames, math.floor(b * fps))
        count = min(stop - start, round((b - a - 0.04) * fps))
        if count > 0:
            first = max(start, min(stop - count, round((a + b) * fps / 2 - count / 2)))
            cuts.append((first, first + count))
    return cuts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--db", type=int, default=-35, choices=range(-60, -19))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    src, dst = args.source.resolve(strict=True), args.output.absolute()
    if dst.exists() or dst.is_symlink() or dst.suffix.lower() != ".mp4":
        parser.error("请指定不存在的 MP4 文件")
    streams = probe(src)
    videos = [s for s in streams if s["codec_type"] == "video"]
    audios = [s for s in streams if s["codec_type"] == "audio"]
    if len(videos) != 1 or len(audios) != 1:
        parser.error("需要单视频轨、单音轨素材")
    video, audio = videos[0], audios[0]
    duration = float(video["duration"])
    if abs(float(video.get("start_time", 0))) > 0.001 or audio["channels"] > 2:
        parser.error("仅支持画面从零开始、单声道或双声道的素材")
    # Container duration may exclude edit lists. Check the decoded timeline.
    end = subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
        "frame=pts_time", "-of", "csv=p=0", src
    ]).strip().splitlines()[-1].split(b",")[0]
    if abs(float(end) - duration) > 0.5:
        parser.error("原片音画终点相差超过半秒，请先检查原片")
    num, den = map(int, video["avg_frame_rate"].split("/"))
    fps = 60 if num / den > 35 else 30
    frames = round(duration * fps)
    samples = 48000 // fps
    align = "aresample=48000:async=1:min_hard_comp=0.025:first_pts=0"
    gaps = detect(src, args.db, align)
    # Bridge short noise spikes only when the entire gap stays near silence.
    quiet = detect(src, args.db + 5, align)
    merged = []
    for start, stop in gaps:
        if (merged and start - merged[-1][1] < 0.06 and
                any(x <= merged[-1][1] and y >= start for x, y in quiet)):
            merged[-1] = (merged[-1][0], stop)
        else:
            merged.append((start, stop))
    cuts = plan(merged, fps, frames)
    left = frames - sum(b - a for a, b in cuts)
    print(json.dumps(dict(fps=fps, frames=frames, cuts=cuts, seconds=left / fps)), flush=True)
    if not cuts:
        print("没有可压缩的停顿，未导出")
        return
    if left < fps or left < frames / 2:
        parser.error("保留不足一秒或一半，疑似电平异常，未导出")
    if args.dry_run:
        return
    # Audio block n spans exactly the same time as video frame n.
    expr = "+".join(f"between(n,{a},{b-1})" for a, b in cuts)
    graph = (
        f"[0:v:0]fps={fps}:start_time=0,tpad=stop_mode=clone:stop=2,"
        f"trim=end_frame={frames},select='not({expr})',setpts=N/({fps}*TB)[v];"
        f"[0:a:0]{align},apad,atrim=end_sample={frames*samples},"
        f"asetnsamples=n={samples},aselect='not({expr})',asetpts=N/SR/TB[a]"
    )
    with tempfile.TemporaryDirectory(dir=dst.parent) as tmp:
        file = Path(tmp) / "cut.mp4"
        script = Path(tmp) / "filters.txt"
        script.write_text(graph, encoding="utf8")
        subprocess.run([
            "ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", src,
            "-filter_complex_script", script, "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart", file
        ], check=True)
        v, a = probe(file)
        if int(v["nb_frames"]) != left or any(
            abs(float(t["duration"]) - left / fps) > 0.002 or
            abs(float(t["start_time"])) > 0.001 for t in (v, a)
        ):
            raise ValueError("音画时间轴校验失败")
        subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", file,
                        "-f", "null", "-"], check=True)
        remaining = detect(file, args.db, align)
        print("最长剩余静音（秒）", max((b-a for a,b in remaining), default=0))
        os.link(file, dst)


if __name__ == "__main__":
    main()
