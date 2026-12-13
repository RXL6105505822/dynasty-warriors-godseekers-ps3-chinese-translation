# -*- coding: utf-8 -*-
"""Scan all PS3 G1T textures, rank 'glyph atlas' candidates by heuristics, save top PNGs."""
import os, sys, struct, io
import numpy as np
from PIL import Image

PROJ = r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans"
sys.path.insert(0, os.path.join(PROJ, "tools"))
import find_font

EXTRACT = os.path.join(PROJ, "data", "extracted")
OUT = os.path.join(PROJ, "data", "font", "research", "glyph-candidates")
os.makedirs(OUT, exist_ok=True)


def dds_header(w, h, fourcc=None, rgba=False):
    hdr = bytearray(b"DDS ")
    hdr += struct.pack("<I", 124)
    hdr += struct.pack("<I", 0x00081007)
    hdr += struct.pack("<I", h)
    hdr += struct.pack("<I", w)
    hdr += struct.pack("<I", 0)
    hdr += struct.pack("<I", 0)
    hdr += struct.pack("<I", 1)
    hdr += b"\x00" * 44
    hdr += struct.pack("<I", 32)
    if rgba:
        hdr += struct.pack("<I", 0x41)
        hdr += b"\x00\x00\x00\x00"
        hdr += struct.pack("<I", 32)
        hdr += struct.pack("<I", 0x000000FF)
        hdr += struct.pack("<I", 0x0000FF00)
        hdr += struct.pack("<I", 0x00FF0000)
        hdr += struct.pack("<I", 0xFF000000)
    else:
        hdr += struct.pack("<I", 0x4)
        hdr += fourcc
        hdr += struct.pack("<I", 0)
        hdr += struct.pack("<I", 0) * 4
    hdr += struct.pack("<I", 0x1000)
    hdr += b"\x00" * 16
    return bytes(hdr)


def analyze(entry, tex, data):
    fmt = tex["fmt"]
    w, h = tex["width"], tex["height"]
    off = tex["data_offset"]
    if "DXT1" in fmt:
        size = w * h // 2
        hdr = dds_header(w, h, b"DXT1")
    elif "DXT5" in fmt:
        size = w * h
        hdr = dds_header(w, h, b"DXT5")
    elif "RGBA8" in fmt:
        size = w * h * 4
        hdr = dds_header(w, h, rgba=True)
    else:
        return None
    blob = data[off:off + size]
    if len(blob) < size:
        return None
    try:
        im = Image.open(io.BytesIO(hdr + blob)).convert("RGBA")
    except Exception:
        return None
    a = np.asarray(im, dtype=np.uint8)
    rgb = a[:, :, :3].astype(np.float32)
    alpha = a[:, :, 3].astype(np.float32)
    if alpha.min() < 250 or alpha.max() < 250:
        fg = alpha > 128
        fgmask = fg
    else:
        lum = rgb.mean(axis=2)
        fgmask = lum > 128
    n = w * h
    fg_frac = fgmask.mean()
    if not (0.01 <= fg_frac <= 0.6):
        return None
    fgpix = rgb[fgmask]
    if len(fgpix) < 10:
        return None
    sat = (fgpix.max(axis=1) - fgpix.min(axis=1)).mean()
    if sat > 24:
        return None
    # foreground brightness (glyphs usually bright on dark/transparent)
    bright = fgpix.mean()
    # edge density of fg mask
    if w > 2 and h > 2:
        gx = np.abs(np.diff(fgmask.astype(np.int8), axis=1)).mean()
        gy = np.abs(np.diff(fgmask.astype(np.int8), axis=0)).mean()
        edge = (gx + gy) / 2
    else:
        edge = 0
    score = 0.0
    score += (1.0 - min(sat / 24.0, 1.0)) * 40
    score += min(edge / 0.2, 1.0) * 30
    score += (bright / 255.0) * 20
    score += (1.0 - abs(fg_frac - 0.25) / 0.6) * 10
    return {"entry": entry, "tex": tex["index"], "fmt": fmt, "w": w, "h": h,
            "fg": float(fg_frac), "sat": float(sat), "bright": float(bright),
            "edge": float(edge), "score": float(score), "png": None}


def main():
    files = sorted(f for f in os.listdir(EXTRACT) if f.endswith(".bin"))
    cands = []
    for fi, fn in enumerate(files):
        data = open(os.path.join(EXTRACT, fn), "rb").read()
        entry = int(fn.split(".")[0])
        for g in find_font.find_g1t_group(data):
            for tex in g["textures"]:
                r = analyze(entry, tex, data)
                if r:
                    r["_gpos"] = g["pos"]
                    cands.append(r)
        if fi % 2000 == 0:
            print("scanned", fi, "cands", len(cands), flush=True)
    cands.sort(key=lambda r: -r["score"])
    print("total candidates:", len(cands))
    for i, r in enumerate(cands[:60]):
        # re-export PNG
        data = open(os.path.join(EXTRACT, f"{r['entry']:05d}.bin"), "rb").read()
        for g in find_font.find_g1t_group(data):
            if g["pos"] != r["_gpos"]:
                continue
            tex = g["textures"][r["tex"]]
            fmt, w, h = tex["fmt"], tex["width"], tex["height"]
            off = tex["data_offset"]
            if "DXT1" in fmt:
                hdr, size = dds_header(w, h, b"DXT1"), w * h // 2
            elif "DXT5" in fmt:
                hdr, size = dds_header(w, h, b"DXT5"), w * h
            else:
                hdr, size = dds_header(w, h, rgba=True), w * h * 4
            im = Image.open(io.BytesIO(hdr + data[off:off + size])).convert("RGBA")
            p = os.path.join(OUT, f"{i:03d}_e{r['entry']:05d}_t{r['tex']}_{fmt.split('/')[0]}_{w}x{h}.png")
            im.save(p)
            r["png"] = p
        print(i, r["entry"], "t", r["tex"], r["fmt"], f"{r['w']}x{r['h']}",
              "fg=%.2f sat=%.0f bright=%.0f edge=%.2f score=%.0f"
              % (r["fg"], r["sat"], r["bright"], r["edge"], r["score"]))


if __name__ == "__main__":
    main()
