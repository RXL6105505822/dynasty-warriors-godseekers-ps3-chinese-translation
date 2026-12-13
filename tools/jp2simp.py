# -*- coding: utf-8 -*-
"""Convert Japanese shinjitai / traditional kanji forms in text to Simplified Chinese,
using OpenCC dictionaries (JPShinjitaiCharacters, JPShinjitaiPhrases, TSCharacters, TSPhrases).

Dictionaries are downloaded from https://github.com/BYVoid/OpenCC (Apache-2.0) into
data/font/research/ (not committed).

Usage: py -3 tools/jp2simp.py "text"
"""
import os, sys, json

PROJ = r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans"
DICTDIR = os.path.join(PROJ, "data", "font", "research")


def load_dict(name):
    m = {}
    path = os.path.join(DICTDIR, name + ".txt")
    if not os.path.exists(path):
        return m
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        vals = parts[1].split(" ")
        if vals and vals[0]:
            m[parts[0]] = vals[0]
    return m


_jp_chars = load_dict("JPShinjitaiCharacters")
_jp_phrases = load_dict("JPShinjitaiPhrases")
_ts_chars = load_dict("TSCharacters")
_ts_phrases = load_dict("TSPhrases")

# manual fixes for known mis-conversions (JP/traditional -> Simplified)
FIX_MAP = {
    "擧": "举", "竝": "并", "鬭": "斗", "郞": "郎", "硏": "研", "緖": "绪",
    "澁": "涩", "槪": "概", "萠": "萌", "衞": "卫", "愼": "慎", "晄": "晃",
    "飜": "翻", "鄕": "乡", "敍": "叙", "甁": "瓶", "襃": "褒", "廻": "回",
}

_C_SET = None


def _font_charset():
    """Chars that already have glyphs in the game's font (current table)."""
    global _C_SET
    if _C_SET is None:
        try:
            t = json.load(open(os.path.join(DICTDIR, "ps3_font_table.json"), encoding="utf-8"))
            _C_SET = set(c for c in t["chars"][7:] if c)
        except Exception:
            _C_SET = set()
    return _C_SET


def _in_gb2312(c):
    try:
        c.encode("gb2312")
        return True
    except Exception:
        return False


def _ts_char(c):
    return _ts_chars.get(c, c)


def _to_simp(trad_text):
    if _ts_phrases:
        out = []
        i = 0
        n = len(trad_text)
        maxlen = max(len(k) for k in _ts_phrases)
        while i < n:
            matched = False
            for L in range(min(maxlen, n - i), 0, -1):
                key = trad_text[i:i + L]
                if key in _ts_phrases:
                    out.append(_ts_phrases[key])
                    i += L
                    matched = True
                    break
            if not matched:
                out.append(_ts_char(trad_text[i]))
                i += 1
        return "".join(out)
    return "".join(_ts_char(c) for c in trad_text)


def _jp_char(c):
    t = _jp_chars.get(c, c)
    return _ts_char(t)


def convert(text):
    """Convert Japanese kanji forms to simplified Chinese (phrase-aware)."""
    out = []
    i = 0
    n = len(text)
    maxlen = max(len(k) for k in _jp_phrases) if _jp_phrases else 0
    cs = _font_charset()
    while i < n:
        matched = False
        for L in range(min(maxlen, n - i), 0, -1):
            key = text[i:i + L]
            if key in _jp_phrases:
                out.append(_to_simp(_jp_phrases[key]))
                i += L
                matched = True
                break
        if not matched:
            src = text[i]
            dst = _jp_char(src)
            dst = FIX_MAP.get(dst, dst)
            # rare/variant target not covered by the game font: keep source char (which is covered)
            if dst not in cs and src in cs and not _in_gb2312(dst):
                dst = src
            out.append(dst)
            i += 1
    return "".join(out)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        print(convert(" ".join(sys.argv[1:])))
    else:
        sample = "説譲我往南、\n可到底往何走……\n南辺是都城\x1bC4洛陽\x1bR？"
        print(convert(sample))
