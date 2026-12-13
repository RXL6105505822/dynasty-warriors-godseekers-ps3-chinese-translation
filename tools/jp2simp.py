# -*- coding: utf-8 -*-
"""Convert Japanese shinjitai / traditional kanji forms in text to Simplified Chinese,
using OpenCC dictionaries (JPShinjitaiCharacters, JPShinjitaiPhrases, TSCharacters).

These dictionaries are downloaded from https://github.com/BYVoid/OpenCC (Apache-2.0) and stored
in data/font/research/ (not committed to the repository).

Usage: py -3 tools/jp2simp.py "text"
"""
import os, sys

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


def _ts_char(c):
    return _ts_chars.get(c, c)


def _to_simp(trad_text):
    # phrase first (longest match), then characters
    if _ts_phrases:
        out = []
        i = 0
        n = len(trad_text)
        maxlen = max(len(k) for k in _ts_phrases) if _ts_phrases else 0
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
            out.append(_jp_char(text[i]))
            i += 1
    return "".join(out)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        print(convert(" ".join(sys.argv[1:])))
    else:
        sample = "説譲我往南、\n可到底往何走……\n南辺是都城\x1bC4洛陽\x1bR？"
        print(convert(sample))
