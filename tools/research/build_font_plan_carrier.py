# -*- coding: utf-8 -*-
"""Carrier-slot font plan (robust, no char-table patch):

The engine's original character table stays untouched. Instead:
  - every Simplified char the game font does not have (NEW char) is assigned an unused
    "carrier" slot whose original character never appears in any remaining text;
  - the carrier slot's glyph is repainted with the Simplified char's glyph;
  - the translated text is encoded by replacing each NEW char with its carrier char.

This is the same mechanism v4 used for borrowed words, but now with full control over which
unused slot each char uses.

Outputs: data/translation_v5c/patch_map_*.json, data/font/research/font_plan_carrier.json,
         data/font/research/atlas_carrier.bin
"""
import os, sys, json, glob
from PIL import Image, ImageDraw, ImageFont

PROJ = r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans"
sys.path.insert(0, os.path.join(PROJ, "tools"))
import font_build as fb
import jp2simp

V4_MAPS = glob.glob(os.path.join(PROJ, "data", "translation", "patch_map_*.json"))
OUT_MAPS = os.path.join(PROJ, "data", "translation_v5c")
FONT_TABLE = os.path.join(PROJ, "data", "font", "research", "ps3_font_table.json")
OUTDIR = os.path.join(PROJ, "data", "font", "research")
FONT_PATH = r"C:\Windows\Fonts\NotoSansSC-VF.ttf"
FONT_SIZE = 30


def printable(c):
    return len(c) == 1 and ord(c) >= 0x20 and c != "\x7f"


