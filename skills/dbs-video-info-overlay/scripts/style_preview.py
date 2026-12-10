#!/usr/bin/env python3
"""把一段卡片内容用每种风格各出一格，拼成一张带编号的对比图，给用户挑风格。

用法：style_preview.py <plan.json> <segment_id> <输出.jpg> [--frame 底图] [--video 视频 --time 秒] [--styles a,b,c]

--frame  用一张图片做底图（和视频同尺寸）；--video / --time 从视频里抽一帧做底图；都不给时用纯色底。
输出文件已存在时不覆盖。
"""
import argparse, json, math, os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build_card  # noqa: E402
from render_segments import env_with_tools  # noqa: E402

CHROME = os.environ.get("DBS_VIO_CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("plan"); ap.add_argument("segment"); ap.add_argument("out")
    ap.add_argument("--frame"); ap.add_argument("--video"); ap.add_argument("--time", type=float, default=0)
    ap.add_argument("--styles")
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    if os.path.exists(out):
        sys.exit(f"已存在，不覆盖：{out}")
    if not os.path.isfile(CHROME):
        sys.exit(f"没有找到 Google Chrome：{CHROME}")
    plan = json.load(open(a.plan, encoding="utf-8"))
    seg = next((s for s in plan["segments"] if s["id"] == a.segment), None)
    if seg is None:
        sys.exit(f"plan 里没有这一段：{a.segment}")
    styles = a.styles.split(",") if a.styles else list(build_card.STYLES)
    W, H = int(plan.get("width", 1080)), int(plan.get("height", 1920))
    card = seg.get("card", {})
    crop = min(H, int(card.get("top", 220)) + int(card.get("height", 290)) + 300)
    seek = max(0.0, float(seg["duration"]) - 0.3)
    env = env_with_tools()
    work = tempfile.mkdtemp(prefix="vio_preview_")
    bg = None
    if a.frame:
        bg = os.path.abspath(a.frame)
    elif a.video:
        bg = os.path.join(work, "bg.jpg")
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(a.time), "-i", a.video, "-frames:v", "1", bg], env=env, capture_output=True, text=True)
        if r.returncode != 0 or not os.path.isfile(bg):
            sys.exit("抽帧失败：" + r.stderr.strip())
    bg_css = f'url("file://{bg}") top center / {W}px auto no-repeat, #7d766b' if bg else "#7d766b"
    shots, skipped = [], []
    for st in styles:
        if st not in build_card.STYLES:
            sys.exit(f"没有这种风格：{st}")
        no, name, _ = build_card.STYLES[st]
        proj = os.path.join(work, st)
        try:
            build_card.build(plan, dict(seg, style=st), proj)
        except SystemExit as e:
            skipped.append(f"{no:02d} {name}：{e}")
            continue
        page = os.path.join(proj, "index.html")
        t = open(page, encoding="utf-8").read()
        inject = (f'<style>html,body{{width:{W}px;height:{crop + 70}px;overflow:hidden}} #root{{width:{W}px !important;height:{H}px !important;background:{bg_css} !important}}'
                  f'#vio-cap{{position:fixed;left:0;width:{W}px;top:{crop}px;height:70px;background:#111;color:#fff;font:600 38px/70px "PingFang SC",sans-serif;'
                  f'padding-left:28px;box-sizing:border-box;z-index:99}}</style><div id="vio-cap">{no:02d}　{name}</div>'
                  f'<script>addEventListener("load",()=>window.__timelines.main.seek({seek}))</script></body>')
        open(page, "w", encoding="utf-8").write(t.replace("</body>", inject))
        png = os.path.join(work, f"{len(shots):02d}.png")
        subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--allow-file-access-from-files",
                        f"--user-data-dir={os.path.join(work, 'prof')}", f"--window-size={W},{crop + 70}", "--virtual-time-budget=4000",
                        f"--screenshot={png}", "file://" + page], capture_output=True)
        if os.path.isfile(png):
            shots.append(png)
        else:
            skipped.append(f"{no:02d} {name}：截图失败")
    if not shots:
        sys.exit("一格都没生成：\n" + "\n".join(skipped))
    cols = 3 if len(shots) > 4 else min(2, len(shots))
    rows = math.ceil(len(shots) / cols)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    r = subprocess.run(["ffmpeg", "-v", "error", "-n", "-i", os.path.join(work, "%02d.png"), "-vf", f"scale=720:-1,tile={cols}x{rows}:color=0x111111",
                        "-frames:v", "1", "-q:v", "3", out], env=env, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit("拼图失败：" + r.stderr.strip())
    print(f"✓ {out}（{len(shots)} 种风格）")
    for s in skipped:
        print("跳过 " + s)


if __name__ == "__main__":
    main()
