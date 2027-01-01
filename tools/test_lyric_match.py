"""在线歌词匹配规则回归测试（无 GUI、无网络）。

覆盖：同名同歌手通过；同名不同歌手拒绝；版本标记拒绝；
时长差过大拒绝；feat/多歌手/无歌手标签等边界。

用法： python tools/test_lyric_match.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from flacplayer.lyrics import _match_score, _norm_title

CASES = [
    # (说明, own_title, own_artist, own_dur, cand_title, cand_artist, cand_dur, 期望)
    ("同名同歌手同长度", "慢性病", "周深", 263, "慢性病", "周深", 263, True),
    ("时长差 0.5 秒仍可", "慢性病", "周深", 263, "慢性病", "周深", 262.5, True),
    ("同名不同歌手 → 拒绝", "慢性病", "周深", 263, "慢性病", "张三", 240, False),
    ("歌名只是前缀 → 拒绝", "新歌未收录", "某新人", 200, "新歌", "某新人", 200, False),
    ("完全无关的歌 → 拒绝", "新歌", "某新人", 200, "晴天", "周杰伦", 269, False),
    ("时长差 137 秒 → 拒绝", "慢性病", "周深", 263, "慢性病", "周深", 400, False),
    ("只有 Live 版可用 → 接受（降优先级）", "慢性病", "周深", 263, "慢性病 (Live)", "周深,薛之谦", 263, True),
    ("本地也是 Live 则正常接受", "慢性病 (Live)", "周深", 263, "慢性病 (Live)", "周深", 263, True),
    ("伴奏版歌名歌手对得上 → 接受（降优先级）", "诀别书", "邓垚", 240, "诀别书 (伴奏)", "邓垚", 240, True),
    ("feat 写在括号里不影响", "time machine (feat. aren park)", "mj apanay", 200,
     "time machine", "mj apanay", 200, True),
    ("多歌手包含本地歌手", "手心的蔷薇", "林俊杰", 250, "手心的蔷薇", "林俊杰, G.E.M.邓紫棋", 250, True),
    ("无歌手标签：歌名+时长一致才收", "诀别书", "", 240, "诀别书", "邓垚", 240, True),
    ("无歌手标签：时长不符 → 拒绝", "诀别书", "", 240, "诀别书", "邓垚", 300, False),
    ("无歌手标签：候选是伴奏 → 接受（降优先级）", "诀别书", "", 240, "诀别书 (伴奏)", "邓垚", 240, True),
    ("Live 版歌手对不上 → 拒绝", "慢性病", "周深", 263, "慢性病 (Live)", "容祖儿", 236, False),
]

fails = 0
for desc, ot, oa, od, ct, ca, cd, expect in CASES:
    ok, score = _match_score(ot, oa, od, ct, ca, cd)
    good = ok == expect
    if not good:
        fails += 1
    print(f"{'PASS' if good else 'FAIL'}  {desc}  (ok={ok}, expect={expect}, score={score:.2f})")

# 同一条目有原版和 Live 时，原版应优先
ok_n, sc_n = _match_score("晴天", "周杰伦", 269, "晴天", "周杰伦", 269)
ok_l, sc_l = _match_score("晴天", "周杰伦", 269, "晴天 (Live)", "周杰伦", 269)
assert ok_n and ok_l and sc_n > sc_l, (sc_n, sc_l)
print(f"PASS  原版优先于 Live  (原版 {sc_n:.2f} > Live {sc_l:.2f})")

# 归一化：括号、大小写、标点都应被忽略
assert _norm_title("Time Machine (feat. aren park)") == _norm_title("time machine"), "归一化失败"
print("PASS  标题归一化忽略括号/大小写")

print(f"\n合计 {len(CASES)} 条，失败 {fails} 条")
sys.exit(1 if fails else 0)
