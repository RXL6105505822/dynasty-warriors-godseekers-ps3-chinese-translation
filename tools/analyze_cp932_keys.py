# -*- coding: utf-8 -*-
"""Deeper investigation of #17336 / #17636: keys, references, neighbours, binary occurrence."""
import json, sys, os, collections, struct

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PROJ, "tools"))
import ktgl
import parse_text_container as P

OUT = os.path.join(PROJ, "data", "analysis", "cp932-tables")
os.makedirs(OUT, exist_ok=True)
ENT = ktgl.load_entries()
rows_all = [json.loads(l) for l in open(os.path.join(PROJ, "data", "text", "all_rows.jsonl"), encoding="utf-8")]
by_entry = collections.defaultdict(list)
for r in rows_all:
    by_entry[r["entry"]].append(r)


def tables_of(entry):
    buf = open(os.path.join(PROJ, "data", "extracted", f"{entry:05d}.bin"), "rb").read()
    return [(n, list(map(str, n.path))) for n in P.parse_payload(buf) if n.kind == "xl"]


def print_keys(entry):
    print("=" * 110)
    print(f"# KEY ANALYSIS entry {entry}")
    for node, path in tables_of(entry):
        t = node.table
        names = P.LAYOUTS.get(tuple(t.opcodes))
        print(f"  table {path}: sets={t.sets} width={t.width} opcodes={t.opcodes} names={names}")
        numcols = [i for i, nm in enumerate(names) if nm != "text"]
        for col in numcols:
            vals = []
            for row, cells in t.walk_rows():
                v = cells[col][1]
                if v is not None:
                    vals.append(v)
            if vals:
                print(f"    col{col} '{names[col]}': n={len(vals)} min={min(vals)} max={max(vals)} "
                      f"uniq={len(set(vals))} sample={list(vals[:15])}")
                # consecutive / grouping stats
                cnt = collections.Counter(vals)
                print(f"      most common: {cnt.most_common(5)}")
        # text column samples
        for row, cells in t.walk_rows():
            pass


def neighbours():
    print("\n" + "=" * 110)
    print("NEIGHBOURS 17300-17385 and 17600-17660")
    for lo, hi in ((17300, 17385), (17600, 17660)):
        for e in range(lo, hi):
            if e not in ENT:
                continue
            rows = by_entry.get(e, [])
            enc = collections.Counter(r.get("encoding") for r in rows)
            sample = next((r["clean"] for r in rows if r.get("clean")), "")
            rec = ENT[e]
            print(f"  #{e}: off={rec.offset:#x} infl={rec.inflated} rows={len(rows)} enc={dict(enc)} sample={sample[:70]!r}")


def content_map(entry, limit=12):
    print("\n" + "=" * 110)
    print(f"# CONTENT MAP entry {entry}")
    for node, path in tables_of(entry):
        t = node.table
        texts = []
        for row, cells in t.walk_rows():
            raw = dict(cells).get("text")
            if raw is None:
                continue
            try:
                clean = P.to_clean(raw, "cp932")
            except Exception:
                clean = ""
            texts.append((row, clean))
        print(f"  table {path}: {len(texts)} non-empty texts")
        # which other entries contain these exact clean texts
        rel = collections.Counter()
        for row, clean in texts:
            for r in rows_all:
                if r["entry"] == entry or not r.get("clean"):
                    continue
                if r["clean"] == clean:
                    rel[r["entry"]] += 1
        print(f"    related entries (exact text match counts): {rel.most_common(15)}")


if __name__ == "__main__":
    for e in (17336, 17636):
        print_keys(e)
        content_map(e)
    neighbours()
