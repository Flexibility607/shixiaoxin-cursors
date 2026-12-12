"""将验收回读的实际 CUR 图像排成中文联系表，热点标线仅用于检查页。"""

import json
import os
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT.parent / "预览"
LIGHT = "#f7f9fc"
DARK = "#202a39"
INK = "#182b47"
MUTED = "#4e6381"
RULE = "#cdd8e5"
BLUE = "#164da6"
OLD = ROOT / "首版对照"
NEW = ROOT / "验收" / "回读"


@lru_cache(maxsize=None)
def font(size, bold):
    windows = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    candidates = [
        windows / ("msyhbd.ttc" if bold else "msyh.ttc"),
        Path("/usr/share/fonts/opentype/noto") / ("NotoSansCJK-Bold.ttc" if bold else "NotoSansCJK-Regular.ttc"),
        Path("/System/Library/Fonts/PingFang.ttc"),
    ]
    for path in candidates:
        if path.is_file():
            return ImageFont.truetype(str(path), size)
    raise FileNotFoundError("请安装微软雅黑或 Noto Sans CJK。")


def label(draw, xy, value, size=16, color=INK, anchor="mm", bold=False, limit=None):
    face = font(size, bold)
    if limit is not None and draw.textlength(value, font=face) > limit:
        raise ValueError(f"{value} 超出列宽")
    draw.text(xy, value, font=face, fill=color, anchor=anchor)


def cursor(role, size, base=NEW):
    with Image.open(base / role / f"{size}.png") as im:
        if im.mode != "RGBA" or im.size != (size, size):
            raise ValueError(f"回读图像异常：{role}/{size}")
        return im.copy()


