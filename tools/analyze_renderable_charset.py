# -*- coding: utf-8 -*-
"""Analyse what the game's in-engine font can actually render.

The gameplay video (RPCS3, our v2 patch) shows some Chinese characters rendered as "※".
This script:
 1. builds candidate "renderable" char sets from the original game text
    (all_rows.jsonl, split by encoding utf-8 vs cp932);
 2. checks where chars observed missing/present in the video fall in those sets;
 3. reports how many chars of our current translations fall outside them.
"""
import json, collections, os, sys

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# chars observed in video frames (cutscene subtitles) as rendered / as "※"
OBSERVED_PRESENT = "那家騰着説土里鑽出来是仙復活了若黄巾賊就在近我住的地方許会被襲撃考慮到周囲地形不発 生害没過人身御供就是因某種原因倒下的古代人環境未腐敗" \
                     .replace(" ", "")
OBSERVED_MISSING = "些夥鬧附，們或啊但災也听么而"

# original text per encoding
utf8_chars = set()
cp932_chars = set()
utf8_only = set()
for line in open(os.path.join(PROJ, "data", "text", "all_rows.jsonl"), encoding="utf-8"):
    r = json.loads(line)
    t = r.get("text") or ""
    enc = r.get("encoding")
    if enc == "cp932":
        cp932_chars.update(t)
    else:
        utf8_chars.update(t)
        utf8_only.update(t)
print("utf8 rows charset:", len(utf8_chars))
print("cp932 rows charset:", len(cp932_chars))
print("in both:", len(utf8_chars & cp932_chars))

print("\n== observed MISSING vs candidate sets ==")
for c in OBSERVED_MISSING:
    print(f"  {c} utf8={c in utf8_only} cp932only={c in cp932_chars and c not in utf8_only}")
print("\n== observed PRESENT vs candidate sets ==")
notin = [c for c in OBSERVED_PRESENT if c not in utf8_only]
print("present-but-not-in-utf8-set:", "".join(notin))

# where do 災/而 occur
print("\n== occurrences of 災 / 而 ==")
for ch in "災而":
    hits = collections.Counter()
    for line in open(os.path.join(PROJ, "data", "text", "all_rows.jsonl"), encoding="utf-8"):
        r = json.loads(line)
        if ch in (r.get("text") or ""):
            hits[(r.get("entry"), r.get("encoding"))] += 1
    print(ch, hits.most_common(10))

# our translation charset vs utf8_only
tr = set()
import glob
for p in glob.glob(os.path.join(PROJ, "data", "translation", "patch_map_*.json")):
    d = json.load(open(p, encoding="utf-8"))
    for o in d["overrides"]:
        for ch in o["text"]:
            if ch not in "\x1b\n\t":
                tr.add(ch)
outside = sorted(tr - utf8_only)
print("\ntranslation chars:", len(tr), "outside utf8-only set:", len(outside))
print("".join(outside[:200]))
# save candidate set (utf8 text chars + ascii/newline)
allowed = sorted(ord(c) for c in utf8_only) + list(range(0x20, 0x7F)) + [0x0A, 0x09]
json.dump({"source": "original game text (UTF-8 tables only) + ASCII",
           "codepoints": sorted(set(allowed))},
          open(os.path.join(PROJ, "data", "font", "game_text_charset.json"), "w", encoding="utf-8"),
          ensure_ascii=False)
print("\nsaved data/font/game_text_charset.json, codepoints:", len(set(allowed)))
