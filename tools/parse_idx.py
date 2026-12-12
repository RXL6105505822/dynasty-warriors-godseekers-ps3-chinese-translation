# -*- coding: utf-8 -*-
"""Parse LINKDATA.IDX as 32-byte big-endian entries:
{u64 offset, u64 inflated_size, u64 stored_size, u64 compressed}
Checks tiling of LINKDATA.BIN and reports stats."""
import struct, os, sys

ROOT = r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans"
BIN = r"D:\PS3_GAME\USRDIR\LINKDATA.BIN"
IDX = os.path.join(ROOT, "work", "extract", "LINKDATA.IDX")

def main():
    idx = open(IDX, "rb").read()
    n = len(idx) // 32
    print("entries:", n, "(remainder", len(idx) % 32, ")")
    bin_size = os.path.getsize(BIN)
    ents = []
    for i in range(n):
        off, inf, sto, comp = struct.unpack_from(">QQQQ", idx, i*32)
        ents.append((off, inf, sto, comp))

    print("first 8 entries:")
    for i, e in enumerate(ents[:8]):
        print(f"  {i}: off={e[0]:#x} inf={e[1]:#x} sto={e[2]:#x} comp={e[3]}")

    # compressed value distribution
    from collections import Counter
    c = Counter(e[3] for e in ents)
    print("\ncomp field distribution:", dict(c.most_common(20)))
    # inflated vs stored
    comp_n = sum(1 for e in ents if e[2] != e[1])
    print("entries where stored != inflated:", comp_n)

    # check tiling: sort by offset
    by_off = sorted(ents, key=lambda e: e[0])
    prev_end = 0
    gaps = 0
    bad = 0
    for i, (off, inf, sto, comp) in enumerate(by_off):
        if off < prev_end:
            bad += 1
            if bad < 5: print("OVERLAP at entry", i, hex(off), "<", hex(prev_end))
        elif off > prev_end:
            gaps += 1
            if gaps < 8: print(f"gap {prev_end:#x}..{off:#x} ({off-prev_end:#x})")
        prev_end = off + sto
    print(f"after sort: entries={len(by_off)}, gaps={gaps}, overlaps={bad}, last_end={prev_end:#x}, bin_size={bin_size:#x}, delta={bin_size-prev_end:#x}")

    # stats: total stored, total inflated
    print("sum stored =", hex(sum(e[2] for e in ents)))
    print("sum inflated =", hex(sum(e[1] for e in ents)))
    print("sum stored+... vs bin:", hex(sum(e[2] for e in ents)), "bin:", hex(bin_size))

    # largest entries
    print("\ntop 20 by inflated size:")
    for i, e in sorted(enumerate(ents), key=lambda x: -x[1][1])[:20]:
        print(f"  #{i:5d} off={e[0]:#012x} inf={e[1]:#012x} sto={e[2]:#012x} comp={e[3]}")

if __name__ == "__main__":
    main()
