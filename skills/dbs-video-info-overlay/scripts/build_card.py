#!/usr/bin/env python3
"""按 plan.json 里一段的卡片描述，生成 HyperFrames 页面。

风格由 plan 或段里的 style 决定，共 11 种，见 STYLES。字号按内容自动撑满。

用法：build_card.py <plan.json> <segment_id> <项目目录>
      build_card.py --list        列出全部风格
"""
import html, json, os, sys

# style → (编号, 中文名, 排版方式)
STYLES = {
    "label":   (1, "黑条标签", "block"),
    "marker":  (2, "荧光笔手写", "inline"),
    "stamp":   (3, "红印章", "inline"),
    "grid":    (4, "方格纸圆珠笔", "inline"),
    "metro":   (5, "地铁线路", "metro"),
    "receipt": (6, "小票", "inline"),
    "brutal":  (7, "粗框硬阴影", "inline"),
    "chat":    (8, "聊天气泡", "block"),
    "swiss":   (9, "黑底大字", "swiss"),
    "torn":    (10, "撕纸黑条", "block"),
    "doodle":  (11, "Vlog 涂鸦", "inline"),
}

# CSS 字体名 → 本机字体的本地名称（逗号分隔，按顺序取第一个存在的）；可用环境变量换成别的已安装字体
FONTS = {
    "VioSans": os.environ.get("DBS_VIO_FONT_LABEL", "PingFang SC Semibold,PingFangSC-Semibold,PingFang SC"),
    "VioHand": os.environ.get("DBS_VIO_FONT_MARKER", "Hannotate SC Bold,HannotateSC-W7,HanziPen SC Bold,HanziPenSC-W5"),
    "VioPen": os.environ.get("DBS_VIO_FONT_PEN", "HanziPen SC Bold,HanziPenSC-W5,Hannotate SC Bold,HannotateSC-W7"),
    "VioSong": os.environ.get("DBS_VIO_FONT_SONG", "Songti SC Black,STSongti-SC-Black,Songti SC Bold,STSongti-SC-Bold"),
    "VioMono": os.environ.get("DBS_VIO_FONT_MONO", "Menlo Bold,Menlo-Bold"),
}

# 每种风格的参数：main / small 字体、容器左右留白 hpad、上下留白 vpad、行距 gap、
# 节点额外宽 nx、强调节点额外宽 ax、连线类型 link、最大字号 fmax
CFG = {
    "label":   dict(main=["VioSans"], hpad=0, vpad=0, gap=14, nx=52, lx=16, bh=28, rot=1),
    "torn":    dict(main=["VioSong"], small=["VioSans"], hpad=0, vpad=0, gap=14, nx=60, lx=18, bh=32, rot=1),
    "chat":    dict(main=["VioSans"], hpad=20, vpad=0, gap=18, nx=56, lx=46, bh=32, rot=0, fmax=66),
    "marker":  dict(main=["VioHand"], hpad=90, vpad=34, gap=6, nx=10, link="arrow"),
    "stamp":   dict(main=["VioSong"], hpad=80, vpad=30, gap=8, nx=10, ax=54, link="arrow"),
    "grid":    dict(main=["VioPen"], hpad=90, vpad=34, gap=8, nx=10, ax=30, link="arrow"),
    "receipt": dict(main=["VioMono", "VioSans"], hpad=90, vpad=44, gap=10, nx=10, ax=28, link="arrow"),
    "brutal":  dict(main=["VioSans"], hpad=90, vpad=30, gap=8, nx=10, ax=38, link="pill"),
    "doodle":  dict(main=["VioHand"], hpad=0, vpad=14, gap=6, nx=10, link="arrow"),
    "swiss":   dict(main=["VioSans"], hpad=88, vpad=24, gap=10, fmax=92),
    "metro":   dict(main=["VioSans"], hpad=60, vpad=22, gap=10, fmax=66),
}
ROT = [-2, 1.5, -1, 2, -1.5, 1]
TORN = ("polygon(2% 8%,10% 0,22% 6%,35% 1%,50% 7%,64% 0,78% 6%,90% 1%,98% 8%,100% 30%,97% 55%,100% 80%,97% 96%,"
        "86% 100%,72% 94%,58% 100%,44% 95%,30% 100%,16% 94%,4% 100%,0 78%,3% 52%,0 26%)")
ZIG = "polygon(0 0,100% 0," + ",".join(
    f"{100 - i * 2.5:g}% {'100%' if i % 2 else 'calc(100% - 18px)'}" for i in range(41)) + ")"

