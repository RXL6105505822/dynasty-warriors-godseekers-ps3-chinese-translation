# -*- coding: utf-8 -*-
"""Scan for SJIS (PS3 JP) / Big5 (PSV CN) code tables: dense u16 windows of valid double-byte codes."""
import struct, sys, os

PROJ = r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans"


def sjis_valid(v):
    return (0x8140 <= v <= 0x9FFC) or (0xE040 <= v <= 0xEFFC)


def big5_valid(v):
    lead = v >> 8
    trail = v & 0xFF
    if not (0xA1 <= lead <= 0xF9):
        return False
    return (0x40 <= trail <= 0x7E) or (0xA1 <= trail <= 0xFE)


import numpy as np
def scan(data, valid_fn, endian, win=64, thresh=0.85):
    n = len(data) // 2 * 2
    dtype = "<u2" if endian == "<" else ">u2"
    arr = np.frombuffer(data[:n], dtype=dtype).astype(np.uint32)
    # vectorized validity
    if valid_fn is sjis_valid:
        mask = ((arr >= 0x8140) & (arr <= 0x9FFC)) | ((arr >= 0xE040) & (arr <= 0xEFFC))
    else:
        lead = arr >> 8; trail = arr & 0xFF
        mask = (lead >= 0xA1) & (lead <= 0xF9) & (((trail >= 0x40) & (trail <= 0x7E)) | ((trail >= 0xA1) & (trail <= 0xFE)))
    cs = np.concatenate(([0], np.cumsum(mask, dtype=np.int64)))
    dens = (cs[win:] - cs[:-win]) / win
    idx = np.where(dens >= thresh)[0]
    runs = []
    mask_list = mask.tolist()
    prev_end = -1
    for i in idx.tolist():
        if i < prev_end:
            continue
        j = i
        while j < len(arr) and mask_list[j]:
            j += 1
        runs.append((i * 2, j * 2, j - i))
        prev_end = j
    return runs


def main():
    targets = [
        ("PS3-EBOOT", os.path.join(PROJ, "data", "rpcs3-debug", "decrypt", "EBOOT.elf"), ">", sjis_valid),
        ("PSV-EBOOT", os.path.join(PROJ, "data", "psv", "app", "PCSH10006", "eboot.bin"), "<", big5_valid),
        ("PSV-EBOOT-sjis", os.path.join(PROJ, "data", "psv", "app", "PCSH10006", "eboot.bin"), "<", sjis_valid),
    ]
    for name, path, endian, fn in targets:
        d = open(path, "rb").read()
        d = d[:len(d) // 2 * 2]
        runs = scan(d, fn, endian)
        print(f"=== {name}: {len(runs)} runs")
        for a, b, n in runs[:10]:
            print(f"  {a:#x}..{b:#x} count={n} hex={d[a:a + 24].hex()}")


if __name__ == "__main__":
    main()
