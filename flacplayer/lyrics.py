"""歌词：LRC 解析、多来源获取（内嵌 / 同名 .lrc / 在线搜索 / 手动）。

LRC 时间轴示例：
    [ti:歌名]
    [00:12.34]第一句
    [00:12.34][01:02.00]重复的副歌
    [00:15.00]<00:15.00>逐字<00:15.50>歌词
"""
from __future__ import annotations

import difflib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from .audio import Track
from .library import data_dir

UA = "FLACPlayer/1.0 (local music player; contact: none)"
BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
LRCLIB_BASE = "https://lrclib.net/api"

# 备用在线歌词源（网易云公开接口）。国内访问快、多为逐行 LRC，
# 作为 LRCLIB 不可用时的兜底。接口非官方，失效时会被自动跳过。
NETEASE_SEARCH = "https://music.163.com/api/search/get/web"
NETEASE_LYRIC = "https://music.163.com/api/song/lyric"

# 在线歌词尝试顺序：先网易云（快），失败再走 LRCLIB（覆盖国际曲目）
ONLINE_ORDER = ("netease", "lrclib")

# 网易云歌词开头的制作人员行，例如「作词 : 薛之谦」
_CREDIT_RE = re.compile(
    r"^\s*(作词|作曲|编曲|制作人?|混音|母带|录音|和声|监制|出品|发行|吉他|贝斯|鼓|键盘|"
    r"弦乐|OP|SP|词|曲|演唱|原唱|策划|统筹|封面|文案|配唱|人声|录音师|混音师)\s*[:：]")

TIME_RE = re.compile(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]")
OFFSET_RE = re.compile(r"\[offset:\s*([+-]?\d+)\s*\]", re.I)
META_RE = re.compile(r"^\[(ti|ar|al|by|offset|re|ve|length):(.*)\]$", re.I)
TAG_RE = re.compile(r"<(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?>")


# ---------------------------------------------------------------- 繁简转换
_ZHCONV = None


def _zhconv():
    """惰性加载 zhconv（纯 Python + 一张词表），失败时返回 None 不影响其它功能。"""
    global _ZHCONV
    if _ZHCONV is False:
        return None
    if _ZHCONV is None:
        try:
            import warnings
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")   # zhconv 会报 pkg_resources 弃用警告
                import zhconv as _m
            _ZHCONV = _m
        except Exception:
            _ZHCONV = False
            return None
    return _ZHCONV


# 繁体字特征（只收「繁体独有、简体不会出现」的字，用于判断要不要转换）
_TRAD_CHARS = set(
    "後乾髮鬥鬱鑑嚮麼這麼來時發現說話聽見讓給從東邊點樣還開關門問間聞們個價錢"
    "樂隊會愛戀憶願學習慣經過與認識記當檔於為國學實對開頭題種業動員體現處總內兩"
    "邊長問題龍鳳誰詩詞語讀寫筆畫圖書電視機電腦網絡聯繫電話號碼媽爺兒歲數萬億倆妳"
    "牠無尋覓靈夢鄉親傷歡聲語響靜燈滅燭燒緣運氣車馬飛機場碼島嶼鄉鎮縣區園藝樹葉謝"
    "結飄歸裡為"
)


def to_simplified(text: str) -> str:
    """把歌词转成简体中文；已经是简体就原样返回。"""
    if not text:
        return text
    if not any(ch in _TRAD_CHARS for ch in text):
        return text
    conv = _zhconv()
    if conv is None:
        return text
    try:
        return conv.convert(text, "zh-cn")
    except Exception:
        return text


def _trad_score(text: str) -> int:
    """粗略估计繁体字数量，用来比较两份歌词哪份更像简体。"""
    return sum(1 for ch in text if ch in _TRAD_CHARS)


def _strip_credit_lines(text: str) -> str:
    """清理网易云歌词：去掉开头的制作人员行，以及只有时间戳的空行。

    制作人员行限定在前 12 秒内且形如「作词 : xxx」，避免误删正文歌词。
    """
    if not text:
        return text
    out = []
    for ln in text.split("\n"):
        m = TIME_RE.search(ln)
        if m:
            body = TIME_RE.sub("", ln).strip()
            if not body:
                continue      # 「[00:02.700]」这种空行，留着只会显示成一个「·」
            try:
                t = _to_sec(m.group(1), m.group(2), m.group(3))
            except Exception:
                t = 0.0
            if t <= 12.0 and _CREDIT_RE.match(body):
                continue      # 「作词 : 林夕」这类制作人员行
        out.append(ln)
    return "\n".join(out)



