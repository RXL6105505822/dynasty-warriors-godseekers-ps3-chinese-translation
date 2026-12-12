# -*- coding: utf-8 -*-
"""Validate translation batches, convert Simplified Chinese into JIS X 0213 glyphs,
and produce the final per-row writeback map for the rebuild tool.

Inputs : data/translation/manifest_<scope>.json, worklist_<scope>.jsonl,
         batches/*.jsonl, out/*.zh.jsonl, rows_<scope>.json
Outputs: data/translation/<scope>_final.jsonl      (id -> final text, ESC codes substituted)
         data/translation/patch_map_<scope>_entry<N>.json
         data/analysis/zh_validation_<scope>.json
"""
import argparse, base64, json, os, re, sys

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TR = os.path.join(PROJECT, "data", "translation")
sys.path.insert(0, os.path.join(PROJECT, "tools"))

TOKEN_RE = re.compile(r'\[(C[1-5]|R|A\d|btn:([^/\]]+)[^\]]*)\]')
PLACE_RE = re.compile(r'%%|%[-+ #0]*\d*(?:\.\d+)?[sdifuxX]')
KANA_RE = re.compile(r'[\u3041-\u30fa\u30fd-\u30ff]')   # exclude ・ (U+30FB)

# 可用字形集：**游戏内置字体实际能渲染的字符**。
# 由实机录像比对确认：本作文字渲染用的是游戏自带的（子集化）字体，其覆盖范围 =
# 游戏原文（UTF-8 文本表）用过的字符集合；字体里没有的字符会被游戏画成「※」。
# 数据集：data/font/game_text_charset.json（2,657 字 + ASCII + 换行/制表）
_charset = json.load(open(os.path.join(PROJECT, "data", "font", "game_text_charset.json"), encoding="utf-8"))
CHARSET = set(_charset["codepoints"])
CHARSET |= set(range(0x20, 0x7F))          # ASCII
CHARSET |= {0x0A, 0x09}                    # newline / tab

MAPRAW = json.load(open(os.path.join(PROJECT, "data", "font", "simplified_to_jis_map.json"), encoding="utf-8"))
SMAP = MAPRAW["mapping"]

OPENCC = {}
try:
    for line in open(os.path.join(PROJECT, "data", "font", "vendor", "opencc_STCharacters.txt"), encoding="utf-8"):
        p = line.rstrip("\n").split("\t")
        if len(p) >= 2:
            OPENCC[p[0]] = p[1].split()
except Exception:
    pass

# 字符替换表：译文用字 -> 游戏字体可渲染字符（可为空串=删除，也可多字）
_map = json.load(open(os.path.join(PROJECT, "data", "font", "game_text_map.json"), encoding="utf-8"))
MANUAL = dict(_map.get("chars") or {})
WORD_MAP = dict(_map.get("words") or {})
DELETE_DEFAULT = bool(_map.get("delete_default", True))
try:
    _extra_map = json.load(open(os.path.join(PROJECT, "data", "font", "game_text_map_extra.json"),
                                encoding="utf-8"))
    for k, v in (_extra_map.get("chars") or {}).items():
        MANUAL.setdefault(k, v)
    for k, v in (_extra_map.get("words") or {}).items():
        WORD_MAP.setdefault(k, v)
    for k, v in (_extra_map.get("words2") or {}).items():
        WORD_MAP[k] = v
except Exception:
    pass
_WORD_KEYS = sorted(WORD_MAP, key=len, reverse=True)
# 旧的追加人工表（只取其中仍适用的单字映射作为后备）
try:
    _extra = json.load(open(os.path.join(PROJECT, "data", "font", "manual_extra_map.json"), encoding="utf-8"))
    for k, v in _extra["manual"].items():
        MANUAL.setdefault(k, v)
except Exception:
    pass


def _resolve_char(ch, depth=0):
    """Return a string consisting only of renderable chars, or '' (delete)."""
    if ord(ch) in CHARSET:
        return ch
    if depth > 4:
        return ""
    if ch in MANUAL:
        v = MANUAL[ch]
        if v == "":
            return ""
        out = []
        for c in v:
            r = _resolve_char(c, depth + 1)
            if r == "" and ord(c) not in CHARSET:
                return ""      # mapping value not renderable -> fall back
            out.append(r)
        return "".join(out)
    cands = list(SMAP.get(ch) or [])
    cands += [c for c in OPENCC.get(ch, []) if len(c) == 1]
    for c in cands:
        r = _resolve_char(c, depth + 1)
        if r != "":
            return r
    return "" if DELETE_DEFAULT else ch


def esc_for(token, btn):
    if btn is not None:
        return b"\x1bP" + btn.encode("ascii", "ignore")[:1]
    if token.startswith("C"):
        return b"\x1bC" + token[1:].encode()
    if token == "R":
        return b"\x1bR"
    if token.startswith("A"):
        return b"\x1bA" + token[1:].encode()
    raise ValueError(f"unknown token {token}")


def convert_chars(seg, unresolved):
    for a in _WORD_KEYS:
        seg = seg.replace(a, WORD_MAP[a])
    out = []
    for ch in seg:
        if ord(ch) in CHARSET:
            out.append(ch)
            continue
        r = _resolve_char(ch)
        if r == "" and ch not in MANUAL:
            # 表里没有、只能兜底删除的字符（需要补映射）
            unresolved[ch] = unresolved.get(ch, 0) + 1
        out.append(r)
    return "".join(out)


