"""跨平台子进程隐藏 / 管理员权限相关工具。

Windows 上, ffmpeg / ffprobe 这类控制台子系统程序被 Popen 拉起时,
即使加了 CREATE_NO_WINDOW, 个别环境仍会闪出黑窗口。这里同时叠加
STARTUPINFO(SW_HIDE) 作为双保险, 确保子进程控制台窗口完全不可见。

另外提供 Windows 管理员权限检测与"以管理员身份重启"能力:
读取裸盘 (\\\\.\\PhysicalDriveN) 必须有管理员令牌, 非管理员时
DiskRead.dll 会直接崩溃, 因此需要在需要时提示用户提权。

用法::

    from .platform_util import hidden_subprocess_kwargs
    proc = subprocess.Popen(cmd, stdout=PIPE, stderr=PIPE,
                            **hidden_subprocess_kwargs())
"""
from __future__ import annotations

import os
import subprocess
import sys

# 缓存, 避免每次调用都重建 STARTUPINFO 对象
_HIDDEN_KWARGS: "dict | None" = None

# 缓存提权状态 (进程生命周期内不变)
_ELEVATED: "bool | None" = None


def hidden_subprocess_kwargs() -> dict:
    """返回可直接 ** 展开到 subprocess.Popen / subprocess.run 的隐藏窗口参数。

    非 Windows 平台返回空字典 (POSIX 没有控制台窗口概念)。
    """
    global _HIDDEN_KWARGS
    if _HIDDEN_KWARGS is not None:
        return _HIDDEN_KWARGS
    if sys.platform != "win32":
        _HIDDEN_KWARGS = {}
        return _HIDDEN_KWARGS
    kwargs: dict = {"creationflags": subprocess.CREATE_NO_WINDOW}
    try:
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = subprocess.SW_HIDE
        kwargs["startupinfo"] = si
    except Exception:
        # 极端情况下 STARTUPINFO 不可用, 至少保留 CREATE_NO_WINDOW
        pass
    _HIDDEN_KWARGS = kwargs
    return _HIDDEN_KWARGS


# ---------------------------------------------------------------------------
# 管理员权限
# ---------------------------------------------------------------------------
def is_elevated() -> bool:
    """当前进程是否拥有管理员权限 (已提权)。非 Windows 平台返回 False。"""
    global _ELEVATED
    if _ELEVATED is not None:
        return _ELEVATED
    if sys.platform != "win32":
        _ELEVATED = False
        return _ELEVATED
    try:
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

        # TOKEN_QUERY = 0x0008, TokenElevation = 20
        token = ctypes.c_void_p()
        # GetCurrentProcess returns a pointer-sized pseudo handle (-1).
        # ctypes' default int conversion truncates it on 64-bit Windows.
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        advapi32.OpenProcessToken.argtypes = (
            ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_void_p))
        if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008,
                                         ctypes.byref(token)):
            _ELEVATED = False
            return _ELEVATED
        try:
            elevation = ctypes.c_ulong(0)
            size = ctypes.c_ulong(0)
            ok = advapi32.GetTokenInformation(
                token, 20, ctypes.byref(elevation),
                ctypes.sizeof(elevation), ctypes.byref(size))
            _ELEVATED = bool(ok and elevation.value)
        finally:
            kernel32.CloseHandle(token)
    except Exception:
        _ELEVATED = False
    return _ELEVATED


def _quote(arg: str) -> str:
    """按 Windows 命令行规则引用参数。"""
    if arg and not any(c in arg for c in ' \t"'):
        return arg
    return '"' + arg.replace('"', '\\"') + '"'


def relaunch_as_admin(extra_args: "list[str] | None" = None) -> bool:
    """以管理员身份重新启动当前程序 (弹出 UAC)。

    成功返回 True; 用户取消 UAC 或平台不支持返回 False
    (取消时 ShellExecuteW 返回 <= 32 的错误码)。

    注意: 新进程是独立的, 调用方应在返回 True 后退出当前实例,
    否则会出现两个窗口同时占着 SD 卡。
    """
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        # 已打包时 sys.executable 就是 exe; 源码运行时用 python + 脚本路径
        if getattr(sys, "frozen", False):
            exe = sys.executable
            args = list(sys.argv[1:])
        else:
            exe = sys.executable
            args = [os.path.abspath(sys.argv[0])] + list(sys.argv[1:])
        args.extend(extra_args or [])

        params = " ".join(_quote(a) for a in args)
        rc = shell32.ShellExecuteW(
            None, "runas", exe, params or None,
            os.path.dirname(os.path.abspath(exe)) or None, 1)
        return int(rc) > 32
    except Exception:
        return False