BASE_CSS = """
  html, body { margin: 0; background: transparent; }
  #root { position: relative; width: 100%; height: 100%; overflow: hidden; background: transparent; }
  .row { display: flex; align-items: center; justify-content: center; position: relative; }
  .n { font-family: __F__; white-space: nowrap; position: relative; opacity: 0; }
  .sub { position: absolute; left: 50%; top: 100%; transform: translateX(-50%); font-family: __FS__; font-size: __LS__px; line-height: 1.1; white-space: nowrap; }
  .bl, .bv { font-family: __F__; font-weight: 700; font-size: 46px; white-space: nowrap; opacity: 0; }
  .bv { font-size: 42px; margin-left: 18px; }
  .bb { width: 0; height: 30px; flex: 0 0 auto; box-sizing: border-box; }
"""
BLOCK_CSS = """
  #card { position: absolute; left: 40px; width: __CW__px; top: __TOP__px; height: __CH__px; display: flex; flex-direction: column; justify-content: center; align-items: center; gap: __GAP__px; }
  .row.bar { align-self: flex-start; margin-left: 10px; }
  .t { display: block; font-weight: 800; padding: 14px 26px; line-height: 1.15; box-sizing: border-box; }
  .l { font-family: __FS__; font-weight: 800; font-size: __LS__px; padding: 6px 14px; margin: 0 -6px; z-index: 2; white-space: nowrap; opacity: 0; position: relative; }
  .sub { margin-top: 8px; padding: 4px 12px; font-weight: 800; }
"""
INLINE_CSS = """
  #card { position: absolute; left: 40px; width: __CW__px; top: __TOP__px; opacity: 0; }
  .paper { padding: __VPAD__px __HPAD2__px; display: flex; flex-direction: column; align-items: center; gap: __GAP__px; box-sizing: border-box; }
  .row.bar { align-self: flex-start; margin-left: 30px; height: 66px; }
  .n { font-weight: 700; padding: 0 5px; line-height: 1.3; }
  .l { position: relative; height: 24px; opacity: 0; flex: 0 0 auto; }
  .l svg { position: absolute; left: 0; top: 0; overflow: visible; }
  .lt { position: absolute; left: -20px; right: -20px; bottom: 22px; text-align: center; font-family: __FS__; font-weight: 700; font-size: __LS__px; line-height: 1; white-space: nowrap; }
  .ln, .hd { fill: none; stroke-width: 5; stroke-linecap: round; stroke-linejoin: round; }
  .ln { stroke-dasharray: 1; stroke-dashoffset: 1; } .hd { opacity: 0; }
  .deco { position: absolute; overflow: visible; }
  .deco path { fill: none; stroke-width: 6; stroke-linecap: round; stroke-dasharray: 1; stroke-dashoffset: 1; }
"""
SKIN = {
    "label": """
  .t { background: #111; color: #fff; }
  .n.a .t, .n.b-accent .t { background: #FFE14D; color: #111; }
  .n.b-outline .t { background: #fff; color: #111; }
  .l, .sub { background: #fff; color: #111; }""",
    "torn": """
  #card { filter: drop-shadow(0 6px 8px rgba(0,0,0,0.4)); }
  .t { background: #151515; color: #f4f1e8; font-weight: 900; padding: 16px 30px; clip-path: __TORN__; }
  .n.a .t, .n.b-accent .t { background: #FFE14D; color: #151515; }
  .n.b-outline .t { background: #f4f1e8; color: #151515; }
  .l { background: #f4f1e8; color: #151515; padding: 8px 16px; margin: 0 -8px; clip-path: __TORN__; }
  .sub { background: #f4f1e8; color: #151515; }""",
    "chat": """
  #card { align-items: flex-start; padding-left: 20px; box-sizing: border-box; }
  .t { background: #fff; color: #111; font-weight: 600; border-radius: 18px; padding: 16px 28px; position: relative; box-shadow: 0 6px 12px rgba(0,0,0,0.3); }
  .t::before { content: ""; position: absolute; left: -11px; top: 50%; margin-top: -14px; width: 28px; height: 28px; background: inherit; transform: rotate(45deg); border-radius: 4px; }
  .n.a .t, .n.b-accent .t { background: #95EC69; }
  .n.b-outline .t { background: #2b2b2b; color: #fff; }
  .l { background: rgba(0,0,0,0.5); color: #fff; font-weight: 600; border-radius: 10px; padding: 4px 14px; margin: 0 20px 0 8px; }
  .sub { background: rgba(0,0,0,0.5); color: #fff; font-weight: 600; border-radius: 10px; }
  .row.bar { margin-left: 0; }""",
    "marker": """
  #card { filter: drop-shadow(0 8px 14px rgba(0,0,0,0.28)); }
  .paper { background-color: #fffdf6; background-image: repeating-linear-gradient(#fffdf6 0 62px, #cfd8e6 62px 64px);
           clip-path: polygon(0 12px, 3% 0, 8% 9px, 14% 0, 21% 12px, 28% 3px, 36% 12px, 45% 0, 54% 9px, 63% 0, 72% 12px, 81% 3px, 90% 12px, 96% 0, 100% 9px, 100% 100%, 0 100%); }
  .n, .bl, .bv { color: #1b1b1b; }
  .n.a { background: linear-gradient(transparent 50%, #FFE14D 50% 92%, transparent 92%) no-repeat left / 0% 100%; }
  .lt, .sub, .bv.acc { color: #c0392b; } .ln, .hd { stroke: #c0392b; }
  .bb { border-radius: 5px; transform: skewX(-10deg) rotate(-1deg); }
  .bb.b-accent { background: #FFE14D; } .bb.b-muted { background: #c9c9c9; } .bb.b-outline { border: 4px dashed #c0392b; }""",
    "stamp": """
  .paper { background: #f7f3ea; box-shadow: 0 8px 18px rgba(0,0,0,0.3); }
  .n, .bl, .bv { color: #161616; font-weight: 900; }
  .n.a { color: #c8201a; border: 7px solid #c8201a; border-radius: 10px; padding: 0 16px; margin-left: 10px; line-height: 1.2;
         box-shadow: inset 0 0 0 3px #f7f3ea, inset 0 0 0 5px #c8201a; }
  .lt, .sub, .bv.acc { color: #b3261e; } .ln, .hd { stroke: #b3261e; }
  .bb.b-accent { background: #c8201a; } .bb.b-muted { background: #b9b4a7; } .bb.b-outline { border: 4px dashed #161616; }""",
    "grid": """
  .paper { background-color: #fdfdfb; background-image: linear-gradient(#bcd6f5 2px, transparent 2px), linear-gradient(90deg, #bcd6f5 2px, transparent 2px);
           background-size: 44px 44px; box-shadow: 0 8px 18px rgba(0,0,0,0.3); }
  .n, .bl, .bv, .lt, .sub { color: #1f3fae; } .ln, .hd { stroke: #1f3fae; }
  .n.a { padding: 0 20px; } .deco path { stroke: #d62828; stroke-width: 5; } .bv.acc { color: #d62828; }
  .bb { border-radius: 4px; transform: skewX(-10deg); }
  .bb.b-accent { background: #d62828; } .bb.b-muted { background: #a9b8d8; } .bb.b-outline { border: 4px dashed #1f3fae; }""",
    "receipt": """
  #card { filter: drop-shadow(0 8px 12px rgba(0,0,0,0.3)); }
  .paper { background: #fbfbf8; padding-bottom: 50px; clip-path: __ZIG__; }
  .paper::before, .paper::after { content: ""; display: block; width: 100%; border-top: 3px dashed #1a1a1a; }
  .n, .bl, .bv, .lt, .sub { color: #1a1a1a; } .ln, .hd { stroke: #1a1a1a; stroke-width: 4; }
  .n.a { background: #1a1a1a; color: #fbfbf8; padding: 0 14px; margin-left: 6px; }
  .bb.b-accent { background: #1a1a1a; } .bb.b-muted { background: #b5b5b0; } .bb.b-outline { border: 4px dashed #1a1a1a; }""",
    "brutal": """
  .paper { background: #fff; border: 7px solid #111; box-shadow: 14px 14px 0 #111; margin-right: 14px; }
  .n, .bl, .bv, .sub { color: #111; font-weight: 800; }
  .n.a { background: #FFE14D; border: 5px solid #111; padding: 0 14px; margin-left: 6px; line-height: 1.2; }
  .l { height: auto; display: flex; flex-direction: column; align-items: center; margin: 0 12px; line-height: 1; }
  .lt { position: static; color: #111; border: 4px solid #111; border-radius: 30px; padding: 3px 14px; font-weight: 800; }
  .ar { font-family: __F__; font-weight: 800; font-size: 40px; color: #111; line-height: 1.05; }
  .bb.b-accent { background: #FFE14D; border: 4px solid #111; } .bb.b-muted { background: #111; } .bb.b-outline { border: 4px dashed #111; }""",
    "doodle": """
  .n, .bl, .bv, .lt, .sub { color: #fff; text-shadow: 0 3px 8px rgba(0,0,0,0.75), 0 0 3px rgba(0,0,0,0.9); }
  .n.a, .bv.acc { color: #FFE14D; }
  .ln, .hd { stroke: #fff; } .l svg, .deco { filter: drop-shadow(0 2px 3px rgba(0,0,0,0.9)); }
  .deco path { stroke: #FFE14D; }
  .bb { border-radius: 6px; transform: skewX(-10deg) rotate(-1deg); box-shadow: 0 2px 5px rgba(0,0,0,0.6); }
  .bb.b-accent { background: #FFE14D; } .bb.b-muted { background: rgba(255,255,255,0.6); } .bb.b-outline { border: 4px dashed #fff; }""",
    "swiss": """
  #card { position: absolute; left: 0; width: __W__px; top: __TOP__px; background: #0e0e0e; padding: 16px 44px 20px; box-sizing: border-box; opacity: 0;
          display: flex; flex-direction: column; gap: __GAP__px; box-shadow: 0 10px 18px rgba(0,0,0,0.4); }
  #card::before { content: ""; display: block; height: 6px; background: #ff2d20; }
  .row { justify-content: space-between; align-items: flex-start; }
  .row.one { justify-content: flex-start; }
  .row.bar { justify-content: flex-start; align-items: center; height: 66px; }
  .cap { font-family: __F__; font-weight: 700; font-size: __LS__px; color: #9a9a9a; letter-spacing: 2px; white-space: nowrap; line-height: 1.2; }
  .t { font-weight: 800; color: #fff; letter-spacing: -2px; line-height: 1.08; }
  .n.a .t { color: #ff2d20; }
  .sub { position: static; transform: none; display: block; color: #9a9a9a; font-weight: 700; line-height: 1.2; }
  .bl, .bv { color: #fff; } .bv.acc { color: #ff2d20; }
  .bb.b-accent { background: #ff2d20; } .bb.b-muted { background: #6b6b6b; } .bb.b-outline { border: 4px dashed #fff; }""",
    "metro": """
  #card { position: absolute; left: 40px; width: __CW__px; top: __TOP__px; background: #fff; border-radius: 22px; box-shadow: 0 8px 18px rgba(0,0,0,0.3);
          padding: __VPAD__px 30px; box-sizing: border-box; opacity: 0; display: flex; flex-direction: column; gap: __GAP__px; }
  .mrow { position: relative; display: flex; }
  .st { flex: 1 1 0; text-align: center; opacity: 0; position: relative; z-index: 2; }
  .st .t { font-family: __F__; font-weight: 800; color: #111; white-space: nowrap; line-height: 1.2; }
  .dz { height: 50px; display: flex; align-items: center; justify-content: center; }
  .dot { width: 24px; height: 24px; border-radius: 50%; background: #fff; border: 8px solid #111; }
  .st.a .t { color: var(--c); } .st.a .dot { width: 30px; height: 30px; border: 10px solid var(--c); }
  .line { position: absolute; height: 14px; border-radius: 7px; background: var(--c); transform-origin: left center; z-index: 1; }
  .lk { position: absolute; transform: translateX(-50%); font-family: __F__; font-weight: 600; font-size: __LS__px; color: #666; white-space: nowrap; line-height: 1.2; opacity: 0; }
  .sub { position: static; transform: none; display: block; color: var(--c); font-weight: 700; line-height: 1.2; }
  .row.bar { justify-content: flex-start; margin-left: 20px; height: 66px; }
  .bl, .bv { color: #111; } .bv.acc { color: #e4002b; }
  .bb { border-radius: 12px; height: 24px; }
  .bb.b-accent { background: #e4002b; } .bb.b-muted { background: #c9c9c9; } .bb.b-outline { border: 4px dashed #111; }""",
}
CARD_IN = {
    "marker": 'tl.fromTo("#card", { opacity: 0, y: -18, rotation: -3 }, { opacity: 1, y: 0, rotation: -1.2, duration: 0.4, ease: "power2.out" }, 0);',
    "grid": 'tl.fromTo("#card", { opacity: 0, y: -18, rotation: 3 }, { opacity: 1, y: 0, rotation: 1, duration: 0.4, ease: "power2.out" }, 0);',
    "brutal": 'tl.fromTo("#card", { opacity: 0, x: -16, y: -16 }, { opacity: 1, x: 0, y: 0, duration: 0.3, ease: "power3.out" }, 0);',
    "receipt": 'tl.fromTo("#card", { opacity: 0, y: -40 }, { opacity: 1, y: 0, duration: 0.45, ease: "power2.out" }, 0);',
}
DEFAULT_IN = 'tl.fromTo("#card", { opacity: 0, y: -12 }, { opacity: 1, y: 0, duration: 0.35, ease: "power2.out" }, 0);'
BLOCK_IN = 'tl.fromTo("#card", { opacity: 1 }, { opacity: 1, duration: 0.01 }, 0);'

