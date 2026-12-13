# -*- coding: utf-8 -*-
"""Full read-only scan of all LINKDATA entries: find tables dense in game-charset codepoints
(potential Unicode->glyph mapping tables for the built-in font)."""
import json, os, numpy as np

PROJ = r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans"
EXTRACT = os.path.join(PROJ, "data", "extracted")
CHARSET = np.array(sorted(c for c in json.load(open(os.path.join(PROJ, "data", "font", "game_text_charset.json"),
                                          encoding="utf-8"))["codepoints"] if c >= 0x3000), dtype=np.uint32)

WIN = 128
THRESH = 0.80


def dense_runs(arr, sorted_set, win=WIN, thresh=THRESH):
    if len(arr) < win:
        return []
    # membership: arr values in sorted_set
    pos = np.searchsorted(sorted_set, arr)
    valid = (pos < len(sorted_set))
    valid &= (sorted_set[np.minimum(pos, len(sorted_set) - 1)] == arr)
    cs = np.concatenate(([0], np.cumsum(valid, dtype=np.int64)))
    dens = (cs[win:] - cs[:-win]) / win
    idx = np.where(dens >= thresh)[0]
    if not len(idx):
        return []
    runs = []
    start = prev = int(idx[0])
    for i in idx[1:]:
        i = int(i)
        if i - prev > win:
            runs.append((start, prev, float(dens[start:prev + 1].max())))
            start = i
        prev = i
    runs.append((start, prev, float(dens[start:prev + 1].max())))
    return runs[:5]


def main():
    files = sorted(f for f in os.listdir(EXTRACT) if f.endswith(".bin"))
    hits = []
    n = 0
    for fn in files:
        data = open(os.path.join(EXTRACT, fn), "rb").read()
        n += 1
        res = []
        # skip huge files for speed: only sample first 4MB and around middle for >4MB
        chunks = [data]
        if len(data) > 4_000_000:
            chunks = [data[:4_000_000], data[len(data) // 2: len(data) // 2 + 4_000_000]]
        for ci, chunk in enumerate(chunks):
            if len(chunk) < WIN * 2:
                continue
            for width in (2, 4):
                trim = len(chunk) - (len(chunk) % width)
                arr = np.frombuffer(chunk[:trim], dtype=">u2" if width == 2 else ">u4").astype(np.uint32)
                runs = dense_runs(arr, CHARSET)
                for a, b, d in runs:
                    res.append((width, ci, a * width, b * width, d))
        if res:
            hits.append((fn, len(data), res[:8]))
        if n % 2000 == 0:
            print("scanned", n, "hits", len(hits), flush=True)
    print("TOTAL files", n, "hits", len(hits))
    for fn, size, runs in hits[:80]:
        print(fn, size)
        for w, ci, a, b, d in runs:
            print(f"   w{w} chunk{ci} {a:#x}..{b:#x} dens {d:.2f}")


if __name__ == "__main__":
    main()
