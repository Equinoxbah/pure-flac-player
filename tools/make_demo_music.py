"""生成用于测试播放器的演示 FLAC 文件（含标签与封面）。

用法： python tools/make_demo_music.py [输出目录]
"""
from __future__ import annotations

import math
import os
import struct
import sys
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
import soundfile as sf
from mutagen.flac import FLAC, Picture

SR = 48000


def adsr(n: int, a=0.02, d=0.1, s=0.7, r=0.2) -> np.ndarray:
    env = np.ones(n, dtype=np.float32)
    na, nd, nr = int(n * a), int(n * d), int(n * r)
    na = max(na, 1)
    nd = max(nd, 1)
    nr = max(nr, 1)
    env[:na] = np.linspace(0, 1, na) ** 1.5
    env[na:na + nd] = np.linspace(1, s, nd)
    env[na + nd:n - nr] = s
    env[n - nr:] = np.linspace(s, 0, nr) ** 1.2
    return env


def tone(freq, dur, amp=0.2, kind="sine", detune=0.0):
    n = int(SR * dur)
    t = np.arange(n) / SR
    if kind == "sine":
        w = np.sin(2 * np.pi * freq * t)
    elif kind == "saw":
        w = 2 * ((t * freq) % 1.0) - 1
    elif kind == "square":
        w = np.sign(np.sin(2 * np.pi * freq * t))
    elif kind == "tri":
        w = 2 * np.abs(2 * ((t * freq) % 1.0) - 1) - 1
    else:
        w = np.sin(2 * np.pi * freq * t)
    if detune:
        w = 0.5 * w + 0.5 * np.sin(2 * np.pi * (freq * (1 + detune)) * t)
    return (amp * w).astype(np.float32)


def note(freq, dur, amp=0.2, kind="tri", detune=0.004):
    n = int(SR * dur)
    w = tone(freq, dur, amp, kind, detune)[:n]
    return w * adsr(len(w))


def reverb(x, delay=0.11, decay=0.42, taps=5):
    out = x.copy()
    for i in range(1, taps + 1):
        d = int(SR * delay * i)
        if d >= len(x):
            break
        out[d:] += x[:-d] * (decay ** i)
    return out


def chord_arp(root, intervals, dur=0.35, amp=0.18, kind="tri"):
    parts = []
    for iv in intervals:
        f = root * (2 ** (iv / 12))
        parts.append(note(f, dur, amp, kind))
    n = max(len(p) for p in parts)
    mix = np.zeros(n, dtype=np.float32)
    for i, p in enumerate(parts):
        off = int(SR * 0.03 * i)
        mix[off:off + len(p)] += p
    return mix


def make_piece(name: str, root: float, intervals: list[int], pattern: list[int],
               bars: int, beat: float, amp: float, kind: str, arp=True):
    total = int(SR * bars * 4 * beat) + SR
    buf = np.zeros(total, dtype=np.float32)
    pos = 0
    for b in range(bars * 4):
        if arp:
            iv = intervals[pattern[b % len(pattern)]]
            f = root * (2 ** (iv / 12))
            seg = note(f, beat * 1.8, amp, kind)
        else:
            seg = chord_arp(root, intervals, beat * 1.6, amp * 0.5, kind)
        end = min(pos + len(seg), total)
        buf[pos:end] += seg[:end - pos]
        pos += int(SR * beat)
    buf = reverb(buf, 0.13, 0.38, 4)
    # 简易低通
    k = np.array([0.25, 0.5, 0.25], dtype=np.float32)
    buf = np.convolve(buf, k, mode="same").astype(np.float32)
    peak = float(np.max(np.abs(buf))) or 1.0
    buf = buf / peak * 0.72
    # 立体声：轻微哈斯加宽
    d = int(SR * 0.006)
    left = buf
    right = np.concatenate([np.zeros(d, dtype=np.float32), buf[:-d]]) * 0.95
    st = np.stack([left, right], axis=1)
    fade = int(SR * 1.2)
    st[:fade] *= np.linspace(0, 1, fade)[:, None]
    st[-fade:] *= np.linspace(1, 0, fade)[:, None]
    return st


def make_cover(title: str, subtitle: str, c1, c2, seed: int) -> Image.Image:
    rng = np.random.default_rng(seed)
    size = 700
    img = Image.new("RGB", (size, size), c1)
    d = ImageDraw.Draw(img)
    for y in range(size):
        t = y / size
        col = tuple(int(c1[i] * (1 - t) + c2[i] * t) for i in range(3))
        d.line([(0, y), (size, y)], fill=col)
    for _ in range(26):
        x = int(rng.integers(0, size))
        y = int(rng.integers(0, size))
        r = int(rng.integers(20, 180))
        a = float(rng.uniform(0.03, 0.13))
        overlay = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)
        od.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255, int(a * 255)))
        img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    return img


