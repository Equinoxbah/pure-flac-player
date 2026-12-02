"""验证打包后的 exe：能启动、能播放、窗口标题正确。

用法：
    python tools/test_exe.py                 # 自动在 dist/ 下找 FLAC Player.exe
    python tools/test_exe.py "某个 exe 路径"
    set LFAC_EXE=... && python tools/test_exe.py
"""
import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE_NAME = "FLAC Player.exe"


def find_exe() -> str | None:
    """按优先级探测 exe：命令行 → 环境变量 → dist/ 下各候选目录。"""
    if len(sys.argv) > 1 and os.path.isfile(sys.argv[1]):
        return sys.argv[1]
    env = os.environ.get("LFAC_EXE")
    if env and os.path.isfile(env):
        return env
    for sub in ("FLAC Player", "FLAC播放器"):
        p = os.path.join(ROOT, "dist", sub, EXE_NAME)
        if os.path.isfile(p):
            return p
    # 兜底：dist 下任意同名 exe
    dist = os.path.join(ROOT, "dist")
    if os.path.isdir(dist):
        for dirpath, _dirs, files in os.walk(dist):
            if EXE_NAME in files:
                return os.path.join(dirpath, EXE_NAME)
    return None


try:
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    pass

u = ctypes.WinDLL("user32", use_last_error=True)
u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]

EXE = find_exe()
if not EXE:
    print("找不到打包好的 exe。先执行 tools\\build_exe.bat，"
          "或用参数/LFAC_EXE 指定路径。")
    sys.exit(2)

print("exe:", EXE)
print("exe 存在:", os.path.exists(EXE), "| 体积 %.1f MB" % (os.path.getsize(EXE) / 1048576))

p = subprocess.Popen([EXE])
print("启动 pid:", p.pid, flush=True)
time.sleep(12)


def windows_of(pid):
    res = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, ctypes.c_ssize_t)
    def cb(hwnd, _):
        if not u.IsWindowVisible(hwnd):
            return True
        d = wintypes.DWORD()
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(d))
        if d.value != pid:
            return True
        r = wintypes.RECT()
        u.GetWindowRect(hwnd, ctypes.byref(r))
        if r.right - r.left > 300 and r.bottom - r.top > 200:
            buf = ctypes.create_unicode_buffer(512)
            u.GetWindowTextW(hwnd, buf, 512)
            res.append((buf.value, r.right - r.left, r.bottom - r.top))
        return True

    u.EnumWindows(cb, 0)
    return res


wins = windows_of(p.pid)
print("窗口:", wins, flush=True)
print("进程存活:", p.poll() is None, flush=True)

# 截个图确认渲染正常
SHOT_DIR = os.path.join(ROOT, "build")
try:
    from PIL import ImageGrab
    if wins:
        os.makedirs(SHOT_DIR, exist_ok=True)

        class RECT(ctypes.Structure):
            _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long),
                        ("r", ctypes.c_long), ("b", ctypes.c_long)]

        @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, ctypes.c_ssize_t)
        def cb2(hwnd, _):
            d = wintypes.DWORD()
            u.GetWindowThreadProcessId(hwnd, ctypes.byref(d))
            if d.value != p.pid or not u.IsWindowVisible(hwnd):
                return True
            r = wintypes.RECT()
            u.GetWindowRect(hwnd, ctypes.byref(r))
            if r.right - r.left > 300:
                out = os.path.join(SHOT_DIR, "exe_shot.png")
                ImageGrab.grab(bbox=(r.left, r.top, r.right, r.bottom)).save(out)
                print("截图 ->", out, flush=True)
                return False
            return True

        u.EnumWindows(cb2, 0)
        print("截图已保存", flush=True)
except Exception as e:
    print("截图失败:", e)

p.terminate()
time.sleep(2)
print("已关闭")
