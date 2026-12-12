# -*- coding: utf-8 -*-
"""Extract readable UTF-8 Japanese/Chinese strings from a LINKDATA entry, with offsets."""
import sys, re, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ktgl

def extract(d, min_len=2):
    """Find UTF-8 strings containing Japanese, separated by control bytes/zeros."""
    out = []
    # candidate runs: UTF-8 multibyte sequences and ASCII, allow common control codes
    run_re = re.compile(rb'(?:[\x20-\x7e]|[\xe3-\xe9][\x80-\xbf]{2}){3,}')
    for m in run_re.finditer(d):
        try:
            s = m.group().decode("utf-8")
        except UnicodeDecodeError:
            continue
        if re.search(r"[\u3040-\u30ff\u4e00-\u9fff\uff00-\uffef]", s):
            out.append((m.start(), s))
    return out

def main():
    idxs = [int(x) for x in sys.argv[1:]] or [1]
    ents = ktgl.load_entries()
    for i in idxs:
        ent = ents[i]
        with open(ktgl.BIN, "rb") as f:
            d = ktgl.read_entry(f, ent)
        items = extract(d)
        total_chars = sum(len(s) for _, s in items)
        print(f"\n===== entry #{i} size={len(d)} strings={len(items)} chars={total_chars} =====")
        for off, s in items[:80]:
            print(f"{off:08x}  {s}")

if __name__ == "__main__":
    main()
