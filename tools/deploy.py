"""把打包好的程序安装到指定目录，并建立桌面快捷方式、注册文件关联。

用法：
    python tools/deploy.py                      # 默认装到 用户目录/FLAC播放器
    python tools/deploy.py "D:/MyPlayer"
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

APP_NAME = "FLAC播放器"
EXE_NAME = "FLAC Player.exe"   # exe 名保持 ASCII，见 README 说明
DEFAULT_TARGET = os.path.join(os.path.expanduser("~"), APP_NAME)


def build_dir() -> str:
    """打包产物目录。

    build_exe.bat 里的 NAME 是 ASCII（PyInstaller 对中文名不友好），
    所以产物在 dist/FLAC Player；旧版本曾产出 dist/FLAC播放器，两个都认，
    优先用 exe 更新（mtime 更晚）的那个，避免把旧构建装进去。
    """
    cands = [os.path.join(ROOT, "dist", n) for n in ("FLAC Player", APP_NAME)]
    have = [d for d in cands if os.path.isfile(os.path.join(d, EXE_NAME))]
    if not have:
        return cands[0]
    if len(have) == 1:
        return have[0]
    return max(have, key=lambda d: os.path.getmtime(os.path.join(d, EXE_NAME)))


def _shell_folder(csidl: int, fallback: str) -> str:
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buf) == 0 and buf.value:
            return buf.value
    except Exception:
        pass
    return fallback


def make_shortcut(lnk_path: str, exe: str) -> None:
    workdir = os.path.dirname(exe)
    ps = (
        "$W = New-Object -ComObject WScript.Shell;"
        f"$S = $W.CreateShortcut('{lnk_path}');"
        f"$S.TargetPath = '{exe}';"
        f"$S.WorkingDirectory = '{workdir}';"
        f"$S.IconLocation = '{exe},0';"
        f"$S.Description = '{APP_NAME} - 无损音乐播放器';"
        "$S.WindowStyle = 1;"
        "$S.Save()"
    )
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                   check=True, capture_output=True)


def main(argv: list[str]) -> int:
    target = argv[0] if argv else DEFAULT_TARGET
    src = build_dir()
    if not os.path.isdir(src):
        print("找不到打包产物:", src)
        print("请先运行 tools\\build_exe.bat")
        return 1

    print("源目录:", src)
    print("目标目录:", target)

    # 1) 复制程序
    if os.path.isdir(target):
        # 保留用户的 Default track：必须先挪到 target 外面，
        # 否则 rmtree(target) 会把备份一起删掉（曾造成音乐丢失）
        keep = os.path.join(target, "Default track")
        tmp_keep = os.path.join(os.path.dirname(os.path.abspath(target)),
                                ".flacplayer_keep_" + os.path.basename(target))
        if os.path.isdir(keep):
            if os.path.isdir(tmp_keep):
                shutil.rmtree(tmp_keep)
            os.rename(keep, tmp_keep)
            moved = True
        else:
            moved = False
        shutil.rmtree(target, ignore_errors=True)
        os.makedirs(target, exist_ok=True)
        if moved and os.path.isdir(tmp_keep):
            os.rename(tmp_keep, keep)
        elif moved:
            print("警告：Default track 备份未能还原，备份仍在:", tmp_keep)
    else:
        os.makedirs(target, exist_ok=True)

    for item in os.listdir(src):
        s = os.path.join(src, item)
        d = os.path.join(target, item)
        if item == "Default track":
            # 默认曲库目录单独处理：已存在就保留
            if not os.path.isdir(d):
                os.makedirs(d, exist_ok=True)
            continue
        if os.path.isdir(s):
            shutil.copytree(s, d, dirs_exist_ok=True)
        else:
            shutil.copy2(s, d)
    print("程序已复制")

    exe = os.path.join(target, EXE_NAME)
    if not os.path.exists(exe):
        print("错误：复制后找不到", exe)
        return 1
    print("可执行文件:", exe)

    # 2) 桌面快捷方式
    desktop = _shell_folder(0x0010, os.path.join(os.path.expanduser("~"), "Desktop"))
    lnk = os.path.join(desktop, f"{APP_NAME}.lnk")
    try:
        make_shortcut(lnk, exe)
        print("桌面快捷方式:", lnk)
    except Exception as e:
        print("创建快捷方式失败:", e)

    # 3) 文件关联（注册 + 尝试设默认）
    try:
        from flacplayer import fileassoc
        # 记录安装位置，供程序内部注册文件关联时使用
        fileassoc._INSTALLED_EXE = exe
        marker = os.path.join(target, "installed.txt")
        with open(marker, "w", encoding="utf-8") as f:
            f.write(exe)
        ok, msg = fileassoc.register()
        print(msg)
        ok, msg = fileassoc.set_default()
        print(msg)
        if fileassoc.user_choice_progid():
            print("提示：系统仍有「用户选择」记录，需在系统设置里手动确认默认程序。")
    except Exception as e:
        print("注册文件关联失败:", e)

    print("\n完成。双击桌面的「%s」即可使用。" % APP_NAME)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
