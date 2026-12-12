# -*- coding: utf-8 -*-
"""Dump BIN item0 header and data slices for inspection."""
import struct

BIN = r"D:\PS3_GAME\USRDIR\LINKDATA.BIN"

def hexdump(buf, base=0, n=256):
    for i in range(0, min(n, len(buf)), 16):
        chunk = buf[i:i+16]
        hx = " ".join(f"{b:02X}" for b in chunk)
        asc = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        print(f"{base+i:08X}  {hx:<47}  {asc}")

with open(BIN, "rb") as f:
    f.seek(0)
    head = f.read(0xBC)
    count = struct.unpack(">I", head[0:4])[0]
    print("count =", count)
    entries = []
    for i in range(count):
        off, size = struct.unpack(">II", head[4+i*8:12+i*8])
        entries.append((off, size))
        print(f"chunk{i:2d}: off={off:#010x} size={size:#010x} end={off+size:#010x}")

    # data at item0 start
    f.seek(0xBC)
    hexdump(f.read(512), 0xBC)
    print("\n--- item0 chunk0 first 0x120 bytes as words ---")
    f.seek(0xBC)
    d = f.read(0x120)
    for i in range(0, 0x120, 4):
        print(f"{0xBC+i:08X}: {struct.unpack('>I', d[i:i+4])[0]:#010x}")

    print("\n--- around item boundary 0x6AEE8 ---")
    f.seek(0x6AE80)
    hexdump(f.read(0x180), 0x6AE80)

    print("\n--- item1 area start / first bytes of chunk1 ---")
    for off, size in entries[:5]:
        f.seek(off)
        d = f.read(64)
        asc = "".join(chr(b) if 32 <= b < 127 else "." for b in d)
        print(f"chunk @{off:#x}: {asc}")

    # look for japanese shift-jis in item0 region
    print("\n--- scan item0 (0xBC..0x6AEE8) for Shift-JIS sequences ---")
    f.seek(0xBC)
    total = 0x6AEE8 - 0xBC
    data = f.read(total)
    import re
    # sjis hiragana/katakana range
    pat = re.compile(rb'[\x82\x83][\x9f-\xff]')
    hits = [(m.start()+0xBC, m.group()) for m in pat.finditer(data)]
    print("hits:", len(hits))
    for pos, g in hits[:10]:
        print(hex(pos), g)
