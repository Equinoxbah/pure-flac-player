"""在桌面/开始菜单创建 FLAC播放器 快捷方式，并注册文件关联。

用法： python tools/install_shortcut.py [--start-menu] [--default]
"""
from __future__ import annotations

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

APP_NAME = "FLAC播放器"
# 注意：exe 文件名保持 ASCII。PyInstaller 启动器在中文 exe 名下会解析不到
# _internal，导致进程 0xC0000409 静默崩溃；目录名与快捷方式名可以是中文。
EXE_NAME = "FLAC Player.exe"


def desktop_dir() -> str:
    """优先用真实的桌面路径（兼容 OneDrive 重定向）。"""
    try:
        import ctypes
        from ctypes import wintypes

        buf = ctypes.create_unicode_buffer(260)
        # CSIDL_DESKTOPDIRECTORY = 0x0010
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x0010, None, 0, buf) == 0 and buf.value:
            return buf.value
    except Exception:
        pass
    return os.path.join(os.path.expanduser("~"), "Desktop")


def start_menu_dir() -> str:
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(260)
        # CSIDL_PROGRAMS = 0x0002
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x0002, None, 0, buf) == 0 and buf.value:
            return buf.value
    except Exception:
        pass
    return os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows",
                        "Start Menu", "Programs")


def target() -> tuple[str, str, str]:
    """返回 (目标, 工作目录, 图标)。优先用打包好的 exe。"""
    exe = os.path.join(ROOT, "dist", APP_NAME, EXE_NAME)
    if os.path.exists(exe):
        return exe, os.path.dirname(exe), exe
    # 没打包时退回 pythonw + run.pyw
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    launcher = pythonw if os.path.exists(pythonw) else sys.executable
    return launcher, ROOT, os.path.join(ROOT, "build", "app.ico")


def make_link(lnk_path: str) -> None:
    exe, workdir, icon = target()
    pyw = os.path.join(ROOT, "run.pyw")
    # 只有用 python 启动时才需要把 run.pyw 当参数传进去
    is_python = os.path.basename(exe).lower().startswith("python")
    arguments = f'"{pyw}"' if is_python else ""
    ps = (
        "$W = New-Object -ComObject WScript.Shell;"
        f"$S = $W.CreateShortcut('{lnk_path}');"
        f"$S.TargetPath = '{exe}';"
        f"$S.Arguments = '{arguments}';"
        f"$S.WorkingDirectory = '{workdir}';"
        f"$S.IconLocation = '{icon}';"
        f"$S.Description = '{APP_NAME} - 无损音乐播放器';"
        "$S.WindowStyle = 1;"
        "$S.Save()"
    )
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                   check=True, capture_output=True)
    print("已创建快捷方式:", lnk_path)


def main(argv: list[str]) -> int:
    exe, workdir, icon = target()
    print("目标程序:", exe)
    print("工作目录:", workdir)

    desktop = desktop_dir()
    if os.path.isdir(desktop):
        make_link(os.path.join(desktop, f"{APP_NAME}.lnk"))

    if "--start-menu" in argv:
        sm = start_menu_dir()
        os.makedirs(sm, exist_ok=True)
        make_link(os.path.join(sm, f"{APP_NAME}.lnk"))

    if "--default" in argv:
        try:
            from flacplayer import fileassoc
            ok, msg = fileassoc.set_default()
            print(msg)
        except Exception as e:
            print("设置默认程序失败:", e)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
