"""独立读取发布 ZIP，逐帧验证、导出检查图片，并生成验收记录。"""

import csv
import ctypes as ct
import hashlib
import json
import os
import platform
import struct
import tempfile
import zipfile
from ctypes import wintypes as wt
from pathlib import Path

from PIL import Image, ImageChops


PROJECT = Path(__file__).resolve().parents[1]
ZIP_NAME = "士小信_大表情版.zip"
SIZES = (32, 48, 64, 128, 256)
ROLES = ("Arrow Help AppStarting Wait Crosshair IBeam NWPen No SizeNS SizeWE "
         "SizeNWSE SizeNESW SizeAll UpArrow Hand Pin Person").split()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def frames(data):
    reserved, kind, count = struct.unpack_from("<3H", data)
    require((reserved, kind, count) == (0, 2, 5), "CUR 文件头不符合静态五档指针要求")
    end = 6 + 16 * count
    entries = []
    for index in range(count):
        width, height, palette, zero, x, y, length, start = struct.unpack_from(
            "<4B2H2I", data, 6 + index * 16)
        n = width or 256
        require(n == (height or 256) and palette == zero == 0, "CUR 目录尺寸或保留字段异常")
        require(x < n and y < n, "CUR 热点超出画布")
        require(start >= end and start + length <= len(data), "CUR 数据偏移或长度越界")
        entries.append((start, length, n, x, y))
    require(sorted(e[2] for e in entries) == list(SIZES), "尺寸集合有误")
    for start, length, n, x, y in sorted(entries):
        require(start == end, "CUR 图像数据重叠或存在间隙")
        end = start + length
        header, width, height, planes, bpp, compression = struct.unpack_from("<IiiHHI", data, start)
        require((header, width, height, planes, bpp, compression) == (40, n, 2*n, 1, 32, 0),
                f"{n} px DIB 文件头错误")
        stride = 4 * ((n + 31) // 32)
        require(length == 40 + 4*n*n + stride*n, f"{n} px DIB 长度错误")
        first, last = start + 40, start + 40 + 4*n*n
        image = Image.frombytes("RGBA", (n, n), data[first:last], "raw", "BGRA", 0, -1)
        alpha = image.getchannel("A")
        require(alpha.getextrema()[0] == 0 and alpha.getextrema()[1] > 0, "图像缺少透明区或角色像素")
        mask = Image.frombytes("1", (n, n), data[last:end], "raw", "1", stride, -1)
        expected = alpha.point(lambda a: 255 if a == 0 else 0).convert("1")
        require(mask.tobytes() == expected.tobytes(), "DIB 透明蒙版与 alpha 不符")
        # RT_CURSOR 的前四字节为热点，后接 CUR 中未经重编码的原始 DIB。
        yield n, (x, y), image, struct.pack("<HH", x, y) + data[start:end]
    require(end == len(data), "CUR 尾部存在额外数据")


def verify_inf(raw, files):
    require(raw.startswith(b"\xff\xfe"), "INF 缺少 UTF-16LE BOM")
    sections = {}
    for line in raw.decode("utf-16").splitlines():
        line = line.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
            require(section not in sections, "INF 有重复节")
            sections[section] = []
        else:
            sections[section].append(line)
    require(sections["Version"] == ['Signature="$Windows NT$"'], "INF 签名有误")
    require(sections["DefaultInstall"] == ["CopyFiles=Cursor.Files", "AddReg=Register.Scheme"],
            "安装入口有误")
    require(sections["Cursor.Files"] == files, "INF 复制文件不符")
    require(sections["DestinationDirs"] == [r"Cursor.Files=10,Cursors\ShiXiaoXinExpress"], "目标目录有误")
    require(sections["SourceDisksFiles"] == [name + "=1" for name in files], "源盘文件名有误")
    require(len(sections["Register.Scheme"]) == 1, "安装涉及额外的注册表行")
    fields = next(csv.reader(sections["Register.Scheme"]))
    require(fields[:4] == ["HKCU", r"Control Panel\Cursors\Schemes", "士小信·大表情版", "0x00000000"]
            and len(fields) == 5, "INF 命名方案注册方式错误")
    require(fields[4].split(",") == [r"%10%\Cursors\ShiXiaoXinExpress" + "\\" + name for name in files],
            "INF 方案角色顺序或路径有误")


class IconInfo(ct.Structure):
    _fields_ = [("is_icon", wt.BOOL), ("x", wt.DWORD), ("y", wt.DWORD),
                ("mask", wt.HBITMAP), ("color", wt.HBITMAP)]


class Bitmap(ct.Structure):
    _fields_ = [("kind", wt.LONG), ("width", wt.LONG), ("height", wt.LONG),
                ("row_bytes", wt.LONG), ("planes", wt.WORD), ("bpp", wt.WORD),
                ("bits", wt.LPVOID)]


class DibHeader(ct.Structure):
    _fields_ = [("size", wt.DWORD), ("width", wt.LONG), ("height", wt.LONG),
                ("planes", wt.WORD), ("bpp", wt.WORD), ("compression", wt.DWORD),
                ("bytes", wt.DWORD), ("xppm", wt.LONG), ("yppm", wt.LONG),
                ("colors", wt.DWORD), ("important", wt.DWORD)]


class InfContext(ct.Structure):
    _fields_ = [("Inf", wt.LPVOID), ("CurrentInf", wt.LPVOID),
                ("Section", wt.UINT), ("Line", wt.UINT)]


class WindowsReader:
    """使用 Windows 只读加载函数。这里不调用安装、复制、注册表或切换指针的 API。"""

    def __init__(self):
        self.user = ct.WinDLL("user32", use_last_error=True)
        self.gdi = ct.WinDLL("gdi32", use_last_error=True)
        self.setup = ct.WinDLL("setupapi", use_last_error=True)
        self.user.LoadImageW.argtypes = [wt.HANDLE, wt.LPCWSTR, wt.UINT, ct.c_int, ct.c_int, wt.UINT]
        self.user.LoadImageW.restype = wt.HANDLE
        self.user.CreateIconFromResourceEx.argtypes = [
            wt.LPVOID, wt.DWORD, wt.BOOL, wt.DWORD, ct.c_int, ct.c_int, wt.UINT]
        self.user.CreateIconFromResourceEx.restype = wt.HANDLE
        self.user.GetIconInfo.argtypes = [wt.HANDLE, ct.POINTER(IconInfo)]
        self.user.DestroyCursor.argtypes = [wt.HANDLE]
        self.gdi.GetObjectW.argtypes = [wt.HANDLE, ct.c_int, wt.LPVOID]
        self.gdi.DeleteObject.argtypes = [wt.HANDLE]
        self.gdi.CreateCompatibleDC.argtypes = [wt.HANDLE]
        self.gdi.CreateCompatibleDC.restype = wt.HANDLE
        self.gdi.DeleteDC.argtypes = [wt.HANDLE]
        self.gdi.CreateDIBSection.argtypes = [wt.HANDLE, ct.POINTER(DibHeader), wt.UINT,
                                               ct.POINTER(wt.LPVOID), wt.HANDLE, wt.DWORD]
        self.gdi.CreateDIBSection.restype = wt.HANDLE
        self.gdi.SelectObject.argtypes = [wt.HANDLE, wt.HANDLE]
        self.gdi.SelectObject.restype = wt.HANDLE
        self.user.DrawIconEx.argtypes = [wt.HANDLE, ct.c_int, ct.c_int, wt.HANDLE, ct.c_int,
                                         ct.c_int, wt.UINT, wt.HANDLE, wt.UINT]
        self.setup.SetupOpenInfFileW.argtypes = [wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ct.POINTER(wt.UINT)]
        self.setup.SetupOpenInfFileW.restype = wt.HANDLE
        self.setup.SetupCloseInfFile.argtypes = [wt.HANDLE]
        self.setup.SetupFindFirstLineW.argtypes = [wt.HANDLE, wt.LPCWSTR, wt.LPCWSTR, ct.POINTER(InfContext)]
        self.setup.SetupGetStringFieldW.argtypes = [ct.POINTER(InfContext), wt.DWORD, wt.LPWSTR, wt.DWORD, ct.POINTER(wt.DWORD)]
        self.setup.SetupGetSourceFileLocationW.argtypes = [wt.HANDLE, ct.POINTER(InfContext), wt.LPCWSTR,
                                                            ct.POINTER(wt.UINT), wt.LPWSTR, wt.DWORD, ct.POINTER(wt.DWORD)]

    @staticmethod
    def check(ok):
        if not ok:
            raise ct.WinError(ct.get_last_error())

    def check_render(self, handle, image, label):
        """在内存 DC 上采样原生的深浅底色渲染。两种整数混色的通道误差上限为 2。"""
        n = image.width
        dc = self.gdi.CreateCompatibleDC(None)
        self.check(dc)
        dib = old = None
        try:
            header = DibHeader(40, n, -n, 1, 32, 0, 0, 0, 0, 0, 0)
            bits = wt.LPVOID()
            dib = self.gdi.CreateDIBSection(dc, ct.byref(header), 0, ct.byref(bits), None, 0)
            self.check(dib)
            old = self.gdi.SelectObject(dc, dib)
            self.check(old)
            for gray in (0, 255):
                ct.memset(bits, gray, n*n*4)
                self.check(self.user.DrawIconEx(dc, 0, 0, handle, n, n, 0, None, 3))
                self.gdi.GdiFlush()
                actual = Image.frombytes("RGBA", (n, n), ct.string_at(bits, n*n*4),
                                         "raw", "BGRA").convert("RGB")
                background = Image.new("RGBA", (n, n), (gray, gray, gray, 255))
                expected = Image.alpha_composite(background, image).convert("RGB")
                diff = max(hi for _, hi in ImageChops.difference(actual, expected).getextrema())
                require(diff <= 2, f"{label} 底色 {gray} 的原生渲染有误，最大通道差 {diff}")
        finally:
            if old:
                self.gdi.SelectObject(dc, old)
            if dib:
                self.gdi.DeleteObject(dib)
            self.gdi.DeleteDC(dc)

    def load_file(self, path):
        # 让系统自行选帧，检查完整文件能否作为鼠标指针加载。
        handle = self.user.LoadImageW(None, str(path), 2, 0, 0, 0x10 | 0x40)
        self.check(handle)
        self.check(self.user.DestroyCursor(handle))

    def cursor(self, path, n, hotspot, image, resource):
        # 在辅助功能放大指针时，LoadImageW 可能会改选其他尺寸。
        # 逐帧验证直接使用独立的 RT_CURSOR，避免受当前桌面设置影响。
        handle = self.user.CreateIconFromResourceEx(
            resource, len(resource), False, 0x00030000, n, n, 0)
        self.check(handle)
        info = IconInfo()
        try:
            self.check(self.user.GetIconInfo(handle, ct.byref(info)))
            require(not info.is_icon and (info.x, info.y) == hotspot,
                    f"{path.name}/{n} Win32 热点 {(info.x, info.y)} 与 {hotspot} 不同")
            bitmap = Bitmap()
            self.check(self.gdi.GetObjectW(info.color, ct.sizeof(bitmap), ct.byref(bitmap)))
            require((bitmap.width, bitmap.height) == (n, n), f"{path.name}/{n} Win32 位图尺寸有误")
            self.check_render(handle, image, f"{path.name}/{n}")
        finally:
            for bitmap in (info.color, info.mask):
                if bitmap:
                    self.gdi.DeleteObject(bitmap)
            self.user.DestroyCursor(handle)

    def inf(self, path, files):
        error_line = wt.UINT()
        handle = self.setup.SetupOpenInfFileW(str(path), None, 2, ct.byref(error_line))
        self.check(handle and handle != ct.c_void_p(-1).value)
        try:
            context = InfContext()
            self.check(self.setup.SetupFindFirstLineW(handle, "Register.Scheme", None, ct.byref(context)))
            expanded = ct.create_unicode_buffer(8192)
            self.check(self.setup.SetupGetStringFieldW(ct.byref(context), 5, expanded, len(expanded), None))
            destination = Path(os.environ["WINDIR"]) / "Cursors" / "ShiXiaoXinExpress"
            require([Path(s) for s in expanded.value.split(",")] == [destination / name for name in files],
                    "SetupAPI 展开后的 17 个目标路径不符")
            source = ct.create_unicode_buffer(260)
            for name in files:
                disk = wt.UINT()
                self.check(self.setup.SetupGetSourceFileLocationW(handle, None, name, ct.byref(disk),
                                                                  source, len(source), None))
                require(disk.value == 1 and (path.parent / source.value / name).is_file(),
                        f"SetupAPI 的源文件位置有误：{name}")
        finally:
            self.setup.SetupCloseInfFile(handle)


def verify(project=PROJECT):
    archive_path = project.parent / ZIP_NAME
    states = json.loads((project / "状态映射.json").read_text("utf-8-sig"))["states"]
    require([s["role"] for s in states] == ROLES, "映射表的系统角色顺序有误")
    files = [s["file"] for s in states]
    require(len(set(files)) == 17 and all(Path(name).name == name and name.endswith(".cur")
                                          for name in files), "映射表的文件名有误")
    acceptance = project / "验收"
    win = WindowsReader() if os.name == "nt" else None
    report = {"压缩包": ZIP_NAME, "SHA256": hashlib.sha256(archive_path.read_bytes()).hexdigest(),
              "运行环境": platform.platform(), "文件数": 17, "内嵌尺寸": list(SIZES), "逐项检查": []}
    with zipfile.ZipFile(archive_path) as archive, tempfile.TemporaryDirectory() as temp:
        require(sorted(archive.namelist()) == sorted(files + ["Install.inf", "中文安装说明.txt", "检查指针尺寸.cmd"]),
                "ZIP 成员与预期不符")
        require(archive.read("检查指针尺寸.cmd") == (project / "检查指针尺寸.cmd").read_bytes(),
                "指针实际尺寸检查工具与工程不符")
        guide = archive.read("中文安装说明.txt").decode("utf-8-sig")
        require(all(word in guide for word in ("士小信·大表情版", "64 px", "main.cpl", "Windows 默认")),
                "中文安装说明不完整")
        require(archive.testzip() is None, "ZIP CRC 校验失败")
        unpacked = Path(temp)
        archive.extractall(unpacked)
        inf = unpacked / "Install.inf"
        verify_inf(inf.read_bytes(), files)
        if win:
            win.inf(inf, files)
        for state in states:
            path = unpacked / state["file"]
            extracted = acceptance / "回读" / state["role"]
            extracted.mkdir(parents=True, exist_ok=True)
            if win:
                win.load_file(path)
            for n, hot, image, resource in frames(path.read_bytes()):
                require(list(hot) == state["hotspots"][str(n)], f"{path.name}/{n} 映射表热点有误")
                require(image.getpixel(hot)[3] >= 125, f"{path.name}/{n} 热点落在透明区域")
                with Image.open(project / "PNG" / state["role"] / f"{n}.png") as master:
                    require(master.size == (n, n) and image.tobytes() == master.convert("RGBA").tobytes(),
                            f"{path.name}/{n} 还原后的 RGBA 像素与母版不同")
                if win:
                    win.cursor(path, n, hot, image, resource)
                image.save(extracted / f"{n}.png")
                report["逐项检查"].append({"角色": state["role"], "文件": path.name, "尺寸": n,
                                         "热点": list(hot), "原生加载": bool(win)})
    report["文件检查"] = "85 个目录项、热点、DIB 和 AND 蒙版、母版逐像素对比及 17 项 INF 映射已通过"
    report["Windows 原生检查"] = ("LoadImageW 加载 17 个完整 CUR 文件通过，"
                              "85 帧通过 CreateIconFromResourceEx、GetIconInfo 和 GetObjectW，"
                              "DrawIconEx 在黑白底上的 170 幅原生渲染与 PNG 混色比对通过，"
                              "SetupAPI 解析 17 项源/目标路径通过" if win else "未执行")
    report["检查范围"] = "构建脚本不更改系统设置。INF 安装、切换与恢复、桌面交互和跨版本显示需另行验证。"
    result = acceptance / "文件检查.json"
    result.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", "utf-8")
    return result


if __name__ == "__main__":
    print(verify())
