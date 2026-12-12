# -*- coding: utf-8 -*-
"""Find any UTF-8 entry whose (id,text) table matches #17636's id sequence, and
search all entries for the exact text lines of #17336/#17636."""
import json, sys, os, collections

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PROJ, "tools"))
import parse_text_container as P
import ktgl

EXT = os.path.join(PROJ, "data", "extracted")
OUT = os.path.join(PROJ, "data", "analysis", "cp932-tables")
IDS = None


def load(entry):
    return open(os.path.join(EXT, f"{entry:05d}.bin"), "rb").read()


def id_table(entry):
    buf = load(entry)
    out = []
    for n in P.parse_payload(buf):
        if n.kind != "xl":
            continue
        t = n.table
        names = P.LAYOUTS.get(tuple(t.opcodes))
        if not names or "id" not in names:
            continue
        idcol = names.index("id")
        rows = []
        for row, cells in t.walk_rows():
            vals = [cells[idcol][1]]
            rows.append(vals[0])
        out.append((list(map(str, n.path)), t.sets, rows))
    return out


def main():
    # 1) collect id sequences for all entries that have (id,text) tables
    print("scanning all extracted entries for (id,text) tables ...")
    id_entries = {}
    for fn in sorted(os.listdir(EXT)):
        if not fn.endswith(".bin"):
            continue
        e = int(fn.split(".")[0])
        try:
            tabs = id_table(e)
        except Exception:
            continue
        for path, sets, rows in tabs:
            id_entries.setdefault(tuple(rows), []).append((e, path))
    print("distinct id sequences:", len(id_entries))

    # 2) #17636 id sequence
    t17636 = id_table(17636)
    print("\n#17636 id tables:", [(p, s) for p, s, _ in t17636])
    seq = t17636[0][2]
    print("first ids:", seq[:12], "unique:", len(set(seq)))
    matches = id_entries.get(tuple(seq))
    print("entries with identical id sequence:", matches)

    # also compare ignoring -1 positions and compare sets
    idset = set(seq) - {-1}
    print("\nentries sharing >=90% of #17636 ids:")
    for k, v in id_entries.items():
        s2 = set(k) - {-1}
        if not s2:
            continue
        inter = len(idset & s2)
        if inter >= len(idset) * 0.9:
            print("  ", v[:5], "inter", inter, "/", len(idset))

    # 3) text lines of #17336 and #17636: search other entries for exact text
    print("\n=== text containment search ===")
    rows_all = [json.loads(l) for l in open(os.path.join(PROJ, "data", "text", "all_rows.jsonl"), encoding="utf-8")]
    clean_by_entry = collections.defaultdict(set)
    for r in rows_all:
        if r.get("clean"):
            clean_by_entry[r["entry"]].add(r["clean"])

    for e in (17336, 17636):
        buf = load(e)
        mine = []
        for n in P.parse_payload(buf):
            if n.kind != "xl":
                continue
            for row, cells in n.table.walk_rows():
                raw = dict(cells).get("text")
                if raw is None:
                    continue
                try:
                    raw.decode("utf-8")
                    enc = "utf-8"
                except UnicodeDecodeError:
                    enc = "cp932"
                mine.append(P.to_clean(raw, enc))
        mine = [t for t in mine if t.strip()]
        unique_cnt = 0
        examples = []
        for t in mine:
            hits = [ee for ee, ss in clean_by_entry.items() if ee != e and t in ss]
            if not hits:
                unique_cnt += 1
                if len(examples) < 10:
                    examples.append(t)
        print(f"#{e}: non-empty texts={len(mine)}  lines-not-found-elsewhere={unique_cnt}")
        print(f"   e.g. unique lines: {[x[:40] for x in examples]}")


if __name__ == "__main__":
    main()