def place(page, image, cx, cy):
    page.paste(image, (cx-image.width//2, cy-image.height//2), image.getchannel("A"))


def save(page, name):
    page.save(OUT / name, dpi=(96, 96), optimize=True)


def overview(states):
    ordering = [
        ["Arrow", "Hand", "IBeam", "AppStarting", "Wait"],
        ["Help", "Crosshair", "NWPen", "No", "Pin", "Person"],
        ["SizeNS", "SizeWE", "SizeNWSE", "SizeNESW", "SizeAll", "UpArrow"],
    ]
    roles = {s["role"]: s for s in states}
    if sorted(r for group in ordering for r in group) != sorted(roles):
        raise ValueError("总览缺少状态或状态重复")
    width = 1260
    page = Image.new("RGB", (width, 822), LIGHT)
    draw = ImageDraw.Draw(page)
    label(draw, (44, 43), "士小信 · 大表情版", 32, anchor="lm", bold=True)
    label(draw, (width-44, 47), "Windows 鼠标指针   /   17 种状态", 18, MUTED, "rm")
    draw.line((44, 84, width-44, 84), fill=RULE)
    for row, group in enumerate(ordering):
        pitch = 1170 // len(group)
        top = 100 + 237 * row
        for col, role in enumerate(group):
            x = 45 + pitch*col + pitch//2
            art = cursor(role, 256).resize((172, 172), Image.Resampling.LANCZOS)
            place(page, art, x, top+90)
            label(draw, (x, top+202), roles[role]["name"], 19, limit=pitch-12)
        if row < 2:
            draw.line((44, top+226, width-44, top+226), fill=RULE)
    save(page, "17种指针总览.png")


def actual_size(states):
    half, row_height, top = 396, 112, 59
    page = Image.new("RGB", (half*2, top+row_height*6+12), LIGHT)
    page.paste(DARK, (half, 0, page.width, page.height))
    draw = ImageDraw.Draw(page)
    for side, title, ink, line in [
        (0, "浅色背景", INK, RULE), (half, "深色背景", "#f4f8ff", "#405064")
    ]:
        label(draw, (side+24, 28), title, 18, ink, "lm", True)
        label(draw, (side+half-24, 28), "64 px  ·  1∶1", 15, ink, "rm")
        draw.line((side+21, 51, side+half-21, 51), fill=line)
        for index, state in enumerate(states):
            row, col = divmod(index, 3)
            x = side + (66 if row < 5 else 132) + 132*col
            y = top + row*row_height + 40
            place(page, cursor(state["role"], 64), x, y)
            label(draw, (x, y+49), state["name"], 15, ink, limit=128)
    save(page, "64px实际显示效果.png")


def comparison(states):
    panel = 449
    page = Image.new("RGB", (2*panel+34, 875), "white")
    draw = ImageDraw.Draw(page)
    label(draw, (23, 34), "士小信 · 两版对照", 25, anchor="lm", bold=True)
    label(draw, (page.width-22, 37), "单位  px    /    100% 查看原始大小", 15, MUTED, "rm")
    columns = [(150, OLD, 32), (229, NEW, 32), (312, OLD, 64), (395, NEW, 64)]
    for start, group in [(17, states[:9]), (17+panel, states[9:])]:
        label(draw, (start+5, 86), "状态", 15, MUTED, "lm", True)
        for dx, base, size in columns:
            title = ("首版" if base == OLD else "新版") + f" {size}"
            label(draw, (start+dx, 86), title, 14, MUTED if base == OLD else BLUE, bold=True, limit=76)
        for index, state in enumerate(group):
            cy = 143 + index*85
            draw.line((start+5, cy-42, start+panel-13, cy-42), fill=RULE)
            label(draw, (start+5, cy), state["name"], 15, anchor="lm", limit=116)
            for dx, base, size in columns:
                place(page, cursor(state["role"], size, base), start+dx, cy)
    save(page, "第一版与第二版对比.png")


def mark(draw, x, y):
    # The center pixel is left visible. The mark lives only in this contact sheet.
    for direction in (-1, 1):
        for line in ((x+direction*3, y, x+direction*10, y), (x, y+direction*3, x, y+direction*10)):
            draw.line(line, fill="white", width=3)
            draw.line(line, fill="#d10b52", width=1)


def hotspots(states):
    columns = [(244, 32, 4), (437, 48, 3), (630, 64, 2), (822, 128, 1), (1074, 256, 1)]
    stride = 310
    page = Image.new("RGB", (1232, 135+len(states)*stride), LIGHT)
    draw = ImageDraw.Draw(page)
    label(draw, (28, 33), "士小信 · 五档尺寸与热点", 26, anchor="lm", bold=True)
    label(draw, (28, 71), "红色标线对准热点中心。坐标按原图左上角为 (0, 0) 计算，向右、向下为正。", 16, MUTED, "lm")
    label(draw, (28, 107), "状态", 16, MUTED, "lm", True)
    for x, n, zoom in columns:
        label(draw, (x, 107), f"{n} px    ×{zoom}", 16, MUTED, bold=True)
    for index, state in enumerate(states):
        top = 132 + index*stride
        draw.line((24, top-4, page.width-24, top-4), fill=RULE)
        label(draw, (24, top+118), state["name"], 17, anchor="lm", bold=True, limit=146)
        label(draw, (24, top+148), state["role"], 14, MUTED, "lm")
        for x, n, zoom in columns:
            im = cursor(state["role"], n)
            if zoom > 1:
                im = im.resize((n*zoom, n*zoom), Image.Resampling.NEAREST)
            cy = top+139
            place(page, im, x, cy)
            hx, hy = state["hotspots"][str(n)]
            mark(draw, x-im.width//2+hx*zoom+zoom//2, cy-im.height//2+hy*zoom+zoom//2)
            label(draw, (x, top+284), f"({hx}, {hy})", 16, MUTED)
    save(page, "五档尺寸与热点检查.png")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    states = json.loads((ROOT / "状态映射.json").read_text(encoding="utf-8-sig"))["states"]
    checks = json.loads((ROOT / "验收/文件检查.json").read_text(encoding="utf-8"))["逐项检查"]
    points = {(entry["角色"], str(entry["尺寸"])): entry["热点"] for entry in checks}
    if len(points) != 85 or any(points[s["role"], n] != xy for s in states for n, xy in s["hotspots"].items()):
        raise ValueError("验收数据与预览使用的热点不符")
    overview(states)
    actual_size(states)
    comparison(states)
    hotspots(states)


if __name__ == "__main__":
    main()
