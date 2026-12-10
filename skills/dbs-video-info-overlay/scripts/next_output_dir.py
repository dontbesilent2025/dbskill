#!/usr/bin/env python3
"""在视频所在目录新建输出目录，已存在就加序号。只新建，绝不覆盖。打印绝对路径。"""
import os, sys
if len(sys.argv) < 2:
    sys.exit("用法：next_output_dir.py <视频绝对路径> [目录名]")
video = os.path.abspath(sys.argv[1])
if not os.path.isfile(video):
    sys.exit(f"找不到视频：{video}")
name = sys.argv[2] if len(sys.argv) > 2 else "动画_剪映叠加用"
base = os.path.join(os.path.dirname(video), name)
path, n = base, 2
while os.path.exists(path):
    path = f"{base}_{n}"; n += 1
os.makedirs(path)
print(path)
