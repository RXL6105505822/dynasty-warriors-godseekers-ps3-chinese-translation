# -*- coding: utf-8 -*-
"""Parse the game's font metadata:
 - PS3: EBOOT.elf char code table (0x7F45C8, 2728x u32 BE) + glyph rect table (0x7F7068, 2721x 16B BE floats)
 - PSV: eboot.bin char code table (0x7E9560, 3221x 4B LE-reversed) + rect table (0x7EC7B4, 3214x 16B LE floats)
Writes JSON metadata and exports glyph crops from the LINKDATA atlas (alpha channel).

Atlas: PS3 LINKDATA entry #7 = 2048x2048 DXT5 (glyph coverage in alpha).
Usage: py -3 tools/research/parse_font_tables.py [--crops]
"""
import os, sys, json, struct, io
from PIL import Image

PROJ = r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans"
OUTDIR = os.path.join(PROJ, "data", "font", "research")
os.makedirs(OUTDIR, exist_ok=True)

PS3_EB = os.path.join(PROJ, "data", "rpcs3-debug", "decrypt", "EBOOT.elf")
PSV_EB = os.path.join(PROJ, "data", "psv", "app", "PCSH10006", "eboot.bin")
PS3_ATLAS_ENTRY = os.path.join(PROJ, "data", "extracted", "00007.bin")


def decode_be(v):
    b = v.to_bytes(4, "big")
    i = 0
    while i < 4 and b[i] == 0:
        i += 1
    try:
        s = b[i:].decode("utf-8")
        return s if len(s) == 1 else None
    except Exception:
        return None


def decode_le_rev(b):
    bb = b[::-1]
    i = 0
    while i < 4 and bb[i] == 0:
        i += 1
    try:
        s = bb[i:].decode("utf-8")
        return s if len(s) == 1 else None
    except Exception:
        return None


def parse_ps3():
    d = open(PS3_EB, "rb").read()
    tab = 0x7F45C8
    n = 2728
    chars = [decode_be(int.from_bytes(d[tab + 4 * i: tab + 4 * i + 4], "big")) for i in range(n)]
    rects = [struct.unpack_from(">4f", d, 0x7F7068 + 16 * i) for i in range(2721)]
    return chars, rects


def parse_psv():
    d = open(PSV_EB, "rb").read()
    tab = 0x7E9560
    n = 3221
    chars = [decode_le_rev(d[tab + 4 * i: tab + 4 * i + 4]) for i in range(n)]
    rects = [struct.unpack_from("<4f", d, 0x7EC7B4 + 16 * i) for i in range(3214)]
    return chars, rects


def dds_header(w, h, fourcc):
    hdr = bytearray(b"DDS ")
    hdr += struct.pack("<I", 124) + struct.pack("<I", 0x00081007) + struct.pack("<I", h) + struct.pack("<I", w)
    hdr += struct.pack("<I", 0) + struct.pack("<I", 0) + struct.pack("<I", 1) + b"\x00" * 44
    hdr += struct.pack("<I", 32) + struct.pack("<I", 4) + fourcc
    hdr += struct.pack("<I", 0) + struct.pack("<I", 0) * 4
    hdr += struct.pack("<I", 0x1000) + b"\x00" * 16
    return bytes(hdr)


def load_ps3_atlas():
    d = open(PS3_ATLAS_ENTRY, "rb").read()
    assert d[:4] == b"G1TG"
    ver, fs, tbl, cnt, sysu, unk = struct.unpack_from(">IIIIII", d, 4)
    off = struct.unpack_from(">I", d, tbl)[0]
    tp = tbl + off
    pi, tt, pd, *_ = d[tp:tp + 8]
    w = 1 << (pd & 0xF)
    h = 1 << (pd >> 4)
    hs = 8
    if d[tp + 7] > 0:
        es = struct.unpack_from(">I", d, tp + 8)[0]
        hs = 8 + max(es, 4)
    blob = d[tp + hs: tp + hs + w * h]
    im = Image.open(io.BytesIO(dds_header(w, h, b"DXT5") + blob)).convert("RGBA")
    return im


def main():
    crops = "--crops" in sys.argv
    chars3, rects3 = parse_ps3()
    chars_v, rects_v = parse_psv()
    json.dump({"chars": chars3, "rects": rects3}, open(os.path.join(OUTDIR, "ps3_font_table.json"), "w", encoding="utf-8"), ensure_ascii=False)
    json.dump({"chars": chars_v, "rects": rects_v}, open(os.path.join(OUTDIR, "psv_font_table.json"), "w", encoding="utf-8"), ensure_ascii=False)
    print("PS3 chars", len(chars3), "glyphs", len(rects3), "unique", len(set(c for c in chars3 if c)))
    print("PSV chars", len(chars_v), "glyphs", len(rects_v), "unique", len(set(c for c in chars_v if c)))
    if crops:
        im = load_ps3_atlas()
        a = im.getchannel("A")
        out = os.path.join(OUTDIR, "atlas-crops")
        os.makedirs(out, exist_ok=True)
        for ch in ["A", "H", "漢", "潮", "無", "双"]:
            if ch not in chars3:
                continue
            i = chars3.index(ch)
            if i < 7:
                continue
            u, v, w, h = [int(round(x)) for x in rects3[i - 7]]
            a.crop((u, v, u + w, v + h)).resize((w * 8, h * 8), Image.NEAREST).save(os.path.join(out, f"ps3_{ch}.png"))
        print("crops ->", out)


if __name__ == "__main__":
    main()