def save_flac(path: Path, audio: np.ndarray, meta: dict, cover: Image.Image | None):
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), audio, SR, subtype="PCM_24", format="FLAC")
    f = FLAC(str(path))
    for k, v in meta.items():
        f[k] = v
    if cover is not None:
        pic = Picture()
        import io
        buf = io.BytesIO()
        cover.save(buf, format="PNG")
        pic.data = buf.getvalue()
        pic.type = 3
        pic.mime = "image/png"
        pic.width, pic.height = cover.size
        pic.depth = 24
        f.add_picture(pic)
    f.save()
    return path


def main():
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "示例专辑")
    out.mkdir(parents=True, exist_ok=True)

    album = "Aurora Sessions"
    artist = "DeepSeek Ensemble"
    tracks = [
        ("01 晨光序曲 Morning Overture", 220.0, [0, 4, 7, 11, 7, 4], [0, 1, 2, 3, 2, 1], 10, 0.34, 0.30, "tri", (34, 62, 120), (128, 196, 236)),
        ("02 深海回声 Echoes Below", 146.83, [0, 3, 7, 10, 7, 3], [0, 2, 1, 3, 2, 1], 10, 0.38, 0.28, "sine", (10, 30, 58), (26, 108, 128)),
        ("03 城市霓虹 Neon Streets", 261.63, [0, 5, 7, 12, 7, 5], [0, 1, 3, 2, 1, 0], 10, 0.30, 0.26, "square", (58, 12, 66), (222, 76, 132)),
        ("04 星尘絮语 Stardust Whispers", 174.61, [0, 4, 7, 12, 16, 12], [0, 1, 2, 3, 4, 3], 10, 0.36, 0.24, "tri", (18, 20, 42), (96, 84, 180)),
        ("05 归途 Homeward", 196.0, [0, 5, 9, 12, 9, 5], [0, 2, 3, 1, 2, 0], 10, 0.40, 0.30, "sine", (66, 44, 18), (214, 158, 84)),
    ]

    # 额外生成一个 96kHz / 24bit 的样本，测试高采样率路径
    for i, (title, root, ivs, pat, bars, beat, amp, kind, c1, c2) in enumerate(tracks, start=1):
        audio = make_piece(title, root, ivs, pat, bars, beat, amp, kind)
        cover = make_cover(title.split(" ", 1)[1], artist, c1, c2, seed=i * 17)
        meta = {
            "title": title,
            "artist": artist,
            "album": album,
            "tracknumber": str(i),
            "date": "2026",
            "genre": "Ambient",
        }
        p = save_flac(out / f"{title}.flac", audio, meta, cover)
        print("wrote", p, f"{len(audio)/SR:.1f}s")

    # 高解析样本
    hi_root = 246.94
    audio = make_piece("Hi-Res", hi_root, [0, 7, 12, 16, 19, 16], [0, 1, 2, 3, 2, 1], 8, 0.32, 0.26, "tri")
    # 重采样到 96k
    from scipy.signal import resample_poly
    audio96 = resample_poly(audio, 2, 1, axis=0).astype(np.float32)
    cover = make_cover("Hi-Res Test", "96 kHz / 24 bit", (20, 40, 30), (110, 200, 150), seed=99)
    p = out / "06 高解析测试 Hi-Res Test 96kHz.flac"
    sf.write(str(p), audio96, 96000, subtype="PCM_24", format="FLAC")
    f = FLAC(str(p))
    f["title"] = "06 高解析测试 Hi-Res Test 96kHz"
    f["artist"] = artist
    f["album"] = album
    f["tracknumber"] = "6"
    import io
    pic = Picture()
    buf = io.BytesIO()
    cover.save(buf, format="PNG")
    pic.data = buf.getvalue()
    pic.type = 3
    pic.mime = "image/png"
    pic.width, pic.height = cover.size
    pic.depth = 24
    f.add_picture(pic)
    f.save()
    print("wrote", p, f"{len(audio96)/96000:.1f}s")

    # 一个无封面的样本，测试回退封面
    audio = make_piece("No Cover", 130.81, [0, 3, 7, 12], [0, 1, 2, 1], 6, 0.34, 0.24, "sine")
    p = out / "07 无封面 No Cover.flac"
    sf.write(str(p), audio, SR, subtype="PCM_16", format="FLAC")
    f = FLAC(str(p))
    f["title"] = "07 无封面 No Cover"
    f["artist"] = artist
    f["album"] = album
    f["tracknumber"] = "7"
    f.save()
    print("wrote", p, f"{len(audio)/SR:.1f}s")


if __name__ == "__main__":
    main()
