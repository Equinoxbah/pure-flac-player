"""音频引擎：FLAC 解码 + PortAudio 流式输出 + 无缝切轨 + 频谱数据。

设计要点
--------
* 解码在线程里跑，把音频块塞进有界队列；PortAudio 回调只从队列取数据，绝不阻塞。
* 输出采样率默认跟随源文件（96kHz 的 FLAC 就按 96kHz 输出），打不开才回退 48k + soxr 重采样。
* 同一采样率内曲目之间在队列里直接接续，实现无间隙播放（gapless）；
  采样率变化时由解码线程重开输出流，不会掉出“播放中”状态。
* 回调里算电平，解码线程算频谱，供 UI 画可视化。
"""
from __future__ import annotations

import queue
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np

try:
    import soundfile as sf
except Exception as exc:  # pragma: no cover
    sf = None
    _SF_ERR = exc

try:
    import sounddevice as sd
except Exception as exc:  # pragma: no cover
    sd = None
    _SD_ERR = exc

try:
    import soxr
except Exception:  # pragma: no cover
    soxr = None


BLOCK = 8192            # 每块帧数（44.1k 约 186ms）
QUEUE_BLOCKS = 6        # 缓冲约 1.1 秒
NBANDS = 56             # 可视化频段数
BITS = {"PCM_16": 16, "PCM_24": 24, "PCM_32": 32, "PCM_S8": 8,
        "PCM_U8": 8, "FLOAT": 32, "DOUBLE": 64}


@dataclass
class Track:
    path: str
    title: str = ""
    artist: str = ""
    album: str = ""
    duration: float = 0.0
    samplerate: int = 0
    channels: int = 0
    bits: int = 0
    bitrate: int = 0
    fmt: str = "FLAC"
    track_no: str = ""
    year: str = ""
    genre: str = ""
    size: int = 0
    cover: Optional[str] = None
    folder: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def display_title(self) -> str:
        return self.title or Path(self.path).stem

    @property
    def display_artist(self) -> str:
        return self.artist or "未知艺术家"

    @property
    def quality_text(self) -> str:
        parts = [self.fmt or "FLAC"]
        if self.bits:
            parts.append(f"{self.bits}bit")
        if self.samplerate:
            parts.append(f"{self.samplerate / 1000:g}kHz")
        return " · ".join(parts)


