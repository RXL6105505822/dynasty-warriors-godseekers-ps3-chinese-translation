# -*- coding: utf-8 -*-
"""Export candidate G1T textures as DDS/PNG for visual inspection (read-only)."""
import os, sys, struct, json
from PIL import Image

PROJ = r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans"
sys.path.insert(0, os.path.join(PROJ, "tools"))
import find_font

OUT = os.path.join(PROJ, "data", "font", "texture-candidates")
os.makedirs(OUT, exist_ok=True)
EXTRACT = os.path.join(PROJ, "data", "extracted")


def dds_header(w, h, fourcc=None, rgba=False):
    flags = 0x00081007  # CAPS|HEIGHT|WIDTH|PIXELFORMAT
    hdr = bytearray()
    hdr += b"DDS "
    hdr += struct.pack("<I", 124)
    hdr += struct.pack("<I", flags)
    hdr += struct.pack("<I", h)
    hdr += struct.pack("<I", w)
    hdr += struct.pack("<I", 0)   # pitch/linear size
    hdr += struct.pack("<I", 0)   # depth
    hdr += struct.pack("<I", 1)   # mipmaps
    hdr += b"\x00" * 44
    # pixel format
    hdr += struct.pack("<I", 32)
    if rgba:
        hdr += struct.pack("<I", 0x41)  # RGB|ALPHAPIXELS
        hdr += b"\x00\x00\x00\x00"
        hdr += struct.pack("<I", 32)
        hdr += struct.pack("<I", 0x000000ff)
        hdr += struct.pack("<I", 0x0000ff00)
        hdr += struct.pack("<I", 0x00ff0000)
        hdr += struct.pack("<I", 0xff000000)
    else:
        hdr += struct.pack("<I", 0x4)  # FOURCC
        hdr += fourcc
        hdr += struct.pack("<I", 0)
        hdr += struct.pack("<I", 0) * 4
    hdr += struct.pack("<I", 0x1000)  # caps TEXTURE
    hdr += b"\x00" * 16
    assert len(hdr) == 128, len(hdr)
    return bytes(hdr)


def textures_of(entry):
    data = open(os.path.join(EXTRACT, f"{entry:05d}.bin"), "rb").read()
    groups = find_font.find_g1t_group(data)
    return data, groups


def export(entry, tex_index_filter=None, tag=""):
    data, groups = textures_of(entry)
    n = 0
    for g in groups:
        for t in g["textures"]:
            if tex_index_filter is not None and t["index"] not in tex_index_filter:
                continue
            fmt = t["fmt"]
            w, h = t["width"], t["height"]
            off = t["data_offset"]
            if "DXT1" in fmt:
                fourcc = b"DXT1"
                size = w * h // 2
                hdr = dds_header(w, h, fourcc)
            elif "DXT5" in fmt:
                fourcc = b"DXT5"
                size = w * h
                hdr = dds_header(w, h, fourcc)
            elif "RGBA8" in fmt:
                size = w * h * 4
                hdr = dds_header(w, h, rgba=True)
            else:
                print("skip fmt", fmt)
                continue
            blob = data[off:off + size]
            if len(blob) < size:
                print("short data", entry, t["index"], len(blob), size)
                continue
            dds_path = os.path.join(OUT, f"e{entry:05d}_t{t['index']}_{fmt.split('/')[0]}_{w}x{h}.dds")
            with open(dds_path, "wb") as f:
                f.write(hdr + blob)
            try:
                im = Image.open(dds_path)
                im.load()
                if im.mode not in ("RGBA", "RGB"):
                    im = im.convert("RGBA")
                png = dds_path[:-4] + ".png"
                im.save(png)
                print("saved", png, im.size, im.mode)
                n += 1
            except Exception as ex:
                print("decode fail", dds_path, ex)
    return n


if __name__ == "__main__":
    targets = json.loads(os.environ.get("FONT_TEX_TARGETS", "[[7, null], [19936, null], [19935, null], [15500, null], [15533, null], [15549, null], [16390, null], [223, null]]"))
    for entry, idx in targets:
        print("=== entry", entry, "===")
        export(entry, set(idx) if idx else None)
