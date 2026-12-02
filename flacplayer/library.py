"""曲库：目录扫描（后台线程）、持久化、波形峰值缓存。"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Optional

import numpy as np
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from .audio import Track
from .metadata import AUDIO_EXTS, cover_for, read_track


def data_dir() -> Path:
    base = Path(os.environ.get("APPDATA", tempfile.gettempdir())) / "FlacPlayer"
    base.mkdir(parents=True, exist_ok=True)
    return base


def app_root() -> Path:
    """程序根目录：源码运行时是项目根，打包成 exe 后是 exe 所在目录。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


# 默认曲库目录（与程序同级），用户把音乐丢进去就能被自动收录
DEFAULT_LIBRARY = app_root() / "Default track"


def ensure_default_library() -> Path:
    try:
        DEFAULT_LIBRARY.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return DEFAULT_LIBRARY


def cache_dir() -> Path:
    d = data_dir() / "cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ------------------------------------------------------------------ 扫描
class ScanSignals(QObject):
    progress = Signal(int, int, str)
    finished = Signal(list)
    failed = Signal(str)


class ScanJob(QRunnable):
    def __init__(self, paths: list[str]):
        super().__init__()
        self.paths = paths
        self.signals = ScanSignals()
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        try:
            files: list[Path] = []
            seen: set[str] = set()
            for raw in self.paths:
                p = Path(raw)
                if p.is_file():
                    if p.suffix.lower() in AUDIO_EXTS:
                        key = str(p.resolve()).lower()
                        if key not in seen:
                            seen.add(key)
                            files.append(p)
                    continue
                if not p.exists():
                    continue
                for f in p.rglob("*"):
                    if self._cancelled:
                        return
                    if f.is_file() and f.suffix.lower() in AUDIO_EXTS:
                        key = str(f.resolve()).lower()
                        if key not in seen:
                            seen.add(key)
                            files.append(f)
            files.sort(key=lambda f: (str(f.parent).lower(), _natural(f.name)))
            tracks: list[Track] = []
            total = len(files)
            for i, f in enumerate(files):
                if self._cancelled:
                    return
                try:
                    t = read_track(str(f))
                    t.cover = cover_for(str(f), str(f.parent))
                    tracks.append(t)
                except Exception:
                    continue
                if i % 5 == 0 or i == total - 1:
                    self.signals.progress.emit(i + 1, total, f.name)
            self.signals.finished.emit(tracks)
        except Exception as exc:  # pragma: no cover
            self.signals.failed.emit(str(exc))


def _natural(name: str):
    head = name.split(" ")[0].split("-")[0].split(".")[0]
    return (0, int(head), name.lower()) if head.isdigit() else (1, 0, name.lower())


# ------------------------------------------------------------------ 波形
class WaveformSignals(QObject):
    ready = Signal(str, object)


class WaveformJob(QRunnable):
    """解码整曲，算每段的峰值，用于进度条背景波形。"""

    BINS = 480

    def __init__(self, path: str):
        super().__init__()
        self.path = path
        self.signals = WaveformSignals()

    @staticmethod
    def cache_path(path: str) -> Path:
        try:
            st = os.stat(path)
            key = f"{abs(hash((path, st.st_size, int(st.st_mtime)))):x}"
        except OSError:
            key = f"{abs(hash(path)):x}"
        return cache_dir() / f"wave_{key}.npy"

    def run(self):
        try:
            cp = self.cache_path(self.path)
            if cp.exists():
                peaks = np.load(cp)
                self.signals.ready.emit(self.path, peaks)
                return
            import soundfile as sf
            with sf.SoundFile(self.path) as f:
                frames = f.frames
                if frames <= 0:
                    return
                step = max(1, frames // self.BINS)
                peaks = np.zeros(self.BINS, dtype=np.float32)
                i = 0
                while i < self.BINS:
                    data = f.read(step, dtype="float32", always_2d=True)
                    if len(data) == 0:
                        break
                    peaks[i] = float(np.max(np.abs(data))) if len(data) else 0.0
                    i += 1
                peaks = peaks[:i]
                if len(peaks):
                    # 轻微平滑，视觉更顺
                    k = np.array([0.2, 0.6, 0.2], dtype=np.float32)
                    peaks = np.convolve(peaks, k, mode="same").astype(np.float32)
                    np.save(cp, peaks)
            self.signals.ready.emit(self.path, peaks)
        except Exception:
            return


# ------------------------------------------------------------------ 曲库
class Library:
    """曲目集合 + 配置持久化。"""

    def __init__(self):
        self.tracks: list[Track] = []
        self.folders: list[str] = []
        self.settings: dict = {
            "volume": 0.8,
            "last_path": "",
            "last_pos": 0.0,
            "loop": "off",
            "device": None,
        }
        self._lock = threading.Lock()
        self._load()

    # -- 持久化
    @property
    def _file(self) -> Path:
        return data_dir() / "library.json"

    def _load(self) -> None:
        try:
            raw = json.loads(self._file.read_text("utf-8"))
        except Exception:
            return
        self.folders = [f for f in raw.get("folders", []) if isinstance(f, str)]
        self.settings.update(raw.get("settings", {}) or {})
        paths = raw.get("tracks", []) or []
        loaded: list[Track] = []
        for p in paths:
            if not isinstance(p, str) or not os.path.exists(p):
                continue
            try:
                t = read_track(p)
                t.cover = cover_for(p, str(Path(p).parent))
                loaded.append(t)
            except Exception:
                continue
        self.tracks = loaded

    def save(self) -> None:
        try:
            payload = {
                "version": 1,
                "folders": self.folders,
                "tracks": [t.path for t in self.tracks],
                "settings": self.settings,
            }
            tmp = self._file.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), "utf-8")
            tmp.replace(self._file)
        except Exception:
            pass

    # -- 变更
    def add(self, tracks: list[Track]) -> int:
        with self._lock:
            existing = {t.path.lower() for t in self.tracks}
            added = [t for t in tracks if t.path.lower() not in existing]
            self.tracks.extend(added)
        return len(added)

    def remove(self, indices: list[int]) -> None:
        with self._lock:
            for i in sorted(set(indices), reverse=True):
                if 0 <= i < len(self.tracks):
                    self.tracks.pop(i)

    def clear(self) -> None:
        with self._lock:
            self.tracks.clear()

    def find(self, path: str) -> int:
        low = path.lower()
        for i, t in enumerate(self.tracks):
            if t.path.lower() == low:
                return i
        return -1

    def total_duration(self) -> float:
        return sum(t.duration for t in self.tracks)