class AudioEngine:
    """极简但可靠的播放引擎。"""

    def __init__(self) -> None:
        if sf is None:
            raise RuntimeError(f"缺少 soundfile：{_SF_ERR}")
        if sd is None:
            raise RuntimeError(f"缺少 sounddevice：{_SD_ERR}")

        self._lock = threading.RLock()
        self._stream_lock = threading.Lock()
        self._queue: queue.Queue = queue.Queue(maxsize=QUEUE_BLOCKS)
        self._events: queue.Queue = queue.Queue()

        self._stream = None
        self._out_rate = 0
        self._resample = False

        self._volume = 0.8
        self._gain = 0.8
        self._muted = False
        self._state = "stopped"          # stopped | playing | paused

        self._playlist: list[Track] = []
        self._index = -1
        self._gen = 0
        self._seek_frame = 0
        self._start_sec = 0.0

        self._played = 0
        self._partial: Optional[np.ndarray] = None

        self._spectrum = np.zeros(NBANDS, dtype=np.float32)
        self._level = 0.0

        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._loop = "off"               # off | one | all

        self._cur_file = None
        self._cur_rate = 0

    # ------------------------------------------------------------------ 设备
    @staticmethod
    def output_devices() -> list[dict]:
        out = []
        try:
            for i, d in enumerate(sd.query_devices()):
                if d["max_output_channels"] > 0:
                    out.append({"index": i, "name": d["name"],
                                "channels": d["max_output_channels"],
                                "rate": int(d["default_samplerate"]),
                                "hostapi": sd.query_hostapis(d["hostapi"])["name"]})
        except Exception:
            pass
        return out

    @staticmethod
    def default_device() -> Optional[int]:
        try:
            return sd.default.device[1]
        except Exception:
            return None

    @staticmethod
    def set_device(index: Optional[int]) -> None:
        try:
            sd.default.device = (sd.default.device[0], index)
        except Exception:
            pass

    # ------------------------------------------------------------------ 状态
    @property
    def state(self) -> str:
        return self._state

    @property
    def volume(self) -> float:
        return self._volume

    @property
    def muted(self) -> bool:
        return self._muted

    @property
    def loop(self) -> str:
        return self._loop

    @property
    def out_rate(self) -> int:
        return self._out_rate

    @property
    def resampled(self) -> bool:
        return self._resample

    def set_volume(self, v: float) -> None:
        self._volume = max(0.0, min(1.0, float(v)))

    def toggle_mute(self) -> bool:
        self._muted = not self._muted
        return self._muted

    def set_loop(self, mode: str) -> None:
        self._loop = mode

    # ------------------------------------------------------------------ 控制
    def load(self, tracks: list[Track], index: int = 0, autoplay: bool = True) -> None:
        with self._lock:
            self._playlist = list(tracks)
            self._index = max(0, min(index, len(tracks) - 1)) if tracks else -1
            self._restart_locked()
            self._state = "playing" if (tracks and autoplay) else ("paused" if tracks else "stopped")
        self._flush()
        if tracks:
            self._ensure_stream(self._playlist[self._index].samplerate or 44100)
        self._ensure_thread()

    def play_index(self, index: int, autoplay: bool = True) -> None:
        with self._lock:
            if not self._playlist:
                return
            self._index = max(0, min(index, len(self._playlist) - 1))
            self._restart_locked()
            self._state = "playing" if autoplay else "paused"
            track = self._playlist[self._index]
        self._flush()
        self._ensure_stream(track.samplerate or 44100)
        self._ensure_thread()

    def _restart_locked(self) -> None:
        self._seek_frame = 0
        self._start_sec = 0.0
        self._played = 0
        self._partial = None
        self._gen += 1

    def play(self) -> None:
        if not self._playlist:
            return
        if self._state == "stopped":
            self.play_index(max(self._index, 0))
            return
        self._state = "playing"

    def pause(self) -> None:
        if self._state == "playing":
            self._state = "paused"

    def toggle(self) -> None:
        if self._state == "playing":
            self.pause()
        else:
            self.play()

    def stop(self) -> None:
        with self._lock:
            self._state = "stopped"
            self._gen += 1
            self._played = 0
            self._start_sec = 0.0
        self._flush()
        self._close_stream()

    def seek(self, seconds: float) -> None:
        with self._lock:
            if not self._playlist or self._index < 0:
                return
            track = self._playlist[self._index]
            seconds = max(0.0, min(seconds, max(track.duration - 0.05, 0.0)))
            self._seek_frame = int(seconds * (track.samplerate or 44100))
            self._start_sec = seconds
            self._played = 0
            self._gen += 1
        self._flush()
        self._ensure_thread()

    def next(self, auto: bool = False) -> None:
        with self._lock:
            if not self._playlist:
                return
            if self._loop == "one" and auto:
                self.play_index(self._index)
                return
            nxt = self._index + 1
            if nxt >= len(self._playlist):
                if self._loop == "all" and auto:
                    nxt = 0
                else:
                    if auto:
                        self._state = "stopped"
                        self._post("ended", self._index)
                    return
        self.play_index(nxt)

    def prev(self) -> None:
        with self._lock:
            if not self._playlist:
                return
            idx = self._index
        if self.position() > 3.0:
            self.seek(0)
            return
        self.play_index(max(0, idx - 1))

    def position(self) -> float:
        return self._start_sec + self._played / max(self._out_rate, 1)

    def duration(self) -> float:
        with self._lock:
            if 0 <= self._index < len(self._playlist):
                return self._playlist[self._index].duration
        return 0.0

    def current_index(self) -> int:
        return self._index

    def playlist(self) -> list[Track]:
        with self._lock:
            return list(self._playlist)

    def current_track(self) -> Optional[Track]:
        with self._lock:
            if 0 <= self._index < len(self._playlist):
                return self._playlist[self._index]
        return None

    def insert_next(self, track: Track) -> int:
        """把曲目插到当前曲目之后，返回插入位置。"""
        with self._lock:
            if not self._playlist:
                self._playlist = [track]
                self._index = 0
                return 0
            pos = min(self._index + 1, len(self._playlist))
            self._playlist.insert(pos, track)
            return pos

    # ------------------------------------------------------------------ 回调
    def _callback(self, outdata, frames, time_info, status):  # PortAudio 线程
        outdata.fill(0)
        if self._state != "playing":
            return
        target = 0.0 if self._muted else self._volume ** 1.7
        gain = self._gain
        filled = 0
        level = 0.0
        while filled < frames:
            if self._partial is None or len(self._partial) == 0:
                try:
                    self._partial = self._queue.get_nowait()
                except queue.Empty:
                    break
            take = min(frames - filled, len(self._partial))
            chunk = self._partial[:take]
            self._partial = self._partial[take:]
            ramp = np.linspace(gain, target, take, dtype=np.float32)
            gain = target
            outdata[filled:filled + take] = chunk * ramp[:, None]
            if take:
                level = max(level, float(np.max(np.abs(chunk))))
            filled += take
            self._played += take
        self._gain = target
        self._level = level

    # ------------------------------------------------------------------ 解码线程
    def _ensure_thread(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._stop.clear()
            self._thread = threading.Thread(target=self._producer, name="flac-decoder", daemon=True)
            self._thread.start()

    def _flush(self) -> None:
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        self._partial = None

    def _producer(self) -> None:
        gen = -1
        f = None
        resampler = None
        while not self._stop.is_set():
            with self._lock:
                need_open = gen != self._gen
                if need_open:
                    gen = self._gen
                    idx = self._index
                    seek_frame = self._seek_frame
                    self._seek_frame = 0
                    self._played = 0
                    self._partial = None
                else:
                    idx = self._index
                    seek_frame = 0

            if need_open:
                if f is not None:
                    self._close_file(f)
                    f = None
                if idx < 0 or idx >= len(self._playlist):
                    return
                track = self._playlist[idx]
                if track.samplerate and track.samplerate != self._out_rate:
                    self._open_stream(track.samplerate)
                try:
                    f = sf.SoundFile(track.path)
                    if seek_frame:
                        f.seek(min(seek_frame, f.frames))
                except Exception as exc:
                    self._post("error", f"无法打开文件：{exc}")
                    self._state = "stopped"
                    return
                self._cur_file = f
                self._cur_rate = f.samplerate
                resampler = self._make_resampler(f.samplerate)
                self._post("track", idx)

            try:
                data = f.read(BLOCK, dtype="float32", always_2d=True)
            except Exception as exc:
                self._post("error", f"解码失败：{exc}")
                self._state = "stopped"
                return

            if len(data) == 0:
                with self._lock:
                    same_gen = gen == self._gen
                if not same_gen:
                    continue
                nxt = self._next_index()
                if nxt is None:
                    self._state = "stopped"
                    self._post("ended", self._index)
                    return
                nf, ok = self._open_track(nxt)
                if not ok:
                    self._state = "stopped"
                    self._post("ended", self._index)
                    return
                self._close_file(f)
                f = nf
                with self._lock:
                    self._index = nxt
                    self._start_sec = 0.0
                    self._played = 0
                    self._gen += 1
                    gen = self._gen
                resampler = self._make_resampler(f.samplerate)
                self._post("track", nxt)
                continue

            self._push_spectrum(data)
            block = self._to_stereo(data)
            if resampler is not None:
                try:
                    block = resampler.resample_chunk(block, last=False)
                except Exception:
                    resampler = None
            if len(block):
                self._put(block)

        if f is not None:
            self._close_file(f)

    def _next_index(self) -> Optional[int]:
        with self._lock:
            if not self._playlist:
                return None
            if self._loop == "one":
                return self._index
            nxt = self._index + 1
            if nxt >= len(self._playlist):
                if self._loop == "all" and len(self._playlist) > 1:
                    return 0
                return None
            return nxt

    def _open_track(self, idx: int):
        track = self._playlist[idx]
        if track.samplerate and track.samplerate != self._out_rate:
            self._flush()
            self._open_stream(track.samplerate)
        try:
            return sf.SoundFile(track.path), True
        except Exception as exc:
            self._post("error", f"无法打开文件：{exc}")
            return None, False

    @staticmethod
    def _close_file(f) -> None:
        try:
            f.close()
        except Exception:
            pass

    def _make_resampler(self, in_rate: int):
        if soxr is None or in_rate == self._out_rate:
            return None
        try:
            return soxr.ResampleStream(in_rate, self._out_rate, 2, dtype="float32", quality="HQ")
        except Exception:
            return None

    @staticmethod
    def _to_stereo(data: np.ndarray) -> np.ndarray:
        if data.shape[1] == 2:
            return np.ascontiguousarray(data, dtype=np.float32)
        if data.shape[1] == 1:
            return np.repeat(data, 2, axis=1).astype(np.float32)
        return np.ascontiguousarray(data[:, :2], dtype=np.float32)

    def _put(self, block: np.ndarray) -> None:
        while not self._stop.is_set():
            try:
                self._queue.put(block, timeout=0.1)
                return
            except queue.Full:
                if self._state == "stopped":
                    return

    def _push_spectrum(self, data: np.ndarray) -> None:
        try:
            mono = data.mean(axis=1)[-4096:]
            if len(mono) < 1024:
                return
            win = np.hanning(len(mono)).astype(np.float32)
            spec = np.abs(np.fft.rfft(mono * win))
            rate = self._cur_rate or 44100
            freqs = np.fft.rfftfreq(len(mono), 1.0 / rate)
            hi = min(16000, rate / 2 - 100)
            edges = np.logspace(np.log10(40), np.log10(hi), NBANDS + 1)
            idx = np.searchsorted(freqs, edges)
            bands = np.zeros(NBANDS, dtype=np.float32)
            for i in range(NBANDS):
                a, b = int(idx[i]), max(int(idx[i + 1]), int(idx[i]) + 1)
                if a < len(spec):
                    bands[i] = float(spec[a:b].mean())
            peak = float(bands.max())
            if peak <= 1e-9:
                self._spectrum = np.zeros(NBANDS, dtype=np.float32)
                return
            # 转成相对 dB 刻度，高频细节也能看见
            db = 20.0 * np.log10(np.maximum(bands / peak, 1e-6))
            self._spectrum = np.clip((db + 62.0) / 62.0, 0.0, 1.0).astype(np.float32)
        except Exception:
            pass

    def _post(self, kind: str, payload) -> None:
        self._events.put((kind, payload))

    # ------------------------------------------------------------------ 流
    def _ensure_stream(self, rate: int) -> None:
        rate = int(rate or 44100)
        if self._stream is not None and self._out_rate == rate:
            return
        self._open_stream(rate)

    def _open_stream(self, rate: int) -> None:
        with self._stream_lock:
            if self._stream is not None and self._out_rate == rate:
                return
            self._close_stream_locked()
            for attempt_rate, resample in ((int(rate), False), (48000, True), (44100, True)):
                try:
                    stream = sd.OutputStream(samplerate=attempt_rate, channels=2,
                                             dtype="float32", callback=self._callback,
                                             latency="low")
                    stream.start()
                    self._stream = stream
                    self._out_rate = attempt_rate
                    self._resample = resample
                    return
                except Exception:
                    continue
            self._post("error", "无法打开音频输出设备")
            self._stream = None
            self._out_rate = int(rate)

    def _close_stream(self) -> None:
        with self._stream_lock:
            self._close_stream_locked()

    def _close_stream_locked(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None

    # ------------------------------------------------------------------ UI 接口
    def events(self) -> queue.Queue:
        return self._events

    def snapshot(self) -> dict:
        return {
            "state": self._state,
            "position": self.position(),
            "duration": self.duration(),
            "spectrum": self._spectrum,
            "level": self._level,
            "out_rate": self._out_rate,
            "resampled": self._resample,
        }

    def shutdown(self) -> None:
        self._stop.set()
        self._state = "stopped"
        self._close_stream()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
