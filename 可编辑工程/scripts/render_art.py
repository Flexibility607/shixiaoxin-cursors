"""从士小信近景图集导出透明母版、五档成品图像及其热点。"""

import argparse
import hashlib
import json
import math
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter
from scipy import ndimage


ROOT = Path(__file__).resolve().parents[1]
SIZES = (32, 48, 64, 128, 256)
THEME = "士小信·大表情版"

# Each box uses exclusive right/bottom coordinates. Each anchor is a point in
# the original 1254 px atlas, including its gutters. The division between cells
# differs across sheets, most noticeably at the ends of the two vertical arrows.
ART = {
    "Arrow": ("普通选择", 1, (20, 2, 618, 614), (48, 86), "双翼抱住箭身，抬眼看向左上角"),
    "Help": ("帮助选择", 6, (644, 55, 1190, 628), (678, 113), "歪头挠脑，睁大眼睛望向箭尖"),
    "AppStarting": ("后台运行", 5, (18, 675, 596, 1247), (41, 694), "抱着箭头向前冲，右上方显示等待环"),
    "Wait": ("忙碌", 6, (129, 26, 540, 653), (334, 451), "双翅搭在钟沿，闭眼小憩"),
    "Crosshair": ("精确选择", 6, (57, 691, 621, 1215), (196, 853), "单眼瞄准，翼尖扶住准星右端"),
    "IBeam": ("文本选择", 6, (689, 694, 1190, 1222), (785, 947), "从底部横线旁探头看字"),
    "NWPen": ("手写", 2, (65, 635, 595, 1254), (131, 1241), "低头握住铅笔，视线落在笔尖"),
    "No": ("不可用", 5, (21, 5, 601, 665), (162, 530), "皱眉交叉双翼，禁止环置于左下"),
    "SizeNS": ("垂直调整", 3, (21, 5, 619, 631), (144, 326), "双翼攀住竖杆，仰头向上看"),
    "SizeWE": ("水平调整", 3, (618, 5, 1242, 630), (925, 538), "笑着向两边拉开横杆"),
    "SizeNWSE": ("西北–东南调整", 3, (17, 630, 615, 1254), (268, 1007), "皱眉使劲把斜杆向左上拉"),
    "SizeNESW": ("东北–西南调整", 3, (617, 630, 1235, 1254), (970, 1010), "朝右上方仰头用力抬起斜杆"),
    "SizeAll": ("移动", 4, (635, 0, 1244, 630), (866, 417), "一翅腾起，另一翅抓住四向箭头"),
    "UpArrow": ("候选选择", 4, (34, 636, 609, 1252), (150, 657), "托住单箭头向上仰望"),
    "Hand": ("链接选择", 1, (635, 4, 1254, 619), (653, 368), "眨眼向左伸翼，指尖点击"),
    "Pin": ("位置选择", 4, (622, 631, 1244, 1247), (777, 1221), "抱住红色定位标记向下看"),
    "Person": ("人员选择", 2, (643, 631, 1218, 1254), (739, 971), "敬礼并举起头像徽记，以手形的食指点击"),
}

# The active tips are found again after resampling. Other roles click at a
# fixed geometric landmark (I-beam center, clock axle, or arrow midpoint).
TIP = {
    "Arrow": (-1, -1), "Help": (-1, -1), "AppStarting": (-1, -1),
    "Hand": (-1, 0), "UpArrow": (0, -1), "NWPen": (-1, .74), "Pin": (0, 1),
}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


@lru_cache(maxsize=6)
def atlas(number):
    path, = sorted((ROOT / "原画图集").glob(f"{number:02}_*.png"))
    with Image.open(path) as source:
        if source.size != (1254, 1254) or source.mode != "RGBA":
            raise ValueError(f"需要按新图集尺寸更新取景框及锚点：{path.name}")
        return source.copy(), path.relative_to(ROOT).as_posix()


def keep_artwork(mask):
    """Remove unconnected alpha specks and fill only tiny interior defects."""
    components, _ = ndimage.label(mask, np.ones((3, 3), dtype=bool))
    areas = np.bincount(components.ravel())
    areas[0] = 0
    keep = areas[components] >= 1200
    background, _ = ndimage.label(~keep)
    holes = np.bincount(background.ravel())
    filled = keep | (holes[background] <= 45)
    return ndimage.binary_closing(filled, iterations=1)


def clean_alpha(cutout):
    # White feathers and the whites of the eyes are opaque in the original.
    # Work only from alpha; recover boundary colors from adjacent solid pixels.
    rgba = np.asarray(cutout).copy()
    a = rgba[:, :, 3]
    mask = keep_artwork(a >= 143)
    smooth = ndimage.gaussian_filter(mask.astype(np.float32), sigma=1.05)
    alpha = np.clip((smooth - .22) / .56, 0, 1)
    near_edge = (alpha > 0) & (a < 238)
    interior = (a >= 238) & mask
    nearest = ndimage.distance_transform_edt(~interior, return_distances=False, return_indices=True)
    rgba[near_edge, :3] = rgba[tuple(nearest[:, near_edge])][:, :3]
    rgba[:, :, 3] = np.rint(alpha * 255).astype(np.uint8)
    rgba[alpha == 0] = 0
    return Image.fromarray(rgba)