def render_glyph(ch, font, cell=32):
    img = Image.new("L", (cell * 2, cell * 2), 0)
    dr = ImageDraw.Draw(img)
    dr.text((cell // 2, cell // 2), ch, fill=255, font=font, anchor="mm")
    bbox = img.getbbox()
    if bbox is None:
        return Image.new("L", (cell, cell), 0)
    glyph = img.crop(bbox)
    out = Image.new("L", (cell, cell), 0)
    out.paste(glyph, (max(0, (cell - glyph.width) // 2), max(0, (cell - glyph.height) // 2)))
    return out


def main():
    os.makedirs(OUT_MAPS, exist_ok=True)
    # extra translations for UI labels v4 left untranslated (entry1 path (0,4), field 0)
    EXTRA4 = {
        0: "是", 1: "否",
        9: "存档1", 10: "存档2", 11: "存档3",
        16: "开", 17: "关",
        20: "有", 21: "无",
        29: "全部",
        34: "PS Vita TV模式",
        45: "声音测试",
        46: "随机",
        50: "的",
        64: "道具", 65: "技能", 68: "蓄力",
        85: "旁白",
        92: "全部",
        109: "回合", 110: "伤害",
        115: "道具",
        118: "完成回合",
        146: "世界地图",
        150: "剧情剧本",
        426: "全部",
        657: "读取此存档",
        658: "保存到此存档位",
        662: "没有存档数据",
        918: "风暴突袭", 919: "可变反击", 921: "跳跃",
        958: "风暴突袭", 959: "可变反击",
        961: "动作", 962: "系统",
        1295: "结局",
    }
    entry1_path = os.path.abspath(os.path.join(PROJ, "data", "translation", "patch_map_entry1_entry1.json"))
    # 1) convert translated texts, collect charsets
    T2 = set()
    ov = set()
    converted = {}
    for p in V4_MAPS:
        d = json.load(open(p, encoding="utf-8"))
        if os.path.abspath(p) == entry1_path:
            have = {(tuple(o["path"]), o["row"], o["field"]) for o in d["overrides"]}
            for row, txt in EXTRA4.items():
                if (tuple([0, 4]), row, 0) not in have:
                    d["overrides"].append({"path": [0, 4], "row": row, "field": 0, "text": txt})
        for o in d.get("overrides", []):
            # system/online messages (entry1 path 0,0) are drawn with the large system font,
            # whose atlas we cannot repaint yet -> keep v4 borrowed-char text (all original glyphs)
            if d.get("entry") == 1 and tuple(o["path"]) == (0, 0):
                T2.update(o.get("text", ""))
            else:
                conv = jp2simp.convert(o.get("text", ""))
                o["text"] = conv
                T2.update(conv)
            ov.add((d.get("entry"), tuple(o["path"]), o["row"]))
        converted[p] = d

    Ueff = set()
    Ufull = set()
    for line in open(os.path.join(PROJ, "data", "text", "all_rows.jsonl"), encoding="utf-8"):
        r = json.loads(line)
        key = (r["entry"], tuple(r["path"]), r["row"])
        if key in ov:
            continue
        txt = r.get("clean") or r.get("text") or ""
        Ufull.update(txt)
        if r["entry"] in (17336, 17636):
            continue
        if r["entry"] == 1 and tuple(r["path"]) == (0, 5):
            continue
        Ueff.update(txt)
    T2 = {c for c in T2 if printable(c)}
    Ueff = {c for c in Ueff if printable(c)}
    Ufull = {c for c in Ufull if printable(c)}

    t = json.load(open(FONT_TABLE, encoding="utf-8"))
    chars = t["chars"][7:]
    rects = t["rects"]
    slots = []
    for i, c in enumerate(chars):
        if c:
            slots.append({"glyph_index": i, "char": c,
                          "rect": [float(x) for x in rects[i]]})
    C = {s["char"]: s for s in slots}
    target = T2 | Ueff
    new = sorted(c for c in T2 if c not in C)
    protect = Ufull | (target & set(C))
    free = [s for s in slots if s["char"] not in protect
            and round(s["rect"][2]) >= 32 and round(s["rect"][3]) >= 32]
    # prefer kana slots (unused kana) then rare kanji
    def pref(s):
        c = s["char"]
        kana = 0 if ("\u3040" <= c <= "\u30ff") else 1
        return (kana, s["glyph_index"])
    free.sort(key=pref)
    print(f"translated chars {len(T2)}, untranslated(eff) {len(Ueff)}, untranslated(all) {len(Ufull)}")
    print(f"new chars {len(new)}, wide free carriers {len(free)}")
    if len(free) < len(new):
        raise SystemExit("not enough carriers")
    assign = {}
    for ch, s in zip(new, free):
        assign[ch] = s
    print("carriers used:", len(assign))
    print("sample:", [(c, assign[c]["char"]) for c in new[:20]])

    # 2) encode converted texts with carrier chars
    for p, d in converted.items():
        for o in d["overrides"]:
            o["text"] = "".join(assign[c]["char"] if c in assign else c for c in o["text"])
        json.dump(d, open(os.path.join(OUT_MAPS, os.path.basename(p)), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
    print("wrote encoded maps to", OUT_MAPS)

    # 3) paint carrier slots + repaint existing CJK, pixel-aligned to the DXT5 block grid
    d, data_off, w, h = fb.load_atlas_bytes()
    blob = d[data_off:data_off + w * h]
    font = ImageFont.truetype(FONT_PATH, FONT_SIZE)
    try:
        font.set_variation_by_name("Medium")
    except Exception:
        pass
    items = []
    for ch in new:
        s = assign[ch]
        u, v, rw, rh = [int(round(x)) for x in s["rect"]]
        img = render_glyph(ch, font).resize((rw, rh), Image.LANCZOS)
        items.append((u, v, img))

    # repaint CJK characters that already exist in the font, so all translated CJK
    # uses the same font family (Noto Sans SC) instead of mixing original glyphs + Noto
    def is_cjk(c):
        o = ord(c)
        return 0x3400 <= o <= 0x9FFF or 0xF900 <= o <= 0xFAFF or 0x20000 <= o <= 0x2FFFF

    repainted = 0
    for ch in sorted(T2):
        s = C.get(ch)
        if s is None or not is_cjk(ch):
            continue
        u, v, rw, rh = [int(round(x)) for x in s["rect"]]
        img = render_glyph(ch, font).resize((rw, rh), Image.LANCZOS)
        items.append((u, v, img))
        repainted += 1
    blob = fb.paint_glyphs(blob, w, h, items)
    print("repainted existing CJK glyphs:", repainted, "total painted:", len(items))
    im2 = fb.decode_atlas(blob, w, h)
    # verification montage
    cols, cell = 20, 48
    rows = (len(new) + cols - 1) // cols
    sheet = Image.new("L", (cols * cell, rows * cell), 0)
    alpha = im2.getchannel("A")
    for i, ch in enumerate(new):
        s = assign[ch]
        u, v, rw, rh = [int(round(x)) for x in s["rect"]]
        crop = alpha.crop((u, v, u + rw, v + rh)).resize((cell - 6, cell - 6), Image.LANCZOS)
        sheet.paste(crop, ((i % cols) * cell + 3, (i // cols) * cell + 3))
    p = os.path.join(OUTDIR, "atlas_carrier_montage.png")
    sheet.save(p)
    payload = bytes(d[:data_off]) + blob + bytes(d[data_off + w * h:])
    out = os.path.join(OUTDIR, "atlas_carrier.bin")
    open(out, "wb").write(payload)
    print("atlas saved:", out, os.path.getsize(out))
    print("montage:", p)

    json.dump({"assignments": [{"new_char": ch, "carrier": assign[ch]["char"],
                                "glyph_index": assign[ch]["glyph_index"],
                                "rect": assign[ch]["rect"]} for ch in new],
               "new_count": len(new), "protect_count": len(protect)},
              open(os.path.join(OUTDIR, "font_plan_carrier.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("plan saved")


if __name__ == "__main__":
    main()