JS = """
  const tl = gsap.timeline({ paused: true });
  const fade = (sel, at) => tl.fromTo(sel, { opacity: 0, y: 10 }, { opacity: 1, y: 0, duration: 0.3, ease: "power2.out" }, at);
  const pop = (sel, at, rot) => tl.fromTo(sel, { opacity: 0, scale: 0.6, rotation: rot * 4 }, { opacity: 1, scale: 1, rotation: rot, duration: 0.35, ease: "back.out(2.2)" }, at);
  const wipe = (sel, at, rot) => tl.fromTo(sel, { opacity: 0, scaleX: 0.2, rotation: rot, transformOrigin: "left center" }, { opacity: 1, scaleX: 1, duration: 0.4, ease: "power3.out" }, at);
  const stampIn = (sel, at) => tl.fromTo(sel, { opacity: 0, scale: 1.7, rotation: 4 }, { opacity: 0.92, scale: 1, rotation: -4, duration: 0.22, ease: "power3.in" }, at);
  const draw = (sel, at, dur) => tl.to(sel, { strokeDashoffset: 0, duration: dur, ease: "power1.inOut" }, at);
  const arrow = (sel, at) => {
    tl.fromTo(sel, { opacity: 0 }, { opacity: 1, duration: 0.15 }, at);
    tl.to(sel + " .ln", { strokeDashoffset: 0, duration: 0.35, ease: "power1.inOut" }, at);
    tl.to(sel + " .hd", { opacity: 1, duration: 0.1 }, at + 0.3);
  };
  __CARD_IN__
  __BEATS__
  __CARD_OUT__
  window.__timelines = window.__timelines || {};
  window.__timelines["main"] = tl;
"""