def text_spacing(art, rect):
    """Keep the thin stem intact and tuck the peeking head down by the lower serif."""
    left, top = rect[:2]
    # The head and flipper meet the I-beam only on its lower bar.
    # Each piece uses the unmodified pixel data of the same transparent source.
    def piece(x0, y0, x1, y1):
        return art.crop((x0-left, y0-top, x1-left, y1-top))

    result = Image.new("RGBA", art.size)
    result.alpha_composite(piece(699, 698, 866, 771), (699-left, 698-top))
    result.alpha_composite(piece(740, 771, 802, 1155), (740-left, 771-top))
    result.alpha_composite(piece(699, 1155, 840, 1195), (699-left, 1155-top))
    # Extend the original cap to the hand, with no extra shape in the center.
    end = piece(815, 1162, 830, 1188).resize((37, 26), Image.Resampling.LANCZOS)
    result.alpha_composite(end, (838-left, 1162-top))
    head = piece(803, 790, 1185, 1212)
    head.paste((0, 0, 0, 0), (0, 1155-790, 840-803, 1212-790))
    factor = .70
    size = tuple(round(v * factor) for v in head.size)
    position = (870-left-round((840-803)*factor), 1173-top-round((1173-790)*factor))
    result.alpha_composite(head.resize(size, Image.Resampling.LANCZOS), position)
    return result


def extract(role):
    name, number, rect, anchor, pose = ART[role]
    source, filename = atlas(number)
    image = clean_alpha(source.crop(rect))
    if role == "IBeam":
        image = text_spacing(image, rect)
    bounds = image.getchannel("A").getbbox()
    if not bounds or 0 in bounds[:2] or bounds[2] == image.width or bounds[3] == image.height:
        raise ValueError(f"{role} 的裁剪边界需要扩大")
    master = image.crop(bounds)
    hotspot = [anchor[i] - rect[i] - bounds[i] for i in range(2)]
    if master.getpixel(tuple(hotspot))[3] < 100:
        raise ValueError(f"{role} 的母版锚点不在实体像素内")
    master_path = ROOT / "透明母版" / f"{role}.png"
    master_path.parent.mkdir(exist_ok=True)
    master.save(master_path)
    return master, {
        "role": role, "name": name, "file": role.lower()+".cur", "pose": pose,
        "atlas": filename, "atlasCrop": list(rect), "atlasAnchor": list(anchor),
        "master": master_path.relative_to(ROOT).as_posix(), "masterAnchor": hotspot,
    }


def outline_distances(source, role):
    # Detect navy ink next to the outer edge. Spectacle rims and facial details
    # in the interior must not thicken with the arrow at small optical sizes.
    rgba = np.asarray(source)
    solid = rgba[:, :, 3] >= 128
    outer = ndimage.distance_transform_edt(~solid)
    if role not in ("Arrow", "Help", "AppStarting", "Crosshair", "SizeNS", "SizeWE",
                    "SizeNWSE", "SizeNESW", "SizeAll", "UpArrow"):
        return outer, None
    navy = (rgba[:, :, 0] < 60) & (rgba[:, :, 1] < 77) & (rgba[:, :, 2] < 115)
    on_edge = solid & ~ndimage.minimum_filter(solid, size=19)
    ink = ndimage.distance_transform_edt(~(navy & on_edge))
    return outer, ink


def with_rim(source, distances, radius, size, scale, role):
    rgba = np.asarray(source).astype(np.float32)
    outer, ink = distances
    if ink is not None and size in (32, 48):
        gain = .34 if role in ("SizeAll", "Crosshair", "UpArrow") else .23
        expansion = gain * (1 if size == 32 else .67) / scale
        grow = np.clip(expansion + .5 - ink, 0, 1) * (outer > 0)
        rgba[:, :, :3] = rgba[:, :, :3] * (1-grow[:, :, None]) + grow[:, :, None] * [16, 33, 66]
        rgba[:, :, 3] = np.maximum(rgba[:, :, 3], grow * 255)
        outer = np.minimum(outer, ink - expansion)
    edge = np.clip(radius + .5 - outer, 0, 1)
    old = rgba[:, :, 3] / 255
    weight = edge * (1 - old)
    new = old + weight
    rgba[:, :, :3] = ((rgba[:, :, :3] * old[:, :, None] + 255 * weight[:, :, None])
                       / np.maximum(new[:, :, None], 1e-6))
    rgba[:, :, 3] = new * 255
    return Image.fromarray(np.rint(rgba).astype(np.uint8))


def fit_tip(frame, role, x, y):
    if role not in TIP:
        return x, y
    dx, dy = TIP[role]
    radius = max(2, math.ceil(frame.width / 58))
    candidates = []
    for iy in range(max(0, y-radius), min(frame.height, y+radius+1)):
        for ix in range(max(0, x-radius), min(frame.width, x+radius+1)):
            r, g, b, a = frame.getpixel((ix, iy))
            if a < 180 or (r > 145 and g > 137 and b > 125):
                continue
            u, v = ix-x, iy-y
            if u*u + v*v > radius**2:
                continue
            progress = u*dx + v*dy
            offset = abs(u*dy - v*dx)
            candidates.append((progress - .85*offset, -offset, a, ix, iy))
    if not candidates:
        raise ValueError(f"{role}/{frame.width} 找不到实体尖端")
    return max(candidates)[-2:]


