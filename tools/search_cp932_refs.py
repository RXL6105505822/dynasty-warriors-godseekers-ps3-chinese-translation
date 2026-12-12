# -*- coding: utf-8 -*-
"""Search all extracted LINKDATA entries for occurrences of the cp932 tables' text/ids."""
import json, sys, os, struct, collections

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PROJ, "tools"))
import parse_text_container as P
import ktgl

OUT = os.path.join(PROJ, "data", "analysis", "cp932-tables")
EXTRACT = os.path.join(PROJ, "data", "extracted")
ENT = ktgl.load_entries()


def table_rows(entry):
    buf = open(os.path.join(EXTRACT, f"{entry:05d}.bin"), "rb").read()
    out = []
    for n in P.parse_payload(buf):
        if n.kind != "xl":
            continue
        for row, cells in n.table.walk_rows():
            raw = dict(cells).get("text")
            if raw is None:
                continue
            try:
                clean = P.to_clean(raw, "cp932")
            except Exception:
                clean = ""
            out.append((list(map(str, n.path)), row, clean, raw))
    return out


def build_patterns():
    pats = []  # (kind, name, bytes)
    rows_17636 = table_rows(17636)
    # distinctive long lines from 17636
    picked = [r for r in rows_17636 if len(r[2]) >= 18][:12]
    for path, row, clean, raw in picked:
        pats.append(("17636-text", f"{path}row{row}", raw))
        try:
            pats.append(("17636-text-utf8", f"{path}row{row}", clean.encode("utf-8")))
        except Exception:
            pass
    rows_17336 = table_rows(17336)
    picked = [r for r in rows_17336 if len(r[2]) >= 14][:12]
    for path, row, clean, raw in picked:
        pats.append(("17336-text", f"{path}row{row}", raw))
        try:
            pats.append(("17336-text-utf8", f"{path}row{row}", clean.encode("utf-8")))
        except Exception:
            pass
    # id patterns (int16/int32 BE/LE) from 17636 ids
    ids = [12380, 12381, 12390, 12400, 12500, 12600, 12635, 1790]
    for i in ids:
        pats.append(("17636-id32be", str(i), struct.pack(">I", i)))
        pats.append(("17636-id32le", str(i), struct.pack("<I", i)))
        pats.append(("17636-id16be", str(i), struct.pack(">H", i)))
    # entry index constants
    for e in (17336, 17636):
        pats.append(("entryidx32be", str(e), struct.pack(">I", e)))
        pats.append(("entryidx32le", str(e), struct.pack("<I", e)))
    return pats


def scan(patterns):
    found = collections.defaultdict(list)  # pattern name -> [(file, offset)]
    files = sorted(os.listdir(EXTRACT))
    total = 0
    for fn in files:
        p = os.path.join(EXTRACT, fn)
        if not os.path.isfile(p):
            continue
        size = os.path.getsize(p)
        with open(p, "rb") as f:
            data = f.read()
        for kind, name, pat in patterns:
            if not pat:
                continue
            start = 0
            while True:
                i = data.find(pat, start)
                if i < 0:
                    break
                found[(kind, name)].append((fn, i))
                start = i + 1
                if len(found[(kind, name)]) > 200:
                    break
        total += 1
    print("scanned files:", total, "patterns:", len(patterns))
    for (kind, name), hits in sorted(found.items()):
        files_hit = collections.Counter(fn for fn, _ in hits)
        print(f"  {kind} {name}: {len(hits)} hits in {len(files_hit)} files, top={files_hit.most_common(6)}")
    json.dump({f"{k[0]}|{k[1]}": v[:50] for k, v in found.items()},
              open(os.path.join(OUT, "text_occurrences.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    pats = build_patterns()
    print("patterns:", [(k, n, len(b)) for k, n, b in pats])
    scan(pats)
