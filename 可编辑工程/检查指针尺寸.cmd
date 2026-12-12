@echo off
setlocal
set "SXX_CURSOR_FILE=%~f0"
powershell.exe -NoLogo -NoProfile -Command "$ErrorActionPreference='Stop'; $source=[IO.File]::ReadAllText($env:SXX_CURSOR_FILE,[Text.Encoding]::UTF8); Add-Type -TypeDefinition $source.Substring($source.LastIndexOf('using System;')); [CursorReadout]::Measure()"
set "check_result=%errorlevel%"
if /i not "%~1"=="--quiet" pause
exit /b %check_result%

using System;
using System.Runtime.InteropServices;
using System.Threading;
using Microsoft.Win32;

public static class CursorReadout
{
    // GetIconInfo 能返回缩放前的兼容位图。这里从 DXGI 读取独立指针的形状信息。
    // 不映射、复制或保存桌面纹理。未提供独立指针时，只报告系统设置。
    [StructLayout(LayoutKind.Sequential)]
    struct FrameInfo
    {
        public long present, mouseUpdate;
        public uint accumulated, coalesced, masked;
        public int left, top, visible;
        public uint metadataBytes, pointerBytes;
    }
    [StructLayout(LayoutKind.Sequential)]
    struct Shape
    {
        public uint type, width, height, pitch;
        public int hotX, hotY;
    }
    [DllImport("user32.dll", EntryPoint="SystemParametersInfoW")]
    static extern bool SystemParametersInfo(uint action, uint param, out uint value, uint flags);
    [DllImport("dxgi.dll")]
    static extern int CreateDXGIFactory1(ref Guid iid, out IntPtr factory);
    [DllImport("d3d11.dll")]
    static extern int D3D11CreateDevice(IntPtr adapter, int type, IntPtr software, uint flags,
        IntPtr levels, uint count, uint sdk, out IntPtr device, IntPtr level, IntPtr context);

    delegate int Enumerate(IntPtr obj, uint index, out IntPtr item);
    delegate int DuplicateOutput(IntPtr output, IntPtr device, out IntPtr duplication);
    delegate int AcquireNextFrame(IntPtr duplication, uint timeout, out FrameInfo frame, out IntPtr texture);
    delegate int GetFramePointerShape(IntPtr duplication, uint size, IntPtr data, out uint needed, out Shape shape);
    delegate int ReleaseFrame(IntPtr duplication);

    static T Method<T>(IntPtr obj, int index) where T : class
    {
        IntPtr method = Marshal.ReadIntPtr(Marshal.ReadIntPtr(obj), index * IntPtr.Size);
        return Marshal.GetDelegateForFunctionPointer(method, typeof(T)) as T;
    }
    static void Release(IntPtr obj)
    {
        if (obj != IntPtr.Zero) Marshal.Release(obj);
    }
    static bool ReadPointer(IntPtr output, IntPtr device, out Shape shape)
    {
        shape = new Shape();
        IntPtr output1 = IntPtr.Zero, dup = IntPtr.Zero;
        Guid iid = new Guid("00cddea8-939b-4b83-a340-a685226666cc"); // IDXGIOutput1
        try
        {
            if (Marshal.QueryInterface(output, ref iid, out output1) < 0) return false;
            if (Method<DuplicateOutput>(output1, 22)(output1, device, out dup) < 0) return false;
            for (int attempt = 0; attempt < 3; ++attempt)
            {
                FrameInfo frame;
                IntPtr texture;
                if (Method<AcquireNextFrame>(dup, 8)(dup, 120, out frame, out texture) < 0) continue;
                IntPtr data = IntPtr.Zero;
                try
                {
                    if (frame.visible == 0 || frame.pointerBytes == 0) continue;
                    data = Marshal.AllocHGlobal(checked((int)frame.pointerBytes));
                    uint needed;
                    if (Method<GetFramePointerShape>(dup, 11)(dup, frame.pointerBytes, data, out needed, out shape) == 0)
                    {
                        if (shape.type == 1) shape.height /= 2;  // 单色指针含 AND 和 XOR 两层。
                        return shape.width > 0 && shape.height > 0;
                    }
                }
                finally
                {
                    if (data != IntPtr.Zero) Marshal.FreeHGlobal(data);
                    Release(texture);
                    Method<ReleaseFrame>(dup, 14)(dup);
                }
            }
            return false;
        }
        finally { Release(dup); Release(output1); }
    }
    static bool FindPointer(out Shape shape)
    {
        shape = new Shape();
        Guid iid = new Guid("770aae78-f26f-4dba-a829-253c83d1b387"); // IDXGIFactory1
        IntPtr factory;
        if (CreateDXGIFactory1(ref iid, out factory) < 0) return false;
        try
        {
            IntPtr adapter;
            for (uint i = 0; Method<Enumerate>(factory, 12)(factory, i, out adapter) == 0; ++i)
            {
                IntPtr device = IntPtr.Zero;
                try
                {
                    if (D3D11CreateDevice(adapter, 0, IntPtr.Zero, 0, IntPtr.Zero, 0, 7,
                                         out device, IntPtr.Zero, IntPtr.Zero) < 0) continue;
                    IntPtr output;
                    for (uint j = 0; Method<Enumerate>(adapter, 7)(adapter, j, out output) == 0; ++j)
                    {
                        try { if (ReadPointer(output, device, out shape)) return true; }
                        finally { Release(output); }
                    }
                }
                finally { Release(device); Release(adapter); }
            }
            return false;
        }
        finally { Release(factory); }
    }
    public static void Measure()
    {
        Console.WriteLine("请把指针移到桌面空白处，3 秒后读取指针尺寸。");
        Thread.Sleep(3000);
        const string path = @"HKEY_CURRENT_USER\Control Panel\Cursors";
        Console.WriteLine("当前方案    {0}", Registry.GetValue(path, "", ""));
        uint size;
        if (!SystemParametersInfo(0x2028, 0, out size, 0))
            size = Convert.ToUInt32(Registry.GetValue(path, "CursorBaseSize", 0));
        if (size != 0) Console.WriteLine("系统基础大小    {0} px", size);
        Shape shape;
        try
        {
            if (FindPointer(out shape))
            {
                Console.WriteLine("实际指针画布    {0} × {1} px", shape.width, shape.height);
                Console.WriteLine("当前热点        ({0}, {1})", shape.hotX, shape.hotY);
                if (shape.width == 64 && shape.height == 64)
                    Console.WriteLine("已达到 64 px。");
                else
                    Console.WriteLine("如需调整，请按 Win + U 打开鼠标指针大小设置。");
                return;
            }
        }
        catch (ExternalException) {}
        catch (DllNotFoundException) {}
        catch (EntryPointNotFoundException) {}
        Console.WriteLine("暂未读到可见指针的独立图像。系统基础大小仅供参考，请移到本机桌面空白处重试。");
    }
}