def fail(msg):
    sys.exit(f"build_card: {msg}")


def tw(t, size):
    """估算文字宽度：中文按字号，英文数字按 0.62 倍。"""
    return sum(size * (0.62 if ord(c) < 0x2E80 else 1.0) for c in t)


def esc(t):
    return html.escape(str(t))


def build(plan, seg, outdir):
    style = seg.get("style") or plan.get("style") or "label"
    if style not in STYLES:
        fail(f"{seg['id']}: style 只能是 " + "、".join(f"{k}（{v[1]}）" for k, v in STYLES.items()))
    kind, cfg = STYLES[style][2], CFG[style]
    W, H = int(plan.get("width", 1080)), int(plan.get("height", 1920))
    dur, sid = float(seg["duration"]), seg["id"]
    card = seg.get("card", {})
    top, ch = int(card.get("top", 220)), int(card.get("height", 290))
    rows = seg.get("rows", [])
    if not 1 <= len(rows) <= 3:
        fail(f"{sid}: 行数必须是 1～3，现在是 {len(rows)}")
    chains = [r for r in rows if r.get("type", "chain") == "chain"]
    if len(chains) > 2:
        fail(f"{sid}: 链路行最多 2 行；拆成两段")
    for r in rows:
        if r.get("type", "chain") not in ("chain", "bar"):
            fail(f"{sid}: 未知行类型 {r.get('type')}")
        if r.get("type") == "bar" and r.get("style", "muted") not in ("muted", "accent", "outline"):
            fail(f"{sid}: bar style 只能是 muted / accent / outline")
    ls = max(32, int(seg.get("label_size", 34)))
    fmax = int(seg.get("font_size_max", cfg.get("fmax", 76)))
    limit = W - 80 - cfg["hpad"] if kind != "swiss" else W - cfg["hpad"]
    body, beats, heights = [], [], []

    def fit(width_at, ri):
        fs = next((f for f in range(fmax, 43, -2) if width_at(f) <= limit), None)
        if fs is None:
            fail(f"{sid}: 第 {ri + 1} 行在 44px 字号下仍超宽（{width_at(44):.0f}px > {limit}px）；删字或拆成两行")
        return fs

    def bar_inline(ri, row):
        eid, at = f"r{ri}", float(row.get("at", 0))
        frac = max(0.0, min(1.0, float(row["value"]) / float(row["max"])))
        bst = row.get("style", "muted")
        labw = round(max(tw(r["label"], 46) for r in rows if r.get("type") == "bar")) + 24
        if labw + max(24, round(frac * 400)) + 18 + tw(row["text"], 42) + 40 > limit:
            fail(f"{sid}: 第 {ri + 1} 行横条文字太长；缩短 label 或 text")
        body.append(f'<div class="row bar"><span class="bl" id="{eid}l" style="width:{labw}px">{esc(row["label"])}</span>'
                    f'<span class="bb b-{bst}" id="{eid}b"></span><span class="bv{" acc" if bst == "accent" else ""}" id="{eid}v">{esc(row["text"])}</span></div>')
        beats.append(f'fade("#{eid}l", {at});')
        beats.append(f'tl.to("#{eid}b", {{ width: {max(24, round(frac * 400))}, duration: 0.5, ease: "power2.out" }}, {at + 0.2});')
        beats.append(f'fade("#{eid}v", {at + 0.55});')
        heights.append(66)

    idx = 0  # swiss 的节点序号
    for ri, row in enumerate(rows):
        items = row.get("items", [])
        if row.get("type", "chain") == "bar":
            if kind != "block":
                bar_inline(ri, row)
                continue
            eid, at = f"r{ri}", float(row.get("at", 0))
            frac = max(0.0, min(1.0, float(row["value"]) / float(row["max"])))
            bst = row.get("style", "muted")
            bfs = 58 if bst == "accent" else 48
            if tw(row["label"] + row["text"], bfs) + bfs + cfg["nx"] > limit:
                fail(f"{sid}: 第 {ri + 1} 行横条文字太长；缩短 label 或 text")
            body.append(f'<div class="row bar"><span class="n b-{bst}" id="{eid}"><span class="t" style="font-size:{bfs}px;min-width:{round(frac * (limit - 20))}px">'
                        f'{esc(row["label"])}　{esc(row["text"])}</span></span></div>')
            beats.append(f'wipe("#{eid}", {at}, {ROT[ri % len(ROT)] / 2 * cfg["rot"]});')
            heights.append(bfs * 1.15 + cfg["bh"])
            continue

        nodes = [it for it in items if "link" not in it]
        has_sub = any(it.get("sub") for it in nodes)
        has_lbl = any(it.get("link") for it in items)
        mb = (ls + 30) if has_sub else 0

        if kind == "block":
            def width_at(f):
                return sum((tw(it["link"], ls) if it["link"] else ls) + cfg["lx"] if "link" in it else tw(it["text"], f) + cfg["nx"] for it in items)
            fs = fit(width_at, ri)
            parts = []
            for ii, it in enumerate(items):
                eid, at = f"r{ri}i{ii}", float(it.get("at", 0))
                if "link" in it:
                    parts.append(f'<span class="l" id="{eid}">{esc(it["link"]) or "→"}</span>')
                    beats.append(f'fade("#{eid}", {at});')
                else:
                    sub = f'<span class="sub">{esc(it["sub"])}</span>' if it.get("sub") else ""
                    parts.append(f'<span class="n{" a" if it.get("accent") else ""}" id="{eid}"><span class="t" style="font-size:{fs}px">{esc(it["text"])}</span>{sub}</span>')
                    beats.append(f'pop("#{eid}", {at}, {ROT[(ri * 3 + ii) % len(ROT)] * cfg["rot"]});')
            body.append(f'<div class="row" style="margin-bottom:{mb}px">{"".join(parts)}</div>')
            heights.append(fs * 1.15 + cfg["bh"] + mb)

        elif kind == "inline":
            pill = cfg.get("link") == "pill"

            def link_w(it):
                lw = tw(it["link"], ls)
                if pill:
                    return (max(lw + 36, 64) if it["link"] else 44) + 24
                return max(lw + 36, 100)

            def width_at(f):
                return sum(link_w(it) if "link" in it else tw(it["text"], f) + cfg["nx"] + (cfg.get("ax", 0) if it.get("accent") else 0) for it in items)
            fs = fit(width_at, ri)
            parts = []
            for ii, it in enumerate(items):
                eid, at = f"r{ri}i{ii}", float(it.get("at", 0))
                if "link" in it:
                    if pill:
                        lt = f'<span class="lt">{esc(it["link"])}</span>' if it["link"] else ""
                        parts.append(f'<span class="l" id="{eid}">{lt}<span class="ar">→</span></span>')
                        beats.append(f'fade("#{eid}", {at});')
                    else:
                        lw = round(link_w(it))
                        parts.append(
                            f'<span class="l" id="{eid}" style="width:{lw}px"><span class="lt">{esc(it["link"])}</span>'
                            f'<svg width="{lw}" height="24" viewBox="0 -12 {lw} 24">'
                            f'<path class="ln" pathLength="1" d="M6 1 C {lw * .3:.0f} -4, {lw * .6:.0f} 5, {lw - 10} 0"/>'
                            f'<path class="hd" d="M{lw - 24} -10 L{lw - 8} 0 L{lw - 24} 10"/></svg></span>')
                        beats.append(f'arrow("#{eid}", {at});')
                    continue
                acc = bool(it.get("accent"))
                sub = f'<span class="sub">{esc(it["sub"])}</span>' if it.get("sub") else ""
                deco = ""
                nw = tw(it["text"], fs)
                if acc and style == "grid":
                    dw, dh = round(nw + 44), round(fs * 1.45)
                    deco = (f'<svg class="deco" width="{dw}" height="{dh}" style="left:-2px;top:{-round(fs * .06)}px"><path pathLength="1" d="M{dw * .5:.0f} {dh * .08:.0f} '
                            f'C{dw * .12:.0f} {dh * .03:.0f} {dw * .01:.0f} {dh * .34:.0f} {dw * .04:.0f} {dh * .6:.0f} '
                            f'C{dw * .09:.0f} {dh * .96:.0f} {dw * .88:.0f} {dh * .98:.0f} {dw * .97:.0f} {dh * .58:.0f} '
                            f'C{dw * 1.03:.0f} {dh * .26:.0f} {dw * .78:.0f} 0 {dw * .4:.0f} {dh * .11:.0f}"/></svg>')
                if acc and style == "doodle":
                    dw = round(nw + 10)
                    deco = (f'<svg class="deco" width="{dw}" height="30" style="left:0;bottom:-16px"><path pathLength="1" d="M6 12 C{dw * .25:.0f} 2 {dw * .5:.0f} 22 {dw - 8} 8"/>'
                            f'<path pathLength="1" d="M{dw * .1:.0f} 26 C{dw * .4:.0f} 16 {dw * .65:.0f} 28 {dw * .92:.0f} 20"/></svg>')
                parts.append(f'<span class="n{" a" if acc else ""}" id="{eid}" style="font-size:{fs}px">{esc(it["text"])}{deco}{sub}</span>')
                if acc and style == "stamp":
                    beats.append(f'stampIn("#{eid}", {at});')
                else:
                    beats.append(f'fade("#{eid}", {at});')
                if acc and style == "marker":
                    beats.append(f'tl.to("#{eid}", {{ backgroundSize: "100% 100%", duration: 0.35, ease: "power1.inOut" }}, {at + 0.25});')
                if deco:
                    beats.append(f'draw("#{eid} .deco path", {at + 0.25}, 0.4);')
            body.append(f'<div class="row" style="margin-bottom:{mb}px">{"".join(parts)}</div>')
            h = fs * 1.3 + (ls * 0.5 if has_lbl else 0) + mb
            heights.append(max(h, 96 + mb) if pill and has_lbl else h)

        elif kind == "swiss":
            caps, pending = [], ""
            for it in items:
                if "link" in it:
                    pending = it["link"]
                else:
                    idx += 1
                    caps.append(f"{idx:02d}" + (f" {pending}" if pending else ""))
                    pending = ""

            def width_at(f):
                return sum(max(tw(n["text"], f), tw(c, ls) + 2 * len(c), tw(n.get("sub", ""), ls)) for n, c in zip(nodes, caps)) + 36 * (len(nodes) - 1)
            fs = fit(width_at, ri)
            parts = []
            for ni, (n, c) in enumerate(zip(nodes, caps)):
                eid, at = f"r{ri}n{ni}", float(n.get("at", 0))
                sub = f'<span class="sub">{esc(n["sub"])}</span>' if n.get("sub") else ""
                parts.append(f'<div class="n{" a" if n.get("accent") else ""}" id="{eid}"><div class="cap">{esc(c)}</div><div class="t" style="font-size:{fs}px">{esc(n["text"])}</div>{sub}</div>')
                beats.append(f'fade("#{eid}", {at});')
            body.append(f'<div class="row{" one" if len(nodes) == 1 else ""}">{"".join(parts)}</div>')
            heights.append(ls * 1.2 + fs * 1.08 + (ls * 1.2 if has_sub else 0))

        else:  # metro
            n = len(nodes)
            fs = fit(lambda f: n * (max(tw(x["text"], f) for x in nodes) + 20), ri)
            color = ["#e4002b", "#00a650"][len([1 for b in body if 'class="mrow"' in b]) % 2]
            name_h = round(fs * 1.2)
            parts, ni, first_at, last_at = [], 0, None, 0.0
            for ii, it in enumerate(items):
                at = float(it.get("at", 0))
                if "link" in it:
                    if it["link"] and 0 < ni < n:
                        eid = f"r{ri}k{ii}"
                        parts.append(f'<span class="lk" id="{eid}" style="left:{ni / n * 100:.2f}%;top:{name_h + 52}px">{esc(it["link"])}</span>')
                        beats.append(f'fade("#{eid}", {at});')
                    continue
                eid = f"r{ri}s{ni}"
                sub = f'<span class="sub" style="font-size:{ls}px;margin-top:{round(ls * 1.2) + 4 if has_lbl else 0}px">{esc(it["sub"])}</span>' if it.get("sub") else ""
                parts.append(f'<div class="st{" a" if it.get("accent") else ""}" id="{eid}"><div class="t" style="font-size:{fs}px">{esc(it["text"])}</div><div class="dz"><div class="dot"></div></div>{sub}</div>')
                beats.append(f'tl.fromTo("#{eid}", {{ opacity: 0, y: 10 }}, {{ opacity: 1, y: 0, duration: 0.3, ease: "power2.out" }}, {at});')
                first_at = at if first_at is None else first_at
                last_at = at
                ni += 1
            if n > 1:
                parts.append(f'<div class="line" id="r{ri}line" style="left:{50 / n:.2f}%;right:{50 / n:.2f}%;top:{name_h + 18}px"></div>')
                beats.append(f'tl.fromTo("#r{ri}line", {{ scaleX: 0 }}, {{ scaleX: 1, duration: {max(0.3, last_at - first_at):.2f}, ease: "none" }}, {first_at});')
            h = name_h + 50 + (round(ls * 1.2) + 6 if has_lbl else 0) + (round(ls * 1.2) + 4 if has_sub else 0)
            body.append(f'<div class="mrow" style="--c:{color};height:{h}px">{"".join(parts)}</div>')
            heights.append(h)

    extra = {"swiss": 22 + cfg["gap"], "receipt": 6 + 2 * cfg["gap"] + 6}.get(style, 0)
    need = round(sum(heights) + cfg["gap"] * (len(rows) - 1) + 2 * cfg["vpad"] + extra)
    if need > ch:
        fail(f"{sid}: 卡片区太矮（{ch}px），{STYLES[style][1]}放这 {len(rows)} 行至少要 {need}px；调高 card.height 或减少行数")

    faces = list(dict.fromkeys(cfg["main"] + cfg.get("small", []) + (["VioSans"] if kind == "block" else [])))
    face_css = "\n".join(
        f'  @font-face {{ font-family: "{f}"; src: ' + ", ".join(f'local("{n.strip()}")' for n in FONTS[f].split(",") if n.strip()) + "; font-weight: 100 900; }"
        for f in faces)
    fam = ", ".join(f'"{f}"' for f in cfg["main"])
    fam_s = ", ".join(f'"{f}"' for f in cfg.get("small", cfg["main"]))
    css = BASE_CSS + {"block": BLOCK_CSS, "inline": INLINE_CSS}.get(kind, "") + SKIN[style]
    for k, v in {"__TORN__": TORN, "__ZIG__": ZIG, "__FS__": fam_s, "__F__": fam, "__LS__": ls, "__CW__": W - 80, "__W__": W, "__TOP__": top,
                 "__CH__": ch, "__GAP__": cfg["gap"], "__VPAD__": cfg["vpad"], "__HPAD2__": cfg["hpad"] // 2}.items():
        css = css.replace(k, str(v))
    inner = "\n    ".join(body)
    card_html = f'<div id="card"><div class="paper">\n    {inner}\n  </div></div>' if kind == "inline" else f'<div id="card">\n    {inner}\n  </div>'
    card_in = BLOCK_IN if kind == "block" else CARD_IN.get(style, DEFAULT_IN)
    card_out = f'tl.to("#card", {{ opacity: 0, y: -10, duration: 0.25, ease: "power2.in" }}, {max(0.3, dur - 0.25)});'
    js = JS.replace("__CARD_IN__", card_in).replace("__BEATS__", "\n  ".join(beats)).replace("__CARD_OUT__", card_out)
    page = (f'<!doctype html>\n<html lang="zh"><head><meta charset="UTF-8" /><meta name="viewport" content="width={W}, height={H}" /><title>{esc(sid)}</title>\n'
            f'<script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>\n<style>\n{face_css}{css}\n</style></head><body>\n'
            f'<div id="root" data-composition-id="main" data-start="0" data-width="{W}" data-height="{H}" data-duration="{dur}">\n  {card_html}\n</div>\n'
            f'<script>{js}</script></body></html>\n')
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, "index.html"), "w", encoding="utf-8") as f:
        f.write(page)


def main():
    if len(sys.argv) == 2 and sys.argv[1] == "--list":
        for k, (no, name, _) in STYLES.items():
            print(f"{no:02d}\t{k}\t{name}")
        return
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    plan = json.load(open(sys.argv[1], encoding="utf-8"))
    seg = next((s for s in plan["segments"] if s["id"] == sys.argv[2]), None)
    if seg is None:
        fail(f"plan 里没有这一段：{sys.argv[2]}")
    build(plan, seg, sys.argv[3])
    print(os.path.join(os.path.abspath(sys.argv[3]), "index.html"))


if __name__ == "__main__":
    main()
