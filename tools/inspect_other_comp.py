# -*- coding: utf-8 -*-
"""Identify the other compression format used by 394 (mostly large) entries."""
import struct, sys
sys.path.insert(0, r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans\work\scripts")
import ktgl

BIN = ktgl.BIN
ents = ktgl.load_entries()
fails = []
with open(BIN, "rb") as f:
    for ent in ents:
        if ent.inflated == 0 or ent.compressed == 0:
            continue
        try:
            with open(BIN, "rb") as f2:
                f2.seek(ent.offset)
                raw = f2.read(ent.stored)
            ktgl.decompress_chunked_zlib(raw, ent.inflated)
        except Exception:
            fails.append(ent)
print("failed count:", len(fails))
for ent in fails[:12]:
    with open(BIN, "rb") as f:
        f.seek(ent.offset)
        d = f.read(96)
    print(f"\n#{ent.index} off={ent.offset:#x} inf={ent.inflated:#x} sto={ent.stored:#x}")
    for j in range(0, 96, 16):
        chunk = d[j:j+16]
        print(f"  {j:04X}  " + " ".join(f"{b:02X}" for b in chunk) + "  " + "".join(chr(b) if 32 <= b < 127 else "." for b in chunk))
