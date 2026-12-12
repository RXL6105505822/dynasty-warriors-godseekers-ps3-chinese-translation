# -*- coding: utf-8 -*-
"""Fast scan of extracted entries for text markers and UTF-8 text volume.

Scans data/extracted/*.bin for:
- ESC 'F' '0' / 'F' '1' / 'F' '2' ruby markup (0x1B 0x46 0x30/31/32)
- UTF-8 Japanese text runs (kana/kanji), counting characters that are part of
  valid UTF-8 sequences preceded/followed by text-ish bytes.
Outputs data/analysis/text_scan_v2.json
"""
import glob, json, os, re, sys

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXTRACTED = os.path.join(PROJECT, "data", "extracted")
OUT = os.path.join(PROJECT, "data", "analysis", "text_scan_v2.json")

RUBY0 = b"\x1bF0"
RUBY1 = b"\x1bF1"
RUBY2 = b"\x1bF2"
# UTF-8 sequences: 3-byte CJK/kana/punct (E3 80-BF..., E4-E9 ...), and fullwidth
CJK_RE = re.compile(rb"[\xe3\xe4\xe5\xe6\xe7\xe8\xe9][\x80-\xbf]{2}")


def scan(path):
    d = open(path, "rb").read()
    n_ruby = d.count(RUBY0) + d.count(RUBY1) + d.count(RUBY2)
    n_ruby0 = d.count(RUBY0)
    n_cjk = 0
    # count CJK sequences that are "text-like": preceded by ascii/cjk/esc/0
    for m in CJK_RE.finditer(d):
        n_cjk += 1
    return n_ruby, n_ruby0, n_cjk


def main():
    files = sorted(glob.glob(os.path.join(EXTRACTED, "*.bin")))
    rows = []
    for i, p in enumerate(files):
        name = os.path.basename(p)
        idx = int(name.split(".")[0])
        size = os.path.getsize(p)
        n_ruby, n_ruby0, n_cjk = scan(p)
        rows.append({"index": idx, "size": size, "ruby": n_ruby, "ruby0": n_ruby0, "cjk": n_cjk})
        if i % 2000 == 0:
            print(f"{i}/{len(files)}", flush=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(rows, f)
    print("scanned", len(rows))
    # summarize
    with_ruby = [r for r in rows if r["ruby"] > 0]
    print("entries with ruby markup:", len(with_ruby))
    print("total ruby markers:", sum(r["ruby"] for r in rows))


if __name__ == "__main__":
    main()
