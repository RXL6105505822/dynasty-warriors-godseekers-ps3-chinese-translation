# -*- coding: utf-8 -*-
"""Font atlas tooling: repaint glyph slots in PS3 LINKDATA #7 (2048x2048 DXT5, glyphs in alpha channel).

Strategy: only rewrite the DXT5 alpha blocks (first 8 bytes of each 16-byte block), keep RGB blocks intact.

Usage examples:
  py -3 tools/font_build.py --test-crop 設
  py -3 tools/font_build.py --replace 設:设 --font C:/Windows/Fonts/msyh.ttc --out data/font/research/atlas_test.bin
"""
import os, sys, struct, io, json
from PIL import Image, ImageFont, ImageDraw

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

ENTRY7 = os.path.join(PROJ, "data", "extracted", "00007.bin")
FONT_TABLE = os.path.join(PROJ, "data", "font", "research", "ps3_font_table.json")
OUTDIR = os.path.join(PROJ, "data", "font", "research")


def dds_header(w, h, fourcc):
    hdr = bytearray(b"DDS ")
    hdr += struct.pack("<I", 124) + struct.pack("<I", 0x00081007) + struct.pack("<I", h) + struct.pack("<I", w)
    hdr += struct.pack("<I", 0) + struct.pack("<I", 0) + struct.pack("<I", 1) + b"\x00" * 44
    hdr += struct.pack("<I", 32) + struct.pack("<I", 4) + fourcc
    hdr += struct.pack("<I", 0) + struct.pack("<I", 0) * 4
    hdr += struct.pack("<I", 0x1000) + b"\x00" * 16
    return bytes(hdr)


def load_atlas_bytes():
    d = open(ENTRY7, "rb").read()
    assert d[:4] == b"G1TG"
    ver, fs, tbl, cnt, sysu, unk = struct.unpack_from(">IIIIII", d, 4)
    off = struct.unpack_from(">I", d, tbl)[0]
    tp = tbl + off
    pi, tt, pd, *_ = d[tp:tp + 8]
    w = 1 << (pd & 0xF)
    h = 1 << (pd >> 4)
    extra = d[tp + 7]
    hs = 8
    if extra > 0:
        es = struct.unpack_from(">I", d, tp + 8)[0]
        hs = 8 + max(es, 4)
    data_off = tp + hs
    return d, data_off, w, h


def decode_atlas(blob, w, h):
    im = Image.open(io.BytesIO(dds_header(w, h, b"DXT5") + blob)).convert("RGBA")
    return im


def snapshot_rect(im, u, v, w, h, path, scale=8):
    crop = im.crop((u, v, u + w, v + h))
    crop.resize((w * scale, h * scale), Image.NEAREST).save(path)
    return crop


# ---------- DXT5 alpha encoding ----------
def encode_alpha_block(vals):
    """vals: 16 alpha values (row-major 4x4). Returns 8 bytes DXT5 alpha block."""
    a = list(vals)
    lo, hi = min(a), max(a)
    if hi == lo:
        # constant: a0=hi, a1=0 (a0>a1), all indices 0 -> value a0
        block = bytes([hi, 0]) + b"\x00" * 6
        return block
    # endpoints: a0=hi, a1=lo (a0 > a1 -> 6 interpolated levels)
    table = [hi, lo] + [int(round(((7 - i) * hi + i * lo) / 7.0)) for i in range(1, 7)]
    idx = []
    for v in a:
        best = min(range(8), key=lambda i: abs(table[i] - v))
        idx.append(best)
    bits = 0
    for i, v in enumerate(idx):
        bits |= (v & 7) << (3 * i)
    return bytes([hi, lo]) + bits.to_bytes(6, "little")


def to_dxt5_blocks(rgba, w, h):
    """Encode full RGBA to DXT5 bytes (only used for verification)."""
    out = bytearray()
    for by in range(0, h, 4):
        for bx in range(0, w, 4):
            # alpha block
            vals = []
            for y in range(4):
                for x in range(4):
                    vals.append(rgba[by + y][bx + x][3])
            out += encode_alpha_block(vals)
            # color block: constant white (0xFFFF,0xFFFF, indices 0)
            out += b"\xff\xff\xff\xff\x00\x00\x00\x00"
    return bytes(out)