@dataclass
class Line:
    time: float
    text: str
    end: float = -1.0


@dataclass
class Lyrics:
    lines: list[Line] = field(default_factory=list)
    source: str = ""          # embedded | lrc | online | manual
    synced: bool = True
    title: str = ""
    artist: str = ""
    raw: str = ""
    provider: str = ""        # 在线歌词的具体来源，如 LRCLIB / 网易云

    def __bool__(self) -> bool:
        return bool(self.lines)

    @property
    def is_synced(self) -> bool:
        return self.synced and any(l.time >= 0 for l in self.lines)

    def index_at(self, seconds: float) -> int:
        """当前应高亮的行号；没有时间轴返回 -1。"""
        if not self.is_synced or not self.lines:
            return -1
        lo, hi = 0, len(self.lines) - 1
        if seconds < self.lines[0].time:
            return -1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.lines[mid].time <= seconds:
                lo = mid
            else:
                hi = mid - 1
        return lo


def _to_sec(m: str, s: str, frac: Optional[str]) -> float:
    t = int(m) * 60 + int(s)
    if frac:
        t += int(frac) / (10 ** len(frac))
    return t


def parse_lrc(text: str, source: str = "", fallback_duration: float = 0.0) -> Lyrics:
    """解析 LRC 或纯文本歌词。纯文本会按行均分时间轴。"""
    if not text:
        return Lyrics()
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    meta: dict[str, str] = {}
    offset = 0.0
    entries: list[tuple[float, str]] = []
    has_time = False

    for raw in text.split("\n"):
        line = raw.strip("\ufeff").strip()
        if not line:
            continue
        m = META_RE.match(line)
        if m:
            meta[m.group(1).lower()] = m.group(2).strip()
            continue
        stamps = list(TIME_RE.finditer(line))
        if not stamps:
            continue
        has_time = True
        body = TIME_RE.sub("", line)
        body = TAG_RE.sub("", body).strip()
        for st in stamps:
            entries.append((_to_sec(st.group(1), st.group(2), st.group(3)), body))

    if has_time:
        try:
            offset = float(meta.get("offset", "0") or 0) / 1000.0
        except ValueError:
            offset = 0.0
        entries = [(max(0.0, t - offset), txt) for t, txt in entries]
        entries.sort(key=lambda x: x[0])
        # 合并同一时间点的多行
        merged: list[tuple[float, str]] = []
        for t, txt in entries:
            if merged and abs(merged[-1][0] - t) < 0.02:
                if txt and txt not in merged[-1][1]:
                    merged[-1] = (merged[-1][0], (merged[-1][1] + " " + txt).strip())
            else:
                merged.append((t, txt))
        lines = [Line(t, txt) for t, txt in merged]
        for i, ln in enumerate(lines):
            ln.end = lines[i + 1].time if i + 1 < len(lines) else max(
                ln.time + 6.0, fallback_duration or ln.time + 6.0)
        return Lyrics(lines=lines, source=source, synced=True,
                      title=meta.get("ti", ""), artist=meta.get("ar", ""), raw=text)

    # ---- 纯文本：按行均分
    plain = [ln.strip() for ln in text.split("\n") if ln.strip()]
    if not plain:
        return Lyrics()
    dur = fallback_duration or max(4.0 * len(plain), 30.0)
    step = dur / max(len(plain), 1)
    lines = [Line(round(i * step, 3), txt) for i, txt in enumerate(plain)]
    for i, ln in enumerate(lines):
        ln.end = lines[i + 1].time if i + 1 < len(lines) else dur
    return Lyrics(lines=lines, source=source, synced=True, raw=text)


# ------------------------------------------------------------------ 来源
def guess_title_artist(track: Track) -> tuple[str, str]:
    """标签缺失时，从文件名猜歌名/歌手：`歌名 - 歌手` / `歌手 - 歌名`。"""
    title = track.title.strip()
    artist = track.artist.strip()
    stem = Path(track.path).stem
    # 去掉开头的序号
    stem_clean = re.sub(r"^\s*\d{1,3}[.\-_ ]+", "", stem)
    stem_clean = re.sub(r"\[[^\]]*\]|【[^】]*】|\([^)]*\)|（[^）]*）", " ", stem_clean).strip()
    if not artist:
        for sep in (" - ", " – ", " — ", "-", "－"):
            if sep in stem_clean:
                left, _, right = stem_clean.partition(sep)
                left, right = left.strip(), right.strip()
                if left and right:
                    # 中文歌曲常见 `歌名 - 歌手`
                    artist = right
                    break
    if not title or title == Path(track.path).stem or not track.artist:
        guess = re.sub(r"\s+-\s+.*$", "", stem_clean).strip()
        if guess:
            title = guess
    return title.strip(), artist.strip()


