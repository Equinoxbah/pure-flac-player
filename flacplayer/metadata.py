"""曲目信息读取：FLAC/Vorbis 标签、内嵌封面（带磁盘缓存）、目录扫描。"""
from __future__ import annotations

import hashlib
import io
import os
import tempfile
from pathlib import Path
from typing import Iterable, Optional

from .audio import Track

AUDIO_EXTS = {".flac", ".mp3", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".wav", ".aiff", ".aif", ".wv", ".ape"}
FOLDER_COVERS = ("cover.jpg", "cover.png", "folder.jpg", "folder.png", "front.jpg", "album.jpg", "albumart.jpg")

try:
    from mutagen import File as MutagenFile
    from mutagen.flac import FLAC
except Exception:  # pragma: no cover
    MutagenFile = None
    FLAC = None


def _cache_dir() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())) / "FlacPlayer" / "covers"
    base.mkdir(parents=True, exist_ok=True)
    return base


def _first(tags: dict, *keys: str) -> str:
    for k in keys:
        if k in tags:
            v = tags[k]
            if isinstance(v, (list, tuple)) and v:
                return str(v[0]).strip()
            if isinstance(v, str):
                return v.strip()
    return ""


def _extract_cover(path: Path) -> Optional[bytes]:
    """返回内嵌封面字节。"""
    try:
        if FLAC is not None and path.suffix.lower() == ".flac":
            audio = FLAC(str(path))
            if audio.pictures:
                return audio.pictures[0].data
            return None
    except Exception:
        pass
    try:
        if MutagenFile is not None:
            f = MutagenFile(str(path))
            if f is None:
                return None
            for key in ("covr", "metadata_block_picture"):
                if key in getattr(f, "tags", {}):
                    val = f.tags[key]
                    if key == "covr" and val:
                        return bytes(val[0])
            if getattr(f, "pictures", None):
                return f.pictures[0].data
    except Exception:
        pass
    return None


def cover_for(path: str, folder: Optional[str] = None) -> Optional[str]:
    """返回封面图片路径（缓存到本地）；没有封面则返回 None。"""
    p = Path(path)
    folder = folder or str(p.parent)
    try:
        stamp = f"{p}|{p.stat().st_mtime_ns}|{p.stat().st_size}"
    except OSError:
        stamp = str(p)
    key = hashlib.sha1(stamp.encode("utf-8", "ignore")).hexdigest()[:20]
    cached = _cache_dir() / f"{key}.img"
    if cached.exists():
        return str(cached)

    data = _extract_cover(p)
    if data:
        cached.write_bytes(data)
        return str(cached)

    for name in FOLDER_COVERS:
        cand = Path(folder) / name
        if cand.exists():
            return str(cand)
    return None


FLAC_MAGIC = b"fLaC"


def is_valid_audio(path: str) -> bool:
    """快速判断文件是不是真正的音频（挡住下载失败留下的 HTML/空文件）。"""
    try:
        p = Path(path)
        size = p.stat().st_size
        if size < 128:
            return False
        with open(p, "rb") as f:
            head = f.read(16)
        low = head.lower()
        if low.startswith((b"<!doctype", b"<html", b"<?xml", b"{", b"\xef\xbb\xbf")):
            return False
        ext = p.suffix.lower()
        if ext == ".flac":
            return head.startswith(FLAC_MAGIC)
        if ext == ".wav":
            return low.startswith(b"riff")
        if ext in (".mp3",) and head.startswith(b"ID3"):
            return True
        return True
    except OSError:
        return False


def read_track(path: str) -> Track:
    p = Path(path)
    t = Track(path=str(p), folder=str(p.parent))
    try:
        st = p.stat()
        t.size = st.st_size
    except OSError:
        pass

    t.extra["valid"] = is_valid_audio(str(p))

    # 基本信息（soundfile 很快，且能给出准确的时长/采样率/位深）
    try:
        import soundfile as sf
        info = sf.info(str(p))
        t.duration = float(info.frames) / float(info.samplerate or 1)
        t.samplerate = int(info.samplerate)
        t.channels = int(info.channels)
        t.bits = {"PCM_16": 16, "PCM_24": 24, "PCM_32": 32, "PCM_S8": 8, "FLOAT": 32, "DOUBLE": 64}.get(info.subtype, 0)
        t.fmt = info.format or p.suffix.lstrip(".").upper()
    except Exception:
        t.fmt = p.suffix.lstrip(".").upper()

    if t.duration <= 0 and not t.extra.get("valid"):
        t.fmt = "损坏"

    tags = {}
    if MutagenFile is not None:
        try:
            f = MutagenFile(str(p), easy=True)
            if f is not None and f.tags:
                tags = {str(k).lower(): v for k, v in f.tags.items()}
                if f.info is not None:
                    if not t.duration:
                        t.duration = float(getattr(f.info, "length", 0) or 0)
                    if not t.samplerate:
                        t.samplerate = int(getattr(f.info, "sample_rate", 0) or 0)
                    if not t.bits:
                        t.bits = int(getattr(f.info, "bits_per_sample", 0) or 0)
                    t.bitrate = int((getattr(f.info, "bitrate", 0) or 0) / 1000)
        except Exception:
            pass

    t.title = _first(tags, "title") or p.stem
    t.artist = _first(tags, "artist", "albumartist", "album artist")
    t.album = _first(tags, "album")
    t.track_no = _first(tags, "tracknumber", "track")
    t.year = _first(tags, "date", "year")
    t.genre = _first(tags, "genre")

    # 没有任何标题标签时，从文件名推断 `歌名 - 歌手`（中文资源常见格式）
    if not _first(tags, "title"):
        from .lyrics import guess_title_artist
        gt, ga = guess_title_artist(t)
        if gt:
            t.title = gt
        if not t.artist and ga:
            t.artist = ga
    t.extra["tagged"] = bool(_first(tags, "title") or _first(tags, "artist"))
    return t


def scan_folder(root: str, recursive: bool = True) -> list[Track]:
    root_p = Path(root)
    if not root_p.exists():
        return []
    if root_p.is_file():
        return [read_track(str(root_p))] if root_p.suffix.lower() in AUDIO_EXTS else []
    it: Iterable[Path] = root_p.rglob("*") if recursive else root_p.glob("*")
    files = sorted([p for p in it if p.is_file() and p.suffix.lower() in AUDIO_EXTS],
                   key=lambda p: (str(p.parent).lower(), _track_sort_key(p.name)))
    return [read_track(str(p)) for p in files]


def _track_sort_key(name: str):
    head = name.split(" ")[0].split("-")[0].split(".")[0]
    return (0, int(head), name.lower()) if head.isdigit() else (1, 0, name.lower())
