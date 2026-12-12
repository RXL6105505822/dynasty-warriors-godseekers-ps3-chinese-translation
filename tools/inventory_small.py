# -*- coding: utf-8 -*-
"""Robust text inventory over small entries (default < 1 MiB): find LX blocks in
raw/unwrapped/inflated data and count Japanese characters inside them.

Works because all dialogue text is stored in 'LX' blocks (magic 4C 58 00 13), which can be:
  - raw inside a count+table container (#21368)
  - the payload of a wrapper entry
  - the inflated payload of a wrapper entry whose payload is chunked-zlib compressed
Output: data/analysis/text_inventory_small.json
"""
import glob, json, os, re, struct, sys

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXTRACTED = os.path.join(PROJECT, "data", "extracted")
OUT = os.path.join(PROJECT, "data", "analysis", "text_inventory_small.json")
sys.path.insert(0, os.path.join(PROJECT, "tools"))
import ktgl

LX = b"LX\x00\x13"
JA = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff\uff00-\uffef]")
RUN = re.compile(rb'(?:[\xe3-\xe9][\x80-\xbf]{2})+')


def count_text(buf):
    chars = 0
    for m in RUN.finditer(buf):
        s = m.group().decode("utf-8", "ignore")
        chars += len(JA.findall(s))
    return chars


def layer_buffers(d):
    """Return the list of buffers to use for text search (no duplicate layers)."""
    if len(d) >= 12:
        a, b, c = struct.unpack_from(">III", d, 0)
        if a == 1 and b == 0x0C and c == len(d) - 12:
            payload = d[12:]
            cs, n, total = struct.unpack_from(">III", payload, 0) if len(payload) >= 12 else (0, 0, 0)
            if cs >= 0x1000 and cs & (cs - 1) == 0 and 0 < n <= 4096 and 0x100 <= total <= (1 << 30):
                try:
                    return [ktgl.decompress_chunked_zlib(payload, None)]
                except Exception:
                    return [payload]
            return [payload]
    return [d]


def lx_blocks(buf):
    """Yield each LX block region (magic .. magic+size)."""
    i = 0
    n = len(buf)
    while i < n:
        j = buf.find(LX, i)
        if j < 0 or j + 6 > n:
            return
        size = struct.unpack_from(">H", buf, j + 4)[0]
        if size < 0x40 or j + size > n:
            i = j + 1
            continue
        yield buf[j:j + size]
        i = j + size


def main():
    manifest = json.load(open(os.path.join(EXTRACTED, "manifest.json"), encoding="utf-8"))
    rows = []
    total = 0
    for ent in manifest:
        size = ent["size"]
        if size == 0 or size > (1 << 20):
            continue
        idx = ent["index"]
        d = open(os.path.join(EXTRACTED, f"{idx:05d}.bin"), "rb").read()
        bufs = layer_buffers(d)
        chars = 0
        nblocks = 0
        for buf in bufs:
            for blk in lx_blocks(buf):
                nblocks += 1
                chars += count_text(blk)
        if chars > 0:
            rows.append({"index": idx, "size": size, "chars": chars, "lx": nblocks})
            total += chars
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(rows, f)
    print("entries with text:", len(rows), "total chars:", total)
    rows.sort(key=lambda r: -r["chars"])
    print("top 25:")
    for r in rows[:25]:
        print(f"  #{r['index']:5d} size={r['size']:8d} chars={r['chars']:7d} lx={r['lx']}")


if __name__ == "__main__":
    main()
