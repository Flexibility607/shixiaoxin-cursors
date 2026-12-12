"""从五档透明 PNG 母版和状态映射构建静态 Windows 光标安装包。"""

import json
import os
import re
import struct
import tempfile
import zipfile
from pathlib import Path

from PIL import Image


PROJECT = Path(__file__).resolve().parents[1]
ZIP_NAME = "士小信_大表情版.zip"
SIZES = (32, 48, 64, 128, 256)
ROLES = (
    "Arrow", "Help", "AppStarting", "Wait", "Crosshair", "IBeam", "NWPen", "No",
    "SizeNS", "SizeWE", "SizeNWSE", "SizeNESW", "SizeAll", "UpArrow", "Hand",
    "Pin", "Person",
)

GUIDE = r"""士小信·大表情版  |  Windows 10 / 11

安装主题
1. 将整个 ZIP 解压到同一文件夹，保持 Install.inf 与 17 个 .cur 文件在同一层。
2. 右键 Install.inf 并选择“安装”。在 Windows 11 上，如果未显示该选项，先选择“显示更多选项”。按系统提示确认权限。
3. 若没有出现权限提示，先按 Win + R，输入 main.cpl 并回车，在“指针”页查看方案列表。若已显示“士小信·大表情版”，安装就已完成。
4. 若右键菜单缺少“安装”或方案列表里找不到新版，请按住 Shift 并右键 Install.inf，选择“复制文件地址”或“复制为路径”。按 Win + R，输入下一行，在末尾加一个空格并粘贴刚复制的文件路径，再按 Ctrl + Shift + Enter，以管理员身份运行并确认权限。
   rundll32.exe setupapi.dll,InstallHinfSection DefaultInstall 128

调到 64 px 并应用
1. 按 Win + U。在 Windows 11 打开“鼠标指针和触控”，在 Windows 10 打开“鼠标指针”。将指针大小滑块向右调，先试比默认值大两档。显示比例与系统版本都会影响最终尺寸。
2. 关闭原先打开的鼠标属性窗口。按 Win + R，输入 main.cpl 并回车。进入“指针”，在“方案”里选择“士小信·大表情版”，点击“应用”和“确定”。
3. 需要核对时，在解压目录双击“检查指针尺寸.cmd”。在三秒内将鼠标移到桌面空白处，看“实际指针画布”是否为 64 × 64 px。工具仅查询当前设置和指针形状，不保存屏幕内容。部分显卡或远程桌面只提供系统基础大小，此时请对照预览图。若调节大小使指针样式发生变化，请重新选择大表情版。
4. 安装目录为 Windows 文件夹下的 Cursors\ShiXiaoXinExpress。第一版“士小信”与本版可在方案列表中分别选择。

恢复默认指针
需要恢复原尺寸时，先到辅助功能将“大小”调回原来的位置。按 Win + R，输入 main.cpl 并回车。打开“指针”，选择“士小信”可回到第一版，选择“Windows 默认（系统方案）”可恢复系统默认指针，然后点击“应用”和“确定”。

每个静态 .cur 均包含 32、48、64、128 和 256 像素五幅图像，Windows 按请求尺寸选择图像。部分程序或网页会指定自己的鼠标指针。
"""


def dib_frame(image):
    """BITMAPINFOHEADER + 自底向上的 BGRA + 每行对齐 32 位的 AND 蒙版。"""
    size = image.width
    bottom_up = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    pixels = bottom_up.tobytes("raw", "BGRA")
    stride = ((size + 31) // 32) * 4
    mask = bytearray(stride * size)
    alpha = bottom_up.getchannel("A").tobytes()
    for y in range(size):
        for x in range(size):
            if alpha[y * size + x] == 0:
                mask[y * stride + x // 8] |= 0x80 >> (x % 8)
    header = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32,
                         0, len(pixels) + len(mask), 0, 0, 0, 0)
    return header + pixels + mask


def encode_cursor(project, state):
    directory = bytearray(struct.pack("<HHH", 0, 2, len(SIZES)))
    data = bytearray()
    start = 6 + 16 * len(SIZES)
    for size in SIZES:
        path = project / "PNG" / state["role"] / f"{size}.png"
        with Image.open(path) as image:
            if image.size != (size, size):
                raise ValueError(f"母版尺寸错误：{path}")
            frame = dib_frame(image.convert("RGBA"))
        x, y = state["hotspots"][str(size)]
        if not all(type(v) is int and 0 <= v < size for v in (x, y)):
            raise ValueError(f"{path.name} 热点无效：{(x, y)}")
        dim = size if size < 256 else 0
        directory.extend(struct.pack("<BBBBHHII", dim, dim, 0, 0, x, y,
                                     len(frame), start + len(data)))
        data.extend(frame)
    return directory + data


def installation_inf(files):
    folder = r"Cursors\ShiXiaoXinExpress"
    values = ",".join(f"%10%\\{folder}\\{name}" for name in files)
    lines = [
        "[Version]", 'Signature="$Windows NT$"', "",
        "[DefaultInstall]", "CopyFiles=Cursor.Files", "AddReg=Register.Scheme", "",
        "[DestinationDirs]", f"Cursor.Files=10,{folder}", "",
        "[SourceDisksNames]", '1="士小信·大表情版"', "",
        "[SourceDisksFiles]", *(f"{name}=1" for name in files), "",
        "[Cursor.Files]", *files, "",
        "[Register.Scheme]",
        f'HKCU,"Control Panel\\Cursors\\Schemes","士小信·大表情版",0x00000000,"{values}"', "",
    ]
    return b"\xff\xfe" + "\r\n".join(lines).encode("utf-16-le")


def build(project=PROJECT):
    states = json.loads((project / "状态映射.json").read_text("utf-8-sig"))["states"]
    if tuple(state["role"] for state in states) != ROLES:
        raise ValueError("状态映射缺少系统角色或顺序有误。")
    files = [state["file"] for state in states]
    if len(set(name.lower() for name in files)) != 17 or any(
        not re.fullmatch(r"[A-Za-z0-9_-]+\.cur", name) for name in files
    ):
        raise ValueError("请为 17 款光标分别指定独立的 ASCII .cur 文件名。")
    destination = project.parent / ZIP_NAME
    with tempfile.NamedTemporaryFile(dir=project.parent, suffix=".zip", delete=False) as tmp:
        temporary = Path(tmp.name)
    try:
        with zipfile.ZipFile(temporary, "w") as archive:
            def put(name, payload):
                info = zipfile.ZipInfo(name, date_time=(2026, 12, 12, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, payload)

            put("Install.inf", installation_inf(files))
            put("中文安装说明.txt", GUIDE.replace("\n", "\r\n").encode("utf-8-sig"))
            put("检查指针尺寸.cmd", (project / "检查指针尺寸.cmd").read_bytes())
            for state in states:
                put(state["file"], encode_cursor(project, state))
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination


if __name__ == "__main__":
    print(build())