def embedded_lyrics(track: Track) -> str:
    try:
        from mutagen import File as MutagenFile
        f = MutagenFile(track.path)
        if f is None or not getattr(f, "tags", None):
            return ""
        keys = {}
        try:
            for k in f.tags.keys():
                keys[str(k).lower()] = k
        except Exception:
            return ""
        for want in ("lyrics", "unsyncedlyrics", "syncedlyrics", "unsynced lyrics", "lyrics-eng"):
            if want in keys:
                v = f.tags[keys[want]]
                if isinstance(v, (list, tuple)):
                    v = v[0] if v else ""
                v = str(v)
                if v.strip():
                    return v
    except Exception:
        pass
    return ""


def local_lrc(track: Track) -> str:
    p = Path(track.path)
    for cand in (p.with_suffix(".lrc"), p.with_suffix(".LRC"),
                 p.parent / (p.stem + ".lrc")):
        try:
            if cand.exists() and cand.stat().st_size > 4:
                for enc in ("utf-8-sig", "utf-8", "gb18030", "utf-16"):
                    try:
                        return cand.read_text(enc)
                    except UnicodeDecodeError:
                        continue
        except OSError:
            continue
    return ""


def lrc_save_path(track: Track) -> Path:
    return Path(track.path).with_suffix(".lrc")


# ------------------------------------------------------------------ 匹配规则
# 在线歌词宁可显示「未收录」，也不要把别的歌的歌词硬塞进来。
# 一个候选必须同时通过：歌名相似度、歌手匹配、时长一致性 三道关；
# 版本标记（Live/翻唱/伴奏…）不拒绝，只在多条候选里降低优先级。

_VARIANT_ASCII = ("live", "cover", "remix", "instrumental", "karaoke",
                  "demo", "acapella", "inst")
_VARIANT_CN = ("现场", "翻唱", "混音", "片段", "伴奏", "纯音乐", "清唱",
               "改编", "试听", "铃声", "合唱")
_BRACKETS_RE = re.compile(r"[\(（\[【\{][^\)）\]】\}]*[\)）\]】\}]")
_ARTIST_SEP_RE = re.compile(r"[\s,，、/&;；+×]+")
_FEAT_RE = re.compile(r"\b(?:feat|ft)\.?\s+", re.I)


def _strip_brackets(s: str) -> str:
    """去掉括号里的补充说明，如 (Live) / (《xx》主题曲) / [feat. xxx]。"""
    return _BRACKETS_RE.sub(" ", s or "")


def _norm_title(s: str) -> str:
    """歌名归一化：去括号说明、去 feat 后缀、小写、只保留文字。"""
    s = (s or "").lower()
    s = _strip_brackets(s)
    s = _FEAT_RE.sub(" ", s)
    s = re.sub(r"\s*-\s*(?:live|remix|伴奏|纯音乐|片段).*$", " ", s)
    return "".join(ch for ch in s if ch.isalnum())


def _artist_names(s: str) -> list[str]:
    """把「A, B / C」这类歌手串拆成单个名字并归一化。"""
    s = _strip_brackets(s or "").lower()
    s = _FEAT_RE.sub(" ", s)
    out = []
    for part in _ARTIST_SEP_RE.split(s):
        part = "".join(ch for ch in part if ch.isalnum())
        if part:
            out.append(part)
    return out


def _artist_match(own_artist: str, cand_artist: str) -> float:
    """本地歌手 vs 候选歌手的匹配度 0..1；本地没有歌手信息时返回 -1。"""
    own = _artist_names(own_artist)
    if not own:
        return -1.0
    cand = _artist_names(cand_artist)
    if not cand:
        return 0.0
    best = 0.0
    for a in own:
        for b in cand:
            if a == b:
                return 1.0
            if len(a) >= 2 and len(b) >= 2 and (a in b or b in a):
                best = max(best, 0.9)
            else:
                best = max(best, difflib.SequenceMatcher(None, a, b).ratio() * 0.95)
    return best


