# 制作、导出与核对

所有脚本都在本 Skill 的 `scripts/` 目录。下面用 `$SK` 表示本 Skill 的绝对路径。

## 0．工具

```bash
bash "$SK/scripts/setup_tools.sh"      # 首次运行会把 FFmpeg 装到 ~/.cache/dbs-video-info-overlay/tools
source "$SK/scripts/env.sh"            # 每个新终端都要执行，把 ffmpeg / ffprobe 加进 PATH
```

依赖：Node.js 22 以上、Google Chrome、Xcode 命令行工具（`swift`）。字体用 macOS 自带的苹方、手札体、翩翩体、宋体和 Menlo。缺哪一项就报告哪一项，不换成别的编码方式。

## 1．写方案文件 plan.json

```json
{
  "video": "/绝对路径/最终视频.mov",
  "fps": 30, "width": 1080, "height": 1920, "frames": 4477,
  "style": "label",
  "segments": [
    {
      "id": "02_data_path_a",
      "start": 43.5,
      "duration": 4.3,
      "card": { "top": 220, "height": 380 },
      "rows": [
        { "type": "chain", "items": [
          { "text": "录音设备", "at": 0.1 },
          { "link": "蓝牙 + Wi-Fi", "at": 0.4 },
          { "text": "手机", "at": 0.75 },
          { "link": "上传", "at": 0.95 },
          { "text": "云端", "sub": "转文字 · 删音频", "at": 1.25 },
          { "link": "", "at": 2.9 },
          { "text": "接口", "accent": true, "at": 3.15 }
        ] },
        { "type": "bar", "label": "录音设备续航", "value": 6.67, "max": 16,
          "text": "每天不到 7 小时", "style": "accent", "at": 0.3 }
      ]
    }
  ]
}
```

- `style`：11 种风格之一，用户选定的那种（不写时是 `label`）；取值、参数和出对比图的方法见 `card-styles.md`；
- `fps`、`width`、`height`、`frames` 来自 `probe_video.sh`，必须和最终视频一致；
- `start`、`duration` 单位是秒，`at` 是相对这一段开头的秒数；
- `chain` 行：`text` 是节点，`link` 是连线上的说明（可以为空），`sub` 是节点下方的小标注，`accent: true` 是重点词，一行只放一个；链路行最多 2 行；
- `bar` 行：`style` 取 `muted`、`accent`、`outline`；长度按 `value / max` 计算；
- 行数 1～3，字号按内容自动撑满；卡片区太矮或某行在 44 px 下仍超宽时，`build_card.py` 会报错并给出需要的数值，按提示改 plan.json。

## 2．生成并渲染

```bash
python3 "$SK/scripts/render_segments.py" plan.json <工作目录>
```

每段会依次：生成 `<工作目录>/projects/<id>/index.html` → `npx hyperframes lint` → 渲染成 `<工作目录>/png/<id>/frame_000001.png …`。lint 有错误就停下修。

工作目录放在临时目录或 scratchpad，不放进用户的视频文件夹。

## 3．拼成整条透明视频

```bash
OUT=$(python3 "$SK/scripts/next_output_dir.py" "<最终视频>")   # 只新建，不覆盖
swift -suppress-warnings "$SK/scripts/assemble_overlay.swift" plan.json <工作目录> "$OUT/整条动画_透明背景_首选.mov" hevc
swift -suppress-warnings "$SK/scripts/assemble_overlay.swift" plan.json <工作目录> "$OUT/整条动画_透明背景_ProRes备用.mov" prores
```

总帧数等于 `frames`；没有动画的帧全透明。禁止用 FFmpeg 写透明视频：FFmpeg 写的 ProRes 透明通道，苹果解码读出来是不透明的，剪映会显示成黑底。

## 4．绿幕版和预览

```bash
bash "$SK/scripts/make_preview.sh" "<最终视频>" "$OUT/整条动画_透明背景_ProRes备用.mov" "$OUT" 30 45.5 55
```

生成：

- `整条动画_绿幕备用.mp4`：剪映不认透明时，用「抠像 → 色度抠图」去掉绿色；
- `叠加效果预览.mp4`：叠到原片上的效果，带原声，只用来看；
- `抽帧检查.jpg`：按给定时间点抽帧拼图。

## 5．核对透明度

```bash
swift -suppress-warnings "$SK/scripts/verify_alpha.swift" "$OUT/整条动画_透明背景_首选.mov" "10:540,300" "45.5:540,350" "45.5:540,1000" "45.5:540,1430"
```

每个参数是 `时间:x,y`，输出该点的透明度（0 = 全透明，255 = 不透明）。至少检查：

| 检查点 | 期望 |
| --- | --- |
| 没有动画的时间，卡片区 | 0 |
| 每段动画中间，卡片区 | ≥ 250（黑条标签、撕纸黑条、聊天气泡、Vlog 涂鸦没有底板，检查点要落在某个文字块或笔画上，位置从抽帧图里读；Vlog 涂鸦的字带阴影，落在字的笔画上才会接近 255） |
| 每段动画中间，眼睛位置 | 0 |
| 任意时间，字幕区（约 1430 px） | 0 |

再看 `抽帧检查.jpg`：文字没溢出卡片、没盖住眼睛、没挡字幕。任何一项不通过，修好后重新导出。

## 6．交付

只新增文件，不覆盖、不删除。告诉用户：

- 输出目录和每个文件的绝对路径；
- 用法：拖到剪映最上层轨道，起点对齐 0:00，不缩放；播到动画出现处看一眼，能同时看到人和卡片说明透明生效；
- 每段的时间和内容；
- 哪些信息是推断；
- 卡片上沿按多少像素处理（默认 220 px，或用户截图给出的数值）。
