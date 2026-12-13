# -*- coding: utf-8 -*-
"""Read-only scan: look for G1N/G1T font-like resources in decrypted EBOOT and LINKDATA entries."""
import os, sys, collections

PROJ = r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans"
EXTRACT = os.path.join(PROJ, "data", "extracted")
EBOOT = os.path.join(PROJ, "data", "rpcs3-debug", "decrypt", "EBOOT.elf")

MAGICS = [b"G1N_", b"_N1G", b"G1N\x00", b"G1TG", b"GT1G", b"G1M_", b"G1H_", b"G1C_", b"G1V_",
          b"G1FX", b"G1N"]
STRS = [b"font", b"Font", b"FONT", b"glyph", b"Glyph", b"GLYPH", b"\x83t\x83H\x83\x93\x83g"]  # "フォント" cp932


def scan_file(name, data, hits):
    for m in MAGICS:
        start = 0
        while True:
            i = data.find(m, start)
            if i < 0:
                break
            hits[("magic", m)].append((name, i))
            start = i + 1
            if len(hits[("magic", m)]) > 500:
                break
    for s in STRS:
        start = 0
        while True:
            i = data.find(s, start)
            if i < 0:
                break
            hits[("str", s)].append((name, i))
            start = i + 1
            if len(hits[("str", s)]) > 200:
                break


def main():
    hits = collections.defaultdict(list)
    # EBOOT first
    if os.path.exists(EBOOT):
        data = open(EBOOT, "rb").read()
        scan_file("EBOOT.elf", data, hits)
        print("EBOOT size", len(data))
        for (kind, k), v in sorted(hits.items()):
            if v:
                print("  EBOOT", kind, k, "count", len(v), "first", [hex(o) for _, o in v[:5]])
    # LINKDATA entries
    files = sorted(os.listdir(EXTRACT))
    n = 0
    for fn in files:
        p = os.path.join(EXTRACT, fn)
        if not os.path.isfile(p):
            continue
        data = open(p, "rb").read()
        scan_file(fn, data, hits)
        n += 1
        if n % 2000 == 0:
            print("  scanned", n)
    print("scanned entries:", n)
    for (kind, k), v in sorted(hits.items()):
        if kind == "magic" or len(v) > 0:
            print(kind, k, "count", len(v), "files", len(set(f for f, _ in v)),
                  "samples", v[:5])


if __name__ == "__main__":
    main()
