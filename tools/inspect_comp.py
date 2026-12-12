# -*- coding: utf-8 -*-
"""Inspect compressed LINKDATA entries to identify codec."""
import struct, os

BIN = r"D:\PS3_GAME\USRDIR\LINKDATA.BIN"
IDX = r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans\work\extract\LINKDATA.IDX"

def hexdump(buf, base=0):
    for i in range(0, len(buf), 16):
        chunk = buf[i:i+16]
        hx = " ".join(f"{b:02X}" for b in chunk)
        asc = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        print(f"{base+i:08X}  {hx:<47}  {asc}")

def main():
    idx = open(IDX, "rb").read()
    n = len(idx)//32
    ents = [struct.unpack_from(">QQQQ", idx, i*32) for i in range(n)]
    comp = [(i, e) for i, e in enumerate(ents) if e[3] == 1]
    print("compressed entries:", len(comp))
    with open(BIN, "rb") as f:
        for i, e in comp[:6]:
            off, inf, sto, c = e
            f.seek(off)
            d = f.read(96)
            print(f"\nentry #{i} off={off:#x} inf={inf:#x} sto={sto:#x} ratio={sto/inf:.3f}")
            hexdump(d, 0)
        # also some raw entries' starts
        raw = [(i, e) for i, e in enumerate(ents) if e[3] == 0]
        print("\nraw entries:", len(raw))
        for i, e in raw[:12]:
            off, inf, sto, c = e
            f.seek(off)
            d = f.read(48)
            print(f"raw #{i} off={off:#x} size={inf:#x}: {d[:16].hex()}  {''.join(chr(b) if 32<=b<127 else '.' for b in d[:32])}")

if __name__ == "__main__":
    main()