def finalize_text(zh_clean):
    """Replace tokens with real ESC bytes and convert Chinese chars to JIS-safe glyphs."""
    out = []
    unresolved = {}
    pos = 0
    for m in TOKEN_RE.finditer(zh_clean):
        out.append(convert_chars(zh_clean[pos:m.start()], unresolved).encode("utf-8"))
        out.append(esc_for(m.group(1), m.group(2)))
        pos = m.end()
    out.append(convert_chars(zh_clean[pos:], unresolved).encode("utf-8"))
    return b"".join(out), unresolved


def table_text_fields(entry_idx):
    """path_string -> field index of the 'text' column, for one decompressed entry."""
    import parse_text_container as P
    buf = open(os.path.join(PROJECT, "data", "extracted", f"{entry_idx:05d}.bin"), "rb").read()
    out = {}
    for node in P.parse_payload(buf):
        if node.kind != "xl":
            continue
        names = P.LAYOUTS.get(tuple(node.table.opcodes),
                              tuple(f"col{i}" for i in range(len(node.table.opcodes))))
        if "text" in names:
            out["/".join(str(x) for x in node.path)] = names.index("text")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scope", default="entry1")
    args = ap.parse_args()
    scope = args.scope
    man = json.load(open(os.path.join(TR, f"manifest_{scope}.json"), encoding="utf-8"))
    work = [json.loads(l) for l in open(os.path.join(TR, f"worklist_{scope}.jsonl"), encoding="utf-8")]
    src = {r["id"]: r["text"] for r in work}
    rows_map = json.load(open(os.path.join(TR, f"rows_{scope}.json"), encoding="utf-8"))

    zh = {}
    missing_files = []
    for b in man["batches"]:
        base = os.path.basename(b["file"]).replace(".jsonl", "")
        p = os.path.join(TR, "out", base + ".zh.jsonl")
        if not os.path.exists(p):
            missing_files.append(base)
            continue
        for l in open(p, encoding="utf-8"):
            l = l.strip()
            if not l:
                continue
            rec = json.loads(l)
            zh[int(rec["id"])] = rec["zh"]

    report = {"scope": scope, "unique": len(src), "translated": len(zh),
              "missing_batches": missing_files, "missing_ids": [], "errors": [],
              "empty_zh": []}
    final = {}
    unresolved_all = {}
    for i in sorted(src):
        srctext = src[i]
        if i not in zh:
            report["missing_ids"].append(i)
            continue
        zt = zh[i]
        if not zt.strip():
            report["empty_zh"].append(i)
            continue
        stoks = [t[0] for t in TOKEN_RE.findall(srctext)]
        ztoks = [t[0] for t in TOKEN_RE.findall(zt)]
        # 颜色等控制 token 允许随人名移动顺序，仅要求多重集合一致（保证成对数量不变）
        if sorted(stoks) != sorted(ztoks):
            report["errors"].append({"id": i, "kind": "token_mismatch",
                                     "src": srctext[:80], "zh": zt[:80]})
            continue
        sp = PLACE_RE.findall(srctext)
        zp = PLACE_RE.findall(zt)
        if sp != zp:
            report["errors"].append({"id": i, "kind": "placeholder_mismatch",
                                     "src": srctext[:80], "zh": zt[:80]})
            continue
        if KANA_RE.search(TOKEN_RE.sub("", zt)):
            report["errors"].append({"id": i, "kind": "kana_in_translation",
                                     "src": srctext[:80], "zh": zt[:80]})
        data, unres = finalize_text(zt)
        final[i] = data
        for ch, n in unres.items():
            unresolved_all[ch] = unresolved_all.get(ch, 0) + n
    report["unresolved_chars"] = unresolved_all
    report["ok"] = (not report["missing_ids"] and not report["errors"] and not missing_files)

    with open(os.path.join(TR, f"{scope}_final.jsonl"), "w", encoding="utf-8") as f:
        for i in sorted(final):
            f.write(json.dumps({"id": i, "text_b64": base64.b64encode(final[i]).decode()},
                               ensure_ascii=False) + "\n")

    # per-entry writeback map
    entries = {}
    for i in final:
        for e, path, row in rows_map[str(i)]:
            entries.setdefault(e, set()).add(tuple(path))
    text_fields = {e: table_text_fields(e) for e in entries}
    overrides = {}
    for i, data in final.items():
        for e, path, row in rows_map[str(i)]:
            pkey = "/".join(str(x) for x in path)
            fi = text_fields[e].get(pkey)
            overrides.setdefault(e, []).append({
                "path": path, "row": row, "field": fi,
                "text": data.decode("utf-8"),
            })
    for e, ov in overrides.items():
        out = {"entry": e, "overrides": ov}
        with open(os.path.join(TR, f"patch_map_{scope}_entry{e}.json"), "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False)
    report["overrides"] = {str(e): len(v) for e, v in overrides.items()}
    os.makedirs(os.path.join(PROJECT, "data", "analysis"), exist_ok=True)
    with open(os.path.join(PROJECT, "data", "analysis", f"zh_validation_{scope}.json"), "w",
              encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print(json.dumps({k: report[k] for k in
                      ("unique", "translated", "missing_batches", "ok", "overrides")},
                     ensure_ascii=False))
    print("missing_ids:", len(report["missing_ids"]), "errors:", len(report["errors"]))
    print("unresolved chars:", len(unresolved_all), "".join(unresolved_all.keys())[:100])


if __name__ == "__main__":
    main()
