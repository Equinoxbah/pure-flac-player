"""Windows 文件关联：让「打开方式」里出现本播放器，并可选设为 .flac 默认程序。

只写当前用户（HKCU\\Software\\Classes），不需要管理员权限。
"""
from __future__ import annotations

import os
import subprocess
import sys
import winreg
from pathlib import Path

PROG_ID = "FLACPlayer.Audio"
APP_NAME = "FLAC播放器"
ASSOC_EXTS = (".flac", ".wav", ".aiff", ".aif", ".ape", ".wv")
TARGET_EXTS = (".flac",)


# 安装目录（由 tools/deploy.py 设置；也可手动写入 .installed_exe）
_INSTALLED_EXE: str | None = None


def _installed_marker() -> Path | None:
    try:
        from .library import app_root
        m = app_root() / "installed.txt"
        if m.exists():
            p = m.read_text("utf-8").strip()
            return Path(p) if p and Path(p).exists() else None
    except Exception:
        pass
    return None


def _exe() -> tuple[str, str]:
    """返回 (可执行文件, 参数)。

    优先级：安装路径 → 打包运行时自身 → dist 目录 → pythonw + run.pyw
    """
    if _INSTALLED_EXE and Path(_INSTALLED_EXE).exists():
        return _INSTALLED_EXE, '"%1"'
    marker = _installed_marker()
    if marker is not None:
        return str(marker), '"%1"'
    if getattr(sys, "frozen", False):
        return sys.executable, '"%1"'
    root = Path(__file__).resolve().parent.parent
    packaged = root / "dist" / "FLAC播放器" / "FLAC Player.exe"
    if packaged.exists():
        return str(packaged), '"%1"'
    pyw = root / "run.pyw"
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    launcher = str(pythonw if pythonw.exists() else sys.executable)
    return launcher, f'"{pyw}" "%1"'


def _set(key, name: str, value: str) -> None:
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
        winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)


def register() -> tuple[bool, str]:
    """注册 ProgID 与「打开方式」条目（不抢占默认程序）。"""
    try:
        exe, args = _exe()
        base = rf"Software\Classes\{PROG_ID}"
        _set(base, "", f"{APP_NAME} 无损音频")
        _set(rf"{base}\DefaultIcon", "", f"{exe},0")
        _set(rf"{base}\shell\open", "", f"用 {APP_NAME} 播放")
        _set(rf"{base}\shell\open\command", "", f"{exe} {args}")

        for ext in ASSOC_EXTS:
            # 出现在「打开方式 → 选择其他应用」列表里
            _set(rf"Software\Classes\{ext}\OpenWithProgids", PROG_ID, "")
        # 加入系统的应用列表
        _set(rf"Software\Classes\Applications\run.pyw",
             "FriendlyAppName", APP_NAME)
        _set(rf"Software\Classes\Applications\run.pyw\shell\open\command", "", f"{exe} {args}")
        for ext in ASSOC_EXTS:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                                  rf"Software\Classes\Applications\run.pyw\SupportedTypes") as k:
                winreg.SetValueEx(k, ext, 0, winreg.REG_SZ, "")
        _notify_shell()
        return True, f"已注册「打开方式」，可右键 FLAC 文件选择「用 {APP_NAME} 播放」。"
    except Exception as e:
        return False, f"注册失败：{e}"


def set_default() -> tuple[bool, str]:
    """把本播放器设为 .flac 的默认打开方式（HKCU，无需管理员）。"""
    ok, msg = register()
    if not ok:
        return ok, msg
    try:
        for ext in TARGET_EXTS:
            _set(rf"Software\Classes\{ext}", "", PROG_ID)
            # 尽力清掉「用户选择」覆盖项（Win10/11 有哈希保护，通常删不掉）
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER,
                                 r"Software\Microsoft\Windows\CurrentVersion\Explorer"
                                 r"\FileExts\.flac\UserChoice")
            except OSError:
                pass
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                    r"Software\Microsoft\Windows\CurrentVersion\Explorer"
                                    r"\FileExts\.flac\OpenWithProgids", 0, winreg.KEY_ALL_ACCESS) as k:
                    winreg.SetValueEx(k, PROG_ID, 0, winreg.REG_NONE, b"")
            except OSError:
                _set(r"Software\Microsoft\Windows\CurrentVersion\Explorer"
                     r"\FileExts\.flac\OpenWithProgids", PROG_ID, "")
        _notify_shell()
        if user_choice_progid():
            return True, ("注册完成。但 Windows 记录了「用户选择」，需要到系统设置里手动把 .flac "
                          "的默认应用改成 FLAC播放器（已为你打开设置页）。")
        return True, "已设为 .flac 的默认播放器。"
    except Exception as e:
        return False, f"设置默认程序失败：{e}"


def user_choice_progid() -> str:
    """读取 Windows 记录的「用户选择」，有值时它会盖过我们的注册。"""
    try:
        with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.flac\UserChoice") as k:
            return str(winreg.QueryValueEx(k, "ProgId")[0])
    except OSError:
        return ""


def open_default_apps_settings() -> bool:
    """打开系统「默认应用」设置页（让用户手动确认 .flac 的打开方式）。"""
    try:
        os.startfile("ms-settings:defaultapps")
        return True
    except OSError:
        return False


def is_registered() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\{PROG_ID}\shell\open\command"):
            return True
    except OSError:
        return False


def is_default() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\.flac") as k:
            return winreg.QueryValueEx(k, "")[0] == PROG_ID
    except OSError:
        return False


def unregister() -> tuple[bool, str]:
    def rm(path: str) -> None:
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
        except OSError:
            pass

    try:
        base = rf"Software\Classes\{PROG_ID}"
        rm(rf"{base}\shell\open\command")
        rm(rf"{base}\shell\open")
        rm(rf"{base}\DefaultIcon")
        rm(base)
        for ext in ASSOC_EXTS:
            rm(rf"Software\Classes\{ext}\OpenWithProgids")
        _notify_shell()
        return True, "已取消文件关联。"
    except Exception as e:
        return False, f"取消失败：{e}"


def _notify_shell() -> None:
    try:
        import ctypes
        SHCNE_ASSOCCHANGED = 0x08000000
        SHCNF_IDLIST = 0x0
        ctypes.windll.shell32.SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, None, None)
    except Exception:
        pass


def open_default_folder() -> None:
    try:
        from .library import DEFAULT_LIBRARY
        os.startfile(str(DEFAULT_LIBRARY))
    except OSError:
        pass