def _variant_mark(title: str) -> str:
    """标题里带的版本标记（Live / 伴奏 / 翻唱…），没有返回空串。"""
    low = (title or "").lower()
    bracket = " ".join(_BRACKETS_RE.findall(low))
    for m in _VARIANT_ASCII:
        if re.search(r"(?<![a-z])" + re.escape(m) + r"(?![a-z])", low):
            return m
    for m in _VARIANT_CN:
        if m in bracket or m in low.replace(" ", ""):
            return m
    return ""


def _match_score(own_title: str, own_artist: str, own_dur: float,
                 cand_title: str, cand_artist: str, cand_dur: float) -> tuple[bool, float]:
    """判断候选是否就是这首歌。返回 (是否可信, 打分用于多条合格候选中择优).

    硬性校验只有 歌名 / 歌手 / 时长 三条。Live、翻唱、伴奏等版本标记**不拒绝**，
    只降低择优分：有些歌目前全网只有 Live 版，那这个 Live 版就是它。
    """
    # 1) 版本标记：记录扣分，不拒绝了之
    mark = _variant_mark(cand_title)
    variant_penalty = 1.2 if (mark and mark not in (own_title or "").lower()) else 0.0

    # 2) 歌名：归一化后高度相似（≥0.86）才算同一首
    t1, t2 = _norm_title(own_title), _norm_title(cand_title)
    if not t1 or not t2:
        return False, 0.0
    t_ratio = difflib.SequenceMatcher(None, t1, t2).ratio()
    if t_ratio < 0.86:
        return False, 0.0

    # 3) 歌手：本地有歌手信息时必须对得上
    a_ratio = _artist_match(own_artist, cand_artist)
    if a_ratio < 0:
        # 本地没有歌手标签：只允许歌名完全一致 + 时长贴近
        if t_ratio < 1.0:
            return False, 0.0
        if not (own_dur and cand_dur) or abs(float(cand_dur) - float(own_dur)) > 5:
            return False, 0.0
    elif a_ratio < 0.8:
        return False, 0.0

    # 4) 时长：两边都有值时不能差太多
    dur_bonus = 0.0
    if own_dur and cand_dur:
        diff = abs(float(cand_dur) - float(own_dur))
        if diff > 12:
            return False, 0.0
        dur_bonus = 2.5 if diff <= 2 else 1.2 if diff <= 6 else 0.3

    score = t_ratio * 3.0 + (max(a_ratio, 0.0) * 2.0) + dur_bonus - variant_penalty
    return True, score


# ------------------------------------------------------------------ 在线
class LyricSignals(QObject):
    finished = Signal(str, object, bool)   # path, Lyrics|None, 是否网络/服务器故障


