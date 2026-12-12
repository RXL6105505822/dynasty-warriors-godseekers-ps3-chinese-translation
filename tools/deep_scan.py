# -*- coding: utf-8 -*-
"""Deep scan of extracted LINKDATA entries for nested zlib streams and LX text blocks.

For every entry:
  - search for zlib stream candidates (78 01/5E/9C/DA) in the raw entry and try to inflate
  - recursively inflate nested zlib (up to depth 3, size caps)
  - count 'LX\\x00\\x13' text-block markers in raw and inflated data
  - count UTF-8 CJK characters inside those LX blocks (rough text volume)
Output: data/analysis/deep_text_scan.json
"""
import glob, json, os, re, struct, sys, zlib

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXTRACTED = os.path.join(PROJECT, "data", "extracted")
OUT = os.path.join(PROJECT, "data", "analysis", "deep_text_scan.json")

ZLIB_MAGIC = re.compile(rb"\x78[\x01\x5e\x9c\xda]")
LX = b"LX\x00\x13"
CJK = re.compile(rb"[\xe3\xe4\xe5\xe6\xe7\xe8\xe9][\x80-\xbf]{2}")
MAX_INFLATE = 8 << 20
MAX_STREAMS = 4096


def inflate_streams(data, depth, acc, budget):
    """Find and inflate zlib streams in data; append to acc. Returns nothing."""
    if depth > 3 or budget[0] <= 0:
        return
    n = 0
    for m in ZLIB_MAGIC.finditer(data):
        if n >= MAX_STREAMS or budget[0] <= 0:
            break
        off = m.start()
        try:
            o = zlib.decompressobj()
            raw = o.decompress(data[off:off + MAX_INFLATE], MAX_INFLATE)
            if not o.eof or len(raw) < 32:
                continue
        except zlib.error:
            continue
        n += 1
        budget[0] -= len(raw)
        acc.append((depth, off, raw))
        inflate_streams(raw, depth + 1, acc, budget)


def lx_text_chars(data):
    """Count CJK chars in data (used inside LX-block-bearing buffers)."""
    return sum(1 for _ in CJK.finditer(data))


def main():
    files = sorted(glob.glob(os.path.join(EXTRACTED, "*.bin")))
    rows = []
    total_text = 0
    for i, p in enumerate(files):
        idx = int(os.path.basename(p).split(".")[0])
        data = open(p, "rb").read()
        acc = []
        inflate_streams(data, 1, acc, [64 << 20])
        sources = [("raw", data)] + [(f"z{d}@{o:#x}", raw) for d, o, raw in acc]
        n_lx_raw = data.count(LX)
        n_lx = sum(buf.count(LX) for _, buf in sources)
        text_chars = 0
        for _, buf in sources:
            if LX in buf:
                text_chars += lx_text_chars(buf)
        if n_lx or n_lx_raw:
            rows.append({"index": idx, "size": len(data), "lx_raw": n_lx_raw,
                         "lx": n_lx, "text_chars": text_chars, "streams": len(acc)})
            total_text += text_chars
        if i % 2000 == 0:
            print(f"{i}/{len(files)} acc_text={total_text}", flush=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(rows, f)
    print("entries with LX blocks:", len(rows))
    print("total LX blocks:", sum(r["lx"] for r in rows))
    print("total text chars (LX entries):", total_text)


if __name__ == "__main__":
    main()
