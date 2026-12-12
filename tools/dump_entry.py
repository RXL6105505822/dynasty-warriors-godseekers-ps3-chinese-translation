# -*- coding: utf-8 -*-
"""Dump selected LINKDATA entries: header hex, ascii strings, shift-jis strings."""
import sys, re
sys.path.insert(0, r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans\tools")
import ktgl

def show(i, maxstr=40):
    ents = ktgl.load_entries()
    ent = ents[i]
    with open(ktgl.BIN, "rb") as f:
        d = ktgl.read_entry(f, ent)
    print(f"\n===== entry #{i}: offset={ent.offset:#x} inflated={len(d):#x} compressed={ent.compressed} =====")
    print("head 128:", d[:128].hex())
    asc = [m.group().decode("latin1") for m in re.finditer(rb"[\x20-\x7e]{5,}", d)]
    print(f"ascii strings ({len(asc)}):", asc[:maxstr])
    try:
        s = d.decode("cp932", errors="ignore")
        # keep only lines with japanese
        ja = [x for x in re.split(r"[\x00-\x1f]+", s) if re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", x)]
        print(f"sjis-like segments ({len(ja)}):", ja[:maxstr])
    except Exception as e:
        print("sjis err", e)

if __name__ == "__main__":
    idxs = [int(x) for x in sys.argv[1:]] or [0, 1, 2]
    for i in idxs:
        show(i)
