# -*- coding: utf-8 -*-
"""Find UTF-8 twin tables for #17336 (128-row message schema) and #17636 (256-row dialogue schema)."""
import json, sys, os, collections

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PROJ, "tools"))
import parse_text_container as P

EXT = os.path.join(PROJ, "data", "extracted")


def all_entries():
    return sorted(int(f.split(".")[0]) for f in os.listdir(EXT) if f.endswith(".bin"))


def table_texts(entry, want_layout):
    """Return list of (path, layout, [clean texts by row]) for tables matching layout."""
    buf = open(os.path.join(EXT, f"{entry:05d}.bin"), "rb").read()
    out = []
    for n in P.parse_payload(buf):
        if n.kind != "xl":
            continue
        t = n.table
        layout = P.LAYOUTS.get(tuple(t.opcodes))
        if layout != want_layout:
            continue
        rows = []
        for row, cells in t.walk_rows():
            raw = dict(cells).get("text")
            if raw is None:
                rows.append("")
                continue
            try:
                raw.decode("utf-8")
                enc = "utf-8"
            except UnicodeDecodeError:
                enc = "cp932"
            rows.append(P.to_clean(raw, enc))
        out.append(("/".join(map(str, n.path)), rows, t.sets))
    return out


def compare(a, b):
    n = min(len(a), len(b))
    same = sum(1 for i in range(n) if a[i] == b[i])
    return same, n


def main():
    target_a = table_texts(17336, ("a", "b", "c", "text"))[0][1]
    target_b = table_texts(17636, ("id", "text"))[0][1]
    print(f"#17336 A-table rows={len(target_a)}; #17636 B-table rows={len(target_b)}")

    matches_a = []
    matches_b = []
    for e in all_entries():
        if e in (17336, 17636):
            continue
        try:
            got = False
            for layout, target, bucket in ((("a", "b", "c", "text"), target_a, matches_a),
                                           (("id", "text"), target_b, matches_b)):
                for path, rows, sets in table_texts(e, layout):
                    if len(rows) != len(target):
                        continue
                    same, n = compare(target, rows)
                    if same > 0:
                        bucket.append((same, e, path, n))
            got = True
        except Exception:
            continue
    matches_a.sort(reverse=True)
    matches_b.sort(reverse=True)
    print("\n=== #17336 (128-row message schema) row-index matches ===")
    for m in matches_a[:15]:
        print(f"  #{m[1]} {m[2]}: same={m[0]}/{m[3]}")
    print("\n=== #17636 (256-row dialogue schema) row-index matches ===")
    for m in matches_b[:15]:
        print(f"  #{m[1]} {m[2]}: same={m[0]}/{m[3]}")

    # dump full texts for review
    OUT = os.path.join(PROJ, "data", "analysis", "cp932-tables")
    with open(os.path.join(OUT, "17336_message_rows.txt"), "w", encoding="utf-8") as f:
        for i, t in enumerate(table_texts(17336, ("a", "b", "c", "text"))[0][1]):
            f.write(f"{i}\t{t}\n")
    with open(os.path.join(OUT, "17636_dialogue_rows.txt"), "w", encoding="utf-8") as f:
        for i, t in enumerate(target_b):
            f.write(f"{i}\t{t}\n")
    print("\nsaved row dumps to", OUT)


if __name__ == "__main__":
    main()
