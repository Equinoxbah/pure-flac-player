"""Windows 集成：全局媒体键。"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Signal

WM_HOTKEY = 0x0312
MOD_NOREPEAT = 0x4000

VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_STOP = 0xB2
VK_MEDIA_PLAY_PAUSE = 0xB3

# 热键 id -> 动作
_HOTKEYS = [
    (1, VK_MEDIA_PLAY_PAUSE, "playpause"),
    (2, VK_MEDIA_NEXT_TRACK, "next"),
    (3, VK_MEDIA_PREV_TRACK, "prev"),
    (4, VK_MEDIA_STOP, "stop"),
]


class MediaKeyFilter(QAbstractNativeEventFilter, QObject):
    """注册全局媒体键（键盘上的 ⏯ ⏭ ⏮ ），无需额外依赖。"""

    triggered = Signal(str)

    def __init__(self, hwnd: int):
        QObject.__init__(self)
        QAbstractNativeEventFilter.__init__(self)
        self._hwnd = hwnd
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int,
                                                ctypes.c_uint, ctypes.c_uint]
        self._user32.RegisterHotKey.restype = ctypes.c_bool
        self._user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        self._user32.UnregisterHotKey.restype = ctypes.c_bool
        self._by_id: dict[int, str] = {}
        for hid, vk, action in _HOTKEYS:
            if self._user32.RegisterHotKey(wintypes.HWND(hwnd), hid, MOD_NOREPEAT, vk):
                self._by_id[hid] = action

    def unregister(self) -> None:
        for hid in list(self._by_id):
            try:
                self._user32.UnregisterHotKey(wintypes.HWND(self._hwnd), hid)
            except Exception:
                pass
        self._by_id.clear()

    def nativeEventFilter(self, eventType, message):
        if eventType in (b"windows_generic_MSG", b"windows_dispatcher_MSG") and self._by_id:
            try:
                msg = wintypes.MSG.from_address(int(message))
            except Exception:
                return False, 0
            if msg.message == WM_HOTKEY:
                action = self._by_id.get(int(msg.wParam))
                if action:
                    self.triggered.emit(action)
                    return True, 0
        return False, 0