class OnlineLyricJob(QRunnable):
    """按 歌名+歌手+时长 去 LRCLIB 找歌词（免费、无需 Key）。"""

    def __init__(self, track: Track, title: str, artist: str):
        super().__init__()
        self.track = track
        self.title = title
        self.artist = artist
        self.net_error = False      # 请求失败（超时 / 5xx）而不是「确实没有」
        self.signals = LyricSignals()

    def _get(self, url: str, timeout: float = 10.0) -> Optional[dict]:
        """查在线歌词接口。404 是真的没有这首歌；其它错误（超时、5xx）算服务故障。"""
        # 网易云对 UA / Referer 有要求，不带头会返回空
        if "music.163.com" in url:
            headers = {"User-Agent": BROWSER_UA,
                       "Referer": "https://music.163.com/",
                       "Accept": "application/json, text/plain, */*"}
        else:
            headers = {"User-Agent": UA, "Accept": "application/json"}
        for attempt in range(2):
            try:
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    return json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return None
                self.net_error = True
                time.sleep(0.6 * (attempt + 1))
            except Exception:
                self.net_error = True
                time.sleep(0.6 * (attempt + 1))
        return None

    def run(self):
        result = None
        try:
            result = self._fetch()
        except Exception:
            result = None
            self.net_error = True
        # 程序可能已退出，signals 的 C++ 对象已被销毁，此时不能再 emit
        try:
            self.signals.finished.emit(self.track.path, result, self.net_error)
        except RuntimeError:
            pass

    def _fetch(self) -> Optional[Lyrics]:
        """按 ONLINE_ORDER 依次尝试各个在线来源，第一个有结果的胜出。"""
        for name in ONLINE_ORDER:
            fn = {"netease": self._fetch_netease, "lrclib": self._fetch_lrclib}.get(name)
            if fn is None:
                continue
            try:
                ly = fn()
            except Exception:
                self.net_error = True
                continue
            if ly is not None and ly.lines:
                return ly
        return None

    def _fetch_netease(self) -> Optional[Lyrics]:
        """网易云音乐公开接口：国内快，通常是逐行 LRC。"""
        if not self.title:
            return None
        q = {"s": f"{self.title} {self.artist}".strip(), "type": 1, "limit": 10}
        d = self._get(f"{NETEASE_SEARCH}?" + urllib.parse.urlencode(q))
        songs = (d.get("result") or {}).get("songs") if isinstance(d, dict) else None
        if not songs:
            return None
        dur = int(round(self.track.duration)) if self.track.duration else 0
        best = self._pick_netease(songs, dur)
        if best is None:
            return None
        sid = best.get("id")
        if not sid:
            return None
        y = self._get(f"{NETEASE_LYRIC}?id={sid}&lv=1&kv=1&tv=-1")
        if not isinstance(y, dict) or y.get("nolyric") or y.get("uncollected"):
            return None
        lrc = ((y.get("lrc") or {}).get("lyric") or "").strip()
        if not lrc:
            return None
        lrc = _strip_credit_lines(lrc)
        ly = parse_lrc(to_simplified(lrc), source="online",
                       fallback_duration=self.track.duration)
        ly.provider = "网易云音乐"
        ly.title = to_simplified(str(best.get("name") or ""))
        ly.artist = to_simplified(",".join(
            str(a.get("name") or "") for a in (best.get("artists") or [])))
        ly.raw = lrc
        return ly if ly.lines else None

    def _pick_netease(self, songs: list[dict], dur: int) -> Optional[dict]:
        """在搜索结果里挑出确实是这首歌的一条；没有合格候选就返回 None。"""
        best, best_score = None, 0.0
        for s in songs:
            nm = str(s.get("name") or "")
            an = ",".join(str(a.get("name") or "") for a in (s.get("artists") or []))
            if not nm:
                continue
            d = s.get("duration")
            cand_dur = float(d) / 1000.0 if d else 0.0
            ok, score = _match_score(self.title, self.artist, self.track.duration,
                                     nm, an, cand_dur)
            if not ok:
                continue
            if score > best_score:
                best, best_score = s, score
        return best

    def _fetch_lrclib(self) -> Optional[Lyrics]:
        dur = int(round(self.track.duration)) if self.track.duration else 0
        # 1) 精确匹配（带时长，最准）
        if self.title and self.artist and dur:
            q = {"track_name": self.title, "artist_name": self.artist, "duration": str(dur)}
            d = self._get(f"{LRCLIB_BASE}/get?" + urllib.parse.urlencode(q))
            if d and (d.get("syncedLyrics") or d.get("plainLyrics")):
                return self._build(d)
        # 2) 搜索后按标题/歌手/时长打分；优先挑简体版本
        queries = []
        if self.title:
            queries.append(f"{self.title} {self.artist}".strip())
        if self.artist and self.title:
            queries.append(self.title)
        for qtext in queries:
            d = self._get(f"{LRCLIB_BASE}/search?" + urllib.parse.urlencode({"q": qtext}))
            if not isinstance(d, list) or not d:
                continue
            best = self._pick(d, dur)
            if best is not None:
                return self._build(best)
        return None

    def _pick(self, items: list[dict], dur: int) -> Optional[dict]:
        """LRCLIB 搜索结果：同样必须通过歌名/歌手/时长/版本四道关。"""
        best, best_score = None, 0.0
        for it in items:
            body = it.get("syncedLyrics") or it.get("plainLyrics") or ""
            if not body.strip():
                continue
            tn = str(it.get("trackName") or "")
            an = str(it.get("artistName") or "")
            cd = it.get("duration")
            cand_dur = float(cd) if cd else 0.0
            ok, score = _match_score(self.title, self.artist, self.track.duration,
                                     tn, an, cand_dur)
            if not ok:
                continue
            # 同是合格候选时：带时间轴的优先，简体优先
            if it.get("syncedLyrics"):
                score += 0.8
            score -= min(2.0, _trad_score(body) * 0.02)
            if score > best_score:
                best, best_score = it, score
        return best

    def _build(self, d: dict) -> Optional[Lyrics]:
        synced = d.get("syncedLyrics") or ""
        plain = d.get("plainLyrics") or ""
        text = synced or plain
        if not text.strip():
            return None
        # 在线歌词很多是繁体，统一转成简体再显示
        text = to_simplified(text)
        ly = parse_lrc(text, source="online", fallback_duration=self.track.duration)
        ly.provider = "LRCLIB"
        ly.title = to_simplified(str(d.get("trackName") or ""))
        ly.artist = to_simplified(str(d.get("artistName") or ""))
        ly.raw = text
        if not synced:
            ly.synced = False
        return ly if ly.lines else None


