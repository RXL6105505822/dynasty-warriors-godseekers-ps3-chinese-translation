# -*- coding: utf-8 -*-
"""Evaluate mapping of translation chars into the original-game-text charset."""
import json, glob, collections, os

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
allowed = set(json.load(open(os.path.join(PROJ, "data", "font", "game_text_charset.json"), encoding="utf-8"))["codepoints"])
allowed = set(chr(c) for c in allowed) | set("\n\t")

# freq of original text chars
freq = collections.Counter()
for line in open(os.path.join(PROJ, "data", "text", "all_rows.jsonl"), encoding="utf-8"):
    r = json.loads(line)
    if r.get("encoding") == "cp932":
        continue
    freq.update(r.get("clean") or "")
json.dump({"freq": dict(freq.most_common())}, open(os.path.join(PROJ, "data", "font", "game_text_freq.json"), "w", encoding="utf-8"), ensure_ascii=False)

SMAP = json.load(open(os.path.join(PROJ, "data", "font", "simplified_to_jis_map.json"), encoding="utf-8"))["mapping"]
OPENCC = {}
for line in open(os.path.join(PROJ, "data", "font", "vendor", "opencc_STCharacters.txt"), encoding="utf-8"):
    p = line.rstrip("\n").split("\t")
    if len(p) >= 2:
        OPENCC[p[0]] = p[1].split()
MANUAL = json.load(open(os.path.join(PROJ, "data", "font", "manual_extra_map.json"), encoding="utf-8"))["manual"]

# current translations charset
tr = set()
for p in glob.glob(os.path.join(PROJ, "data", "translation", "patch_map_*.json")):
    d = json.load(open(p, encoding="utf-8"))
    for o in d["overrides"]:
        for ch in o["text"]:
            if ch not in "\x1b\n\t":
                tr.add(ch)
outside = sorted(c for c in tr if c not in allowed)
print("translation chars:", len(tr), "outside:", len(outside))


def resolve(ch, depth=0):
    """Return list of candidate chars that are in allowed (via 1-2 step mapping)."""
    if ch in allowed:
        return [ch]
    if ch in MANUAL:
        v = MANUAL[ch]
        return [v] if v == "" else ([v] if v in allowed else resolve(v, depth + 1))
    cands = list(SMAP.get(ch) or []) + [c for c in OPENCC.get(ch, []) if len(c) == 1]
    out = []
    for c in cands:
        if depth > 2:
            break
        if c in allowed:
            out.append(c)
        elif c in MANUAL:
            v = MANUAL[c]
            if v == "":
                return [""]
            if v in allowed:
                out.append(v)
        else:
            out.extend(resolve(c, depth + 1))
    # dedupe, prefer frequent chars in original text
    seen = []
    for c in out:
        if c not in seen:
            seen.append(c)
    seen.sort(key=lambda c: -freq.get(c, 0))
    return seen


ok = {}
bad = []
for ch in outside:
    cands = resolve(ch)
    if cands:
        ok[ch] = cands
    else:
        bad.append(ch)
print("resolvable:", len(ok), "unresolved:", len(bad))
print("unresolved:", "".join(bad))
# show some picks
show = list(ok.items())[:40]
print("samples:", [(k, v[0], freq.get(v[0], 0)) for k, v in show])
json.dump({"ok": {k: v for k, v in ok.items()}, "bad": bad},
          open(os.path.join(PROJ, "data", "font", "remap_eval.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