def render_sizes(master, state):
    role = state["role"]
    destination = ROOT / "PNG" / role
    destination.mkdir(parents=True, exist_ok=True)
    # Resize premultiplied RGBA with independent optical spacing at 32 and 48.
    pad = 36
    source = Image.new("RGBA", (master.width+2*pad, master.height+2*pad))
    source.alpha_composite(master, (pad, pad))
    distance = outline_distances(source, role)
    points = {}
    for size in SIZES:
        rim = {32: .83, 48: .91, 64: 1.02, 128: 1.78, 256: 3.12}[size]
        gap = rim + max(.72, size / 72)
        if size <= 48 and role in ("Crosshair", "SizeNS", "SizeWE", "SizeAll"):
            # Reserve room for both the heavier small-size edge and the
            # half-pixel centerline adjustment on even-sized canvases.
            gap += .55
        scale = (size-2*gap) / max(master.size)
        center_x = (size-master.width*scale)/2
        center_y = (size-master.height*scale)/2
        if role == "Crosshair":
            center_y = gap
        if role == "IBeam":
            center_x = gap
        if role == "NWPen":
            center_x = gap
        if role in ("Arrow", "AppStarting", "Help"):
            center_x = gap
        xy = [center_x, center_y]
        pt = [xy[i] + (p+.5)*scale for i, p in enumerate(state["masterAnchor"])]
        if role in ("IBeam", "Crosshair", "SizeNS", "SizeWE", "SizeAll"):
            # Align thin vertical/horizontal centers to the nearest pixel center.
            for i in range(2):
                delta = math.floor(pt[i])+.5-pt[i]
                xy[i] += delta
                pt[i] += delta
        rect = [-xy[0]/scale+pad, -xy[1]/scale+pad,
                (size-xy[0])/scale+pad, (size-xy[1])/scale+pad]
        decorated = with_rim(source, distance, rim/scale, size, scale, role)
        # A wide underlying margin can exceed the source padding even though
        # the artwork itself fits; use an explicit transparent sampling buffer.
        rect = np.array(rect)
        extra = max(0, math.ceil(max(-rect[0], -rect[1], rect[2]-source.width, rect[3]-source.height)))
        if extra:
            canvas = Image.new("RGBA", (source.width+extra*2, source.height+extra*2))
            canvas.alpha_composite(decorated, (extra, extra))
            rect += extra
            decorated = canvas
        frame = decorated.resize((size, size), Image.Resampling.LANCZOS, box=tuple(rect))
        a = frame.getchannel("A").point(lambda v: 0 if v < 7 else v)
        if size <= 64:
            amount = {32: 94, 48: 78, 64: 54}[size]
            frame = frame.convert("RGB").filter(ImageFilter.UnsharpMask(.72, amount, 4))
        frame.putalpha(a)
        frame.paste((0, 0, 0, 0), mask=a.point(lambda value: 0 if value else 255))
        px, py = fit_tip(frame, role, math.floor(pt[0]), math.floor(pt[1]))
        points[str(size)] = [px, py]
        frame.save(destination / f"{size}.png", optimize=True)
    state["hotspots"] = points


def render(roles=None, use_masters=False):
    source_map = read_json(ROOT / "素材来源.json")
    mapping_path = ROOT / "状态映射.json"
    previous = {}
    if mapping_path.exists():
        previous = {s["role"]: s for s in read_json(mapping_path)["states"]}
    if (roles or use_masters) and set(previous) != set(ART):
        raise ValueError("请先从完整图集重建一次。")
    for role in roles or ART:
        original = source_map[role]
        source_path = ROOT / original["copy"]
        if hashlib.sha256(source_path.read_bytes()).hexdigest() != original["sha256"]:
            raise ValueError(f"本地原图副本校验失败：{role}")
        if use_masters:
            state = previous[role]
            with Image.open(ROOT / state["master"]) as image:
                master = image.convert("RGBA")
        else:
            master, state = extract(role)
        state.update({
            "sourceProject": original["project"], "source": original["source"],
            "sourceCopy": original["copy"], "reference": original["cutout"],
        })
        render_sizes(master, state)
        previous[role] = state
        print(f"{role:<12} {master.size}  64 px {state['hotspots']['64']}")
    write_json(mapping_path, {
        "theme": THEME, "sizes": list(SIZES), "preferredSize": 64,
        "coordinateSystem": "左上角为 (0,0)，向右和向下为正。热点属于最终画布，取景框的右、下边界不含端点。",
        "states": [previous[r] for r in ART],
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--role", choices=ART, action="append")
    parser.add_argument("--from-masters", action="store_true")
    arguments = parser.parse_args()
    render(arguments.role, arguments.from_masters)
