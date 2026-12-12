# -*- coding: utf-8 -*-
"""Search all extracted entries for given UTF-8 keywords (e.g. character names)."""
import glob, os, sys

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXTRACTED = os.path.join(PROJECT, "data", "extracted")

KEYWORDS = ["趙雲", "雷斌", "黎霞", "封印から目覚めた", "私は", "劉備", "黄巾"]


def main():
    files = sorted(glob.glob(os.path.join(EXTRACTED, "*.bin")))
    hits = {k: [] for k in KEYWORDS}
    for p in files:
        idx = int(os.path.basename(p).split(".")[0])
        d = open(p, "rb").read()
        for k in KEYWORDS:
            b = k.encode("utf-8")
            c = d.count(b)
            if c:
                hits[k].append((idx, c, len(d)))
    for k in KEYWORDS:
        print(f"\n== {k}: {len(hits[k])} entries ==")
        for idx, c, size in hits[k][:40]:
            print(f"  #{idx:5d} count={c} size={size}")


if __name__ == "__main__":
    main()
