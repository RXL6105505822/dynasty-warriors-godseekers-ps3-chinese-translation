# -*- coding: utf-8 -*-
"""Classify entries 16000-18000 by content type to understand LINKDATA layout around cp932 tables."""
import sys, os, collections

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PROJ, "tools"))
import ktgl
import parse_text_container as P

EXT = os.path.join(PROJ, "data", "extracted")
ENT = ktgl.load_entries()
rows_all = [l for l in open(os.path.join(PROJ, "data", "text", "all_rows.jsonl"), encoding="utf-8")]


def classify(e):
    rec = ENT[e]
    if rec.inflated == 0:
        return "E"
    try:
        buf = open(os.path.join(EXT, f"{e:05d}.bin"), "rb").read()
    except FileNotFoundError:
        return "?"
    if rec.compressed:
        return "Bz"  # compressed binary
    kinds = []
    encs = set()
    for n in P.parse_payload(buf):
        if n.kind != "xl":
            continue
        t = n.table
        layout = P.LAYOUTS.get(tuple(t.opcodes))
        kinds.append((layout, t.sets))
        for row, cells in t.walk_rows():
            raw = dict(cells).get("text")
            if raw is None:
                continue
            try:
                raw.decode("utf-8")
                encs.add("u")
            except UnicodeDecodeError:
                encs.add("c")
    if not kinds:
        return "B"
    key = tuple(sorted(kinds))
    lbl = "S" if any(k[0] == ("a", "b", "c", "text") for k in kinds) else \
          "D" if any(k[0] == ("id", "text") for k in kinds) else "T"
    if "c" in encs:
        lbl += "(cp932)"
    return f"{lbl}{'' if 'c' not in encs else ''}"


def main():
    prev = None
    start = None
    seq = []
    for e in range(16000, 18000):
        c = classify(e)
        seq.append((e, c))
    # compress ranges of identical class
    ranges = []
    for e, c in seq:
        if ranges and ranges[-1][2] == c and ranges[-1][1] == e - 1:
            ranges[-1] = (ranges[-1][0], e, c)
        else:
            ranges.append((e, e, c))
    for a, b, c in ranges:
        print(f"{a}-{b}: {c}")
    # print detailed for filled entries in 16900-17800
    print("\n--- detail ---")
    for e in range(16900, 17800):
        rec = ENT[e]
        if rec.inflated == 0:
            continue
        try:
            buf = open(os.path.join(EXT, f"{e:05d}.bin"), "rb").read()
            head = buf[:8].hex()
        except FileNotFoundError:
            head = "?"
        c = classify(e)
        print(f"  #{e}: infl={rec.inflated} comp={rec.compressed} class={c} head={head}")


if __name__ == "__main__":
    main()
