#!/usr/bin/env python3
"""防回归检查: 模板里不允许把 icon 字段裸拼进 HTML。

背景: icon 字段约定可以是 emoji / 图片 URL / 品牌 token (brand:github)。
浏览器端统一由 static/js/brand-icons.js 的 iconHtml(v, size) 渲染:
  brand:xxx -> 内联 SVG 图标;  http(s):// -> <img>;  其他 -> 原样文本(转义)
<option> 等纯文本场景用 iconText(v) (品牌 token 返回空串, 避免露出 "brand:xxx")。

如果谁在模板里写回 `${p.icon}` / `${c.icon || '📦'}`, brand token 就会变回文字,
所以 CI 里跑这个脚本, 发现裸输出直接 fail。
"""
import re
import sys
from pathlib import Path

TPL = sorted(Path(__file__).resolve().parent.parent.joinpath("templates").glob("*.html"))

# ${xxx.icon} 或 ${xxx.icon || '📦'} —— 只认"值直接进 HTML"的写法
RAW = re.compile(r"\$\{[A-Za-z_$][\w$.]*\.icon\s*(?:\}|(?:\|\||\?|\)))")
# 这些调用本身是安全的包装函数
SAFE = ("iconHtml(", "iconText(", "chipIcon(", "socialIconHtml(", "iconOf(", "iconPreview(")

failures = []
for f in TPL:
    for no, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
        if not RAW.search(line):
            continue
        if any(s in line for s in SAFE):
            continue
        failures.append(f"{f.name}:{no}: {line.strip()}")

if failures:
    print("❌ 图标裸输出（brand:xxx 会显示成文字）:")
    for x in failures:
        print("  " + x)
    print("\n请改用 iconHtml(值, 尺寸)，<option> 内用 iconText(值)。")
    sys.exit(1)

print(f"✅ 图标渲染检查通过（{len(TPL)} 个模板，全部走 iconHtml/iconText）")