# ------------------------------------------------------------------ 管理器
class LyricsManager(QObject):
    """统一处理：内嵌 → 同名 .lrc → 在线 → 手动。"""

    loaded = Signal(str, object)      # path, Lyrics (可为空 Lyrics)
    searching = Signal(str)           # path

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cache: dict[str, Lyrics] = {}
        self._pending: set[str] = set()
        self._manual: dict[str, Lyrics] = {}
        self._manual_file = data_dir() / "manual_lyrics.json"
        self._load_manual()

    # -- 手动歌词持久化
    def _load_manual(self):
        try:
            raw = json.loads(self._manual_file.read_text("utf-8"))
            for path, text in raw.items():
                ly = parse_lrc(to_simplified(text), source="manual")
                if ly.lines:
                    self._manual[path] = ly
        except Exception:
            pass

    def _save_manual(self):
        try:
            data = {p: ly.raw for p, ly in self._manual.items()}
            self._manual_file.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        except Exception:
            pass

    def set_manual(self, track: Track, text: str) -> Lyrics:
        ly = parse_lrc(to_simplified(text), source="manual", fallback_duration=track.duration)
        if ly.lines:
            self._manual[track.path] = ly
            self._save_manual()
            self._cache[track.path] = ly
            self.loaded.emit(track.path, ly)
        return ly

    def cached(self, track: Track) -> Optional[Lyrics]:
        return self._cache.get(track.path)

    def clear_cache(self, track: Track):
        self._cache.pop(track.path, None)

    def lookup(self, track: Track, allow_online: bool = True) -> Optional[Lyrics]:
        """同步查本地来源（内嵌 / .lrc / 手动），没有则返回 None。"""
        if track.path in self._cache:
            return self._cache[track.path]
        for getter, src in ((embedded_lyrics, "embedded"), (local_lrc, "lrc")):
            try:
                text = getter(track)
            except Exception:
                text = ""
            if text and text.strip():
                ly = parse_lrc(to_simplified(text), source=src,
                               fallback_duration=track.duration)
                if ly.lines:
                    self._cache[track.path] = ly
                    return ly
        if track.path in self._manual:
            return self._manual[track.path]
        return None

    def load(self, track: Track, allow_online: bool = True) -> Optional[Lyrics]:
        """先返回本地结果；若没有且允许联网，则后台搜索，完成后发 loaded 信号。"""
        ly = self.lookup(track)
        if ly is not None:
            return ly
        if not allow_online or track.path in self._pending:
            return None
        title, artist = guess_title_artist(track)
        if not title:
            return None
        self._pending.add(track.path)
        self.searching.emit(track.path)
        job = OnlineLyricJob(track, title, artist)
        job.signals.finished.connect(self._on_online)
        QThreadPool.globalInstance().start(job)
        return None

    def _on_online(self, path: str, ly: Optional[Lyrics], net_error: bool = False):
        self._pending.discard(path)
        if ly is not None and ly.lines:
            self._cache[path] = ly
        else:
            ly = Lyrics()
            if net_error:
                # 让界面能区分「服务挂了」和「确实没有这首歌」
                ly.source = "neterror"
        self.loaded.emit(path, ly)

    def save_lrc(self, track: Track, ly: Lyrics) -> Optional[Path]:
        """把歌词写回歌曲同目录的同名 .lrc。"""
        try:
            p = lrc_save_path(track)
            p.write_text(ly.raw or to_lrc(ly), "utf-8")
            return p
        except Exception:
            return None


def to_lrc(ly: Lyrics) -> str:
    out = []
    if ly.title:
        out.append(f"[ti:{ly.title}]")
    if ly.artist:
        out.append(f"[ar:{ly.artist}]")
    for ln in ly.lines:
        m, s = divmod(max(ln.time, 0), 60)
        out.append(f"[{int(m):02d}:{s:05.2f}]{ln.text}")
    return "\n".join(out)
