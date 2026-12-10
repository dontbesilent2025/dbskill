#!/usr/bin/env python3
"""按 plan.json 生成每段卡片页面，运行 HyperFrames 检查，并渲染成 PNG 序列。

用法：render_segments.py <plan.json> <工作目录> [只渲染的段 id ...]
产物：<工作目录>/projects/<id>/index.html，<工作目录>/png/<id>/frame_000001.png …
"""
import json, os, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
HF = os.environ.get("DBS_VIO_HYPERFRAMES", "hyperframes@0.8.181")


def env_with_tools():
    env = dict(os.environ)
    cache = os.environ.get("DBS_VIO_CACHE", os.path.expanduser("~/.cache/dbs-video-info-overlay/tools"))
    probe_dirs = [os.path.join(cache, "node_modules/@ffprobe-installer", d) for d in ("darwin-arm64", "darwin-x64")]
    extra = [os.path.join(cache, "node_modules/ffmpeg-static")] + [d for d in probe_dirs if os.path.isdir(d)]
    env["PATH"] = os.pathsep.join(extra + [env.get("PATH", "")])
    return env


def run(cmd, cwd, env):
    r = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    plan_path, work = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    only = set(sys.argv[3:])
    plan = json.load(open(plan_path, encoding="utf-8"))
    fps = int(round(float(plan.get("fps", 30))))
    env = env_with_tools()
    for seg in plan["segments"]:
        sid = seg["id"]
        if only and sid not in only:
            continue
        proj = os.path.join(work, "projects", sid)
        os.makedirs(proj, exist_ok=True)
        b = subprocess.run([sys.executable, os.path.join(HERE, "build_card.py"), plan_path, sid, proj], capture_output=True, text=True)
        if b.returncode != 0:
            sys.exit((b.stderr or b.stdout).strip() + f"\n✗ {sid}: 卡片生成失败，已停止；改好 plan.json 后重跑")
        code, out = run(["npx", "-y", HF, "lint"], proj, env)
        tail = out.strip().splitlines()[-1] if out.strip() else ""
        if code != 0 or "0 errors" not in out:
            print(out)
            sys.exit(f"{sid}: HyperFrames 检查未通过，先修再渲染")
        png = os.path.join(work, "png", sid)
        if os.path.isdir(png):
            shutil.rmtree(png)  # 只清理工作目录里本脚本生成的序列帧
        code, out = run(["npx", "-y", HF, "render", "--format", "png-sequence", "--fps", str(fps), "--output", png], proj, env)
        frames = len([f for f in os.listdir(png) if f.endswith(".png")]) if os.path.isdir(png) else 0
        expect = int(round(float(seg["duration"]) * fps))
        if code != 0 or abs(frames - expect) > 1:
            print(out[-2000:])
            sys.exit(f"{sid}: 渲染失败或帧数不对（得到 {frames}，应为 {expect}）")
        # 记下这批序列帧对应的卡片描述，拼接时用来核对是否过期
        with open(os.path.join(png, ".spec.json"), "w", encoding="utf-8") as f:
            json.dump({"segment": seg, "width": plan.get("width", 1080), "height": plan.get("height", 1920), "fps": plan.get("fps", 30)}, f, ensure_ascii=False)
        print(f"✓ {sid}: {tail} · {frames} 帧 → {png}")


if __name__ == "__main__":
    main()
