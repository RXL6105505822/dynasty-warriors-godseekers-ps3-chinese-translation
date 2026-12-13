# -*- coding: utf-8 -*-
"""Read-only search for a glyph/char mapping table: dense windows of game-charset codepoints in bytes."""
import json, os, sys
import numpy as np

PROJ = r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans"
EBOOT = os.path.join(PROJ, "data", "rpcs3-debug", "decrypt", "EBOOT.elf")
EXTRACT = os.path.join(PROJ, "data", "extracted")
CHARSET = set(json.load(open(os.path.join(PROJ, "data", "font", "game_text_charset.json"), encoding="utf-8"))["codepoints"])


def analyze(name, data, win=64, thresh=0.75):
    results = []
    for width, dtype in ((2, ">u2"), (4, ">u4")):
        try:
            arr = np.frombuffer(data, dtype=dtype)
        except ValueError:
            continue
        mask = np.isin(arr, np.fromiter(CHARSET, dtype=arr.dtype, count=len(CHARSET)))
        # sliding window density via cumulative sum
        if len(mask) < win:
            continue
        cs = np.concatenate(([0], np.cumsum(mask)))
        dens = (cs[win:] - cs[:-win]) / win
        idx = np.where(dens >= thresh)[0]
        if len(idx):
            # group nearby
            groups = []
            start = idx[0]
            prev = idx[0]
            for i in idx[1:]:
                if i - prev > 16:
                    groups.append((start, prev))
                    start = i
                prev = i
            groups.append((start, prev))
            for a, b in groups[:5]:
                results.append((width, a * width, b * width + win * width, float(dens[a:b + 1].max())))
    return results


def main():
    # EBOOT
    data = open(EBOOT, "rb").read()
    print("EBOOT", len(data), "charset", len(CHARSET))
    for w, a, b, d in analyze("EBOOT", data):
        print(f"  width{w}: offset {a:#x}..{b:#x} max_density {d:.2f}")
        print("   hex:", data[max(0, a - 8):min(len(data), a + 64)].hex())
    # selected entries: small/early/system-ish
    files = []
    for fn in sorted(os.listdir(EXTRACT)):
        try:
            idx = int(fn.split(".")[0])
        except ValueError:
            continue
        if idx < 300 or 16000 <= idx <= 17000 or idx in (16732, 16735):
            files.append(fn)
    print("scanning entries:", len(files))
    for fn in files:
        data = open(os.path.join(EXTRACT, fn), "rb").read()
        rs = analyze(fn, data)
        if rs:
            print(fn, "size", len(data))
            for w, a, b, d in rs:
                print(f"  width{w}: {a:#x}..{b:#x} dens {d:.2f} hex {data[max(0, a - 8):min(len(data), a + 48)].hex()}")


if __name__ == "__main__":
    main()
