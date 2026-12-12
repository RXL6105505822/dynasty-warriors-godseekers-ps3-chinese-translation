# -*- coding: utf-8 -*-
"""Initial structural analysis of LINKDATA.IDX for Shin Sangoku Musou - Eiketsuden (PS3)."""
import struct, sys, os

IDX = r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans\work\extract\LINKDATA.IDX"
BIN_SIZE = 7120169216

def main():
    data = open(IDX, "rb").read()
    print("IDX size:", len(data), hex(len(data)))
    print("BIN size:", BIN_SIZE, hex(BIN_SIZE))
    print("len/8 =", len(data)/8, "len/12 =", len(data)/12, "len/16 =", len(data)/16, "len/32 =", len(data)/32, "len/24 =", len(data)/24, "len/20 =", len(data)/20, "len/48 =", len(data)/48)

    print("\n--- first 128 bytes hex ---")
    for i in range(0, 128, 16):
        print(f"{i:06X}  " + " ".join(f"{b:02X}" for b in data[i:i+16]))

    print("\n--- as u32 BE (first 48) ---")
    for i in range(0, 48*4, 4):
        print(f"{i:06X}: {struct.unpack('>I', data[i:i+4])[0]:#x}")

    print("\n--- as u64 BE (first 32) ---")
    for i in range(0, 32*8, 8):
        print(f"{i:06X}: {struct.unpack('>Q', data[i:i+8])[0]:#x}")

    # try 16-byte records as (u64 a, u64 b)
    print("\n--- 16-byte recs (u64,u64) for first 40 ---")
    for n in range(40):
        a, b = struct.unpack(">QQ", data[n*16:n*16+16])
        print(f"rec{n:4d} {a:#010x} {b:#010x}")

if __name__ == "__main__":
    main()