def paint_glyphs(blob, w, h, items):
    """Paint many glyph rects at exact pixel positions, then re-encode only the affected
    DXT5 alpha blocks (RGB blocks untouched). items: [(u, v, L-mode image)].

    This is pixel-aligned with the DXT5 4x4 block grid; pixels outside each glyph rect keep
    their current atlas content, so neighbouring glyphs are not damaged.
    """
    im = decode_atlas(blob, w, h)
    alpha = im.getchannel("A").copy()
    bw = w // 4
    touched = set()
    for u, v, img in items:
        alpha.paste(img, (u, v))
        x0 = (u // 4) * 4
        y0 = (v // 4) * 4
        x1 = ((u + img.width + 3) // 4) * 4
        y1 = ((v + img.height + 3) // 4) * 4
        for by in range(y0, y1, 4):
            for bx in range(x0, x1, 4):
                touched.add((by // 4) * bw + (bx // 4))
    b = bytearray(blob)
    for bi in touched:
        bx = (bi % bw) * 4
        by = (bi // bw) * 4
        vals = []
        for y in range(4):
            for x in range(4):
                vals.append(alpha.getpixel((bx + x, by + y)))
        b[bi * 16:bi * 16 + 8] = encode_alpha_block(vals)
    return bytes(b)


def write_alpha_region(blob, w, h, u, v, rw, rh, alpha_img, white_rgb=False):
    """Update DXT5 alpha blocks of region [u,u+rw)x[v,v+rh) in the raw DXT5 blob."""
    b = bytearray(blob)
    for by in range(v, v + rh, 4):
        for bx in range(u, u + rw, 4):
            vals = []
            for y in range(4):
                for x in range(4):
                    px = min(bx + x, u + rw - 1) - u
                    py = min(by + y, v + rh - 1) - v
                    vals.append(alpha_img.getpixel((px, py)))
            block_index = (by // 4) * (w // 4) + (bx // 4)
            off = block_index * 16
            b[off:off + 8] = encode_alpha_block(vals)
            if white_rgb:
                b[off + 8:off + 16] = b"\xff\xff\xff\xff\x00\x00\x00\x00"
    return bytes(b)


def render_glyph(ch, font_path, size=32, cell=32):
    """Render one char into a cell x cell alpha image, centered like the game's font."""
    font = ImageFont.truetype(font_path, size)
    img = Image.new("L", (cell * 2, cell * 2), 0)
    dr = ImageDraw.Draw(img)
    dr.text((cell // 2, cell // 2), ch, fill=255, font=font, anchor="mm")
    bbox = img.getbbox()
    if bbox is None:
        return Image.new("L", (cell, cell), 0)
    glyph = img.crop(bbox)
    out = Image.new("L", (cell, cell), 0)
    # center horizontally, baseline-ish vertically: center bbox in cell
    gx = (cell - glyph.width) // 2
    gy = (cell - glyph.height) // 2
    out.paste(glyph, (gx, gy))
    return out


def main():
    d, data_off, w, h = load_atlas_bytes()
    blob = d[data_off:data_off + w * h]
    print("atlas", w, h, "blob", len(blob))
    tables = json.load(open(FONT_TABLE, encoding="utf-8"))
    chars = tables["chars"]
    rects = tables["rects"]
    idxmap = {c: i for i, c in enumerate(chars)}
    im = decode_atlas(blob, w, h)
    os.makedirs(OUTDIR, exist_ok=True)

    if "--test-crop" in sys.argv:
        ch = sys.argv[sys.argv.index("--test-crop") + 1]
        i = idxmap[ch]
        u, v, rw, rh = [int(round(x)) for x in rects[i - 7]]
        snapshot_rect(im, u, v, rw, rh, os.path.join(OUTDIR, f"orig_{ch}.png"))
        print("saved", os.path.join(OUTDIR, f"orig_{ch}.png"), (u, v, rw, rh))
        return

    if "--replace" in sys.argv:
        pair = sys.argv[sys.argv.index("--replace") + 1]
        src, dst = pair.split(":")
        font_path = None
        if "--font" in sys.argv:
            font_path = sys.argv[sys.argv.index("--font") + 1]
        font_path = font_path or r"C:\Windows\Fonts\msyh.ttc"
        i = idxmap[src]
        u, v, rw, rh = [int(round(x)) for x in rects[i - 7]]
        alpha = render_glyph(dst, font_path, size=32, cell=32)
        alpha = alpha.resize((rw, rh), Image.LANCZOS)
        # update alpha blocks in blob
        new_blob = write_alpha_region(blob, w, h, u, v, rw, rh, alpha)
        # verify by decoding
        im2 = decode_atlas(new_blob, w, h)
        snapshot_rect(im2, u, v, rw, rh, os.path.join(OUTDIR, f"new_{src}_{dst}.png"))
        print("wrote alpha region at", (u, v, rw, rh), "->", os.path.join(OUTDIR, f"new_{src}_{dst}.png"))
        out = os.path.join(OUTDIR, "atlas_patched.bin")
        open(out, "wb").write(bytes(d[:data_off]) + new_blob + bytes(d[data_off + w * h:]))
        print("saved patched entry payload:", out, os.path.getsize(out))
        return

    print("no action; use --test-crop <char> or --replace <src>:<dst> [--font path]")


if __name__ == "__main__":
    main()
