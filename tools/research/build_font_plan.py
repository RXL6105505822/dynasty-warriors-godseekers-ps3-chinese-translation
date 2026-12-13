# -*- coding: utf-8 -*-
"""Build the v5 font plan:
 1) convert v4 patch maps (translated text) from JP kanji forms to Simplified Chinese
 2) compute target charset = converted text chars + still-untranslated displayed text chars
 3) assign every new (not-yet-rendered) char to a free glyph slot
 4) emit patch.yml (char-code table overrides) + patch_config.yml + font_plan.json
"""
import os, sys, json, glob

PROJ = r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans"
sys.path.insert(0, os.path.join(PROJ, "tools"))
import jp2simp

V4_MAPS = glob.glob(os.path.join(PROJ, "data", "translation", "patch_map_*.json"))
OUT_MAPS = os.path.join(PROJ, "data", "translation_v5")
FONT_TABLE = os.path.join(PROJ, "data", "font", "research", "ps3_font_table.json")
OUTDIR = os.path.join(PROJ, "data", "font", "research")
PATCHDIR = os.path.join(PROJ, "data", "patch2", "v5-patches")
PPU_HASH = "PPU-556694bcddad07785e1dfde5d68b8905955bb1f9"
TABLE_VA = 0x8045C8
GAME_TITLE = "Shin Sangoku Musou: Eiketsuden"
SERIAL = "BLJM61347"


def main():
    os.makedirs(OUT_MAPS, exist_ok=True)
    os.makedirs(PATCHDIR, exist_ok=True)

    # 1) convert patch maps
    T2 = set()
    ov = set()
    converted_files = 0
    for p in V4_MAPS:
        d = json.load(open(p, encoding="utf-8"))
        for o in d.get("overrides", []):
            src = o.get("text", "")
            o["text"] = jp2simp.convert(src)
            T2.update(o["text"])
            ov.add((d.get("entry"), tuple(o["path"]), o["row"]))
        out = os.path.join(OUT_MAPS, os.path.basename(p))
        json.dump(d, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        converted_files += 1
    print("converted patch maps:", converted_files)

    # 2) untranslated displayed text chars
    U = set()
    for line in open(os.path.join(PROJ, "data", "text", "all_rows.jsonl"), encoding="utf-8"):
        r = json.loads(line)
        key = (r["entry"], tuple(r["path"]), r["row"])
        if key in ov or r["entry"] in (17336, 17636):
            continue
        if r["entry"] == 1 and tuple(r["path"]) == (0, 5):
            continue
        U.update(r.get("clean") or r.get("text") or "")

    t = json.load(open(FONT_TABLE, encoding="utf-8"))
    chars = t["chars"]
    rects = t["rects"]
    slots = []
    for i, c in enumerate(chars[7:]):
        if c:
            slots.append({"table_index": i + 7, "glyph_index": i, "char": c,
                          "rect": [float(x) for x in rects[i]]})
    C = {s["char"]: s for s in slots}

    def printable(c):
        return len(c) == 1 and ord(c) >= 0x20 and c != "\x7f"

    T2 = {c for c in T2 if printable(c)}
    U = {c for c in U if printable(c)}
    target = T2 | U
    new = sorted(c for c in T2 if c not in C)
    free = [s for s in slots if s["char"] not in target]
    free_wide = [s for s in free if round(s["rect"][2]) >= 32 and round(s["rect"][3]) >= 32]
    # prefer kana/rare kanji slots first for repaint
    def pref(s):
        c = s["char"]
        kana = 0 if ("\u3040" <= c <= "\u30ff") else 1
        return (kana, s["glyph_index"])
    free_wide.sort(key=pref)
    if len(free_wide) < len(new):
        raise SystemExit(f"not enough free wide slots: need {len(new)}, have {len(free_wide)}")
    assignments = []
    for c, s in zip(new, free_wide):
        assignments.append({"new_char": c, "old_char": s["char"],
                            "table_index": s["table_index"], "glyph_index": s["glyph_index"],
                            "rect": s["rect"]})
    print(f"target chars: {len(target)} (converted text {len(T2)}, untranslated {len(U)})")
    print(f"new chars: {len(new)}, free wide slots: {len(free_wide)}, assignments: {len(assignments)}")
    missing = [c for c in target if c not in C and c not in {a["new_char"] for a in assignments}]
    print("missing chars:", "".join(missing) if missing else "(none)")
    if missing:
        raise SystemExit(1)

    # 3) patch.yml
    lines = ["Version: 1.2", f"{PPU_HASH}:", '  "Chinese font v5":',
             "    Games:", f'      "{GAME_TITLE}":', f'        "{SERIAL}": [ All ]',
             '    Author: "dynasty-warriors-godseekers-ps3-chinese-translation"',
             '    Notes: "Font expansion: remap unused glyph slots to simplified Chinese chars"',
             "    Patch Version: 1.0", "    Patch:"]
    for a in assignments:
        enc = a["new_char"].encode("utf-8")
        # EBOOT char table stores UTF-8 bytes right-aligned in a big-endian u32
        val = int.from_bytes(enc, "big")
        va = TABLE_VA + a["table_index"] * 4
        lines.append(f"      - [ be32, 0x{va:08X}, 0x{val:08X} ]")
    open(os.path.join(PATCHDIR, f"{SERIAL}_patch.yml"), "w", encoding="utf-8", newline="\n").write("\n".join(lines) + "\n")
    cfg = [f"{PPU_HASH}:", '  "Chinese font v5":', f'    "{GAME_TITLE}":', f'      "{SERIAL}":',
           "        All:", "          Enabled: true", ""]
    open(os.path.join(PATCHDIR, "patch_config.yml"), "w", encoding="utf-8", newline="\n").write("\n".join(cfg))
    print("wrote patch files to", PATCHDIR)

    json.dump({"assignments": assignments, "count": len(assignments),
               "target_count": len(target), "converted_text_chars": sorted(T2),
               "untranslated_chars": sorted(U)},
              open(os.path.join(OUTDIR, "font_plan.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("wrote", os.path.join(OUTDIR, "font_plan.json"))
    print("sample assignments:", [(a["old_char"], a["new_char"]) for a in assignments[:30]])


if __name__ == "__main__":
    main()
