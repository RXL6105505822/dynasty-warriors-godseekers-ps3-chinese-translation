# -*- coding: utf-8 -*-
"""Pass 2: rank PS3 G1T textures by glyph-atlas heuristics (periodicity/grid + monochrome)."""
import os, sys, struct, io
import numpy as np
from PIL import Image

PROJ = r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans"
sys.path.insert(0, os.path.join(PROJ, "tools"))
import find_font

EXTRACT = os.path.join(PROJ, "data", "extracted")
OUT = os.path.join(PROJ, "data", "font", "research", "glyph-candidates2")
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


def periodicity(profile, min_period=8, max_period=96):
    p = profile.astype(np.float32)
    p = p - p.mean()
    n = len(p)
    if n < 64:
        return 0.0
    spec = np.abs(np.fft.rfft(p)) / (n ** 0.5)
    freqs = np.fft.rfftfreq(n)
    periods = 1.0 / np.maximum(freqs, 1e-9)
    mask = (periods >= min_period) & (periods <= max_period) & (freqs > 0)
    if not mask.any():
        return 0.0
    peak = spec[mask].max()
    mean = spec[1:].mean()
    return float(peak / (mean + 1e-6))


def get_fg(im):
    a = np.asarray(im, dtype=np.uint8)
    rgb = a[:, :, :3].astype(np.float32)
    alpha = a[:, :, 3].astype(np.float32)
    if alpha.min() < 250:
        return alpha > 128, rgb
    lum = rgb.mean(axis=2)
    return lum > 128, rgb


def main():
    files = sorted(f for f in os.listdir(EXTRACT) if f.endswith(".bin"))
    cands = []
    for fi, fn in enumerate(files):
        data = open(os.path.join(EXTRACT, fn), "rb").read()
        entry = int(fn.split(".")[0])
        for g in find_font.find_g1t_group(data):
            for tex in g["textures"]:
                fmt = tex["fmt"]
                w, h = tex["width"], tex["height"]
                if w < 128 or h < 128:
                    continue
                off = tex["data_offset"]
                if "DXT1" in fmt:
                    hdr, size = dds_header(w, h, b"DXT1"), w * h // 2
                elif "DXT5" in fmt:
                    hdr, size = dds_header(w, h, b"DXT5"), w * h
                elif "RGBA8" in fmt:
                    hdr, size = dds_header(w, h, rgba=True), w * h * 4
                else:
                    continue
                blob = data[off:off + size]
                if len(blob) < size:
                    continue
                try:
                    im = Image.open(io.BytesIO(hdr + blob)).convert("RGBA")
                except Exception:
                    continue
                fg, rgb = get_fg(im)
                fg_frac = fg.mean()
                if not (0.03 <= fg_frac <= 0.55):
                    continue
                fgpix = rgb[fg]
                if len(fgpix) < 50:
                    continue
                sat = (fgpix.max(axis=1) - fgpix.min(axis=1)).mean()
                if sat > 16:
                    continue
                px = periodicity(fg.sum(axis=0))
                py = periodicity(fg.sum(axis=1))
                score = min(px, py) * 10 + min((px + py) / 2, 30)
                cands.append({"entry": entry, "tex": tex["index"], "fmt": fmt, "w": w, "h": h,
                              "fg": float(fg_frac), "sat": float(sat), "px": px, "py": py,
                              "score": score, "gpos": g["pos"]})
        if fi % 2000 == 0:
            print("scanned", fi, "cands", len(cands), flush=True)
    cands.sort(key=lambda r: -r["score"])
    print("total", len(cands))
    for i, r in enumerate(cands[:40]):
        data = open(os.path.join(EXTRACT, f"{r['entry']:05d}.bin"), "rb").read()
        for g in find_font.find_g1t_group(data):
            if g["pos"] != r["gpos"]:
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
        print(i, r["entry"], "t", r["tex"], r["fmt"], f"{r['w']}x{r['h']}",
              "fg=%.2f sat=%.0f px=%.1f py=%.1f score=%.1f"
              % (r["fg"], r["sat"], r["px"], r["py"], r["score"]))


if __name__ == "__main__":
    main()
