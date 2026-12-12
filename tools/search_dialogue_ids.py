# -*- coding: utf-8 -*-
"""Search all entries + EBOOT for consecutive dialogue-id sequences to find referencing scripts."""
import sys, os, struct

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PROJ, "tools"))
import parse_text_container as P

EXT = os.path.join(PROJ, "data", "extracted")
EBOOT = os.path.join(PROJ, "data", "rpcs3-debug", "decrypt", "EBOOT.elf")


def ids_of(entry):
    buf = open(os.path.join(EXT, f"{entry:05d}.bin"), "rb").read()
    for n in P.parse_payload(buf):
        if n.kind != "xl":
            continue
        t = n.table
        names = P.LAYOUTS.get(tuple(t.opcodes))
        if not names or "id" not in names:
            continue
        ci = names.index("id")
        ids = []
        for row, cells in t.walk_rows():
            v = cells[ci][1]
            if v is not None:
                ids.append(v)
        return ids
    return []


def patterns(ids, n=5):
    seq = [i for i in ids if i >= 0][:n]
    out = {}
    out["u16be"] = b"".join(struct.pack(">H", i) for i in seq)
    out["u16le"] = b"".join(struct.pack("<H", i) for i in seq)
    out["u32be"] = b"".join(struct.pack(">I", i) for i in seq)
    out["u32le"] = b"".join(struct.pack("<I", i) for i in seq)
    return seq, out


def scan(files, pats):
    hits = {}
    for p in files:
        data = open(p, "rb").read()
        for (name, kind), pat in pats.items():
            i = data.find(pat)
            if i >= 0:
                hits.setdefault((name, kind), []).append((os.path.basename(p), i))
    return hits


def main():
    targets = [17337, 17338, 17341, 17636, 21268, 21869, 3]
    pats = {}
    for e in targets:
        ids = ids_of(e)
        seq, ps = patterns(ids)
        print(f"#{e} first ids: {seq}")
        for kind, pat in ps.items():
            pats[(e, kind)] = pat
    files = [os.path.join(EXT, f) for f in sorted(os.listdir(EXT)) if f.endswith(".bin")]
    print("scanning", len(files), "entries for id-sequence patterns ...")
    hits = scan(files, pats)
    for k, v in hits.items():
        print("HIT", k, v[:5])
    # EBOOT too
    hits2 = scan([EBOOT], pats)
    print("EBOOT hits:")
    for k, v in hits2.items():
        print("HIT", k, v[:5])
    if not hits and not hits2:
        print("no consecutive-id sequences found anywhere")


if __name__ == "__main__":
    main()
