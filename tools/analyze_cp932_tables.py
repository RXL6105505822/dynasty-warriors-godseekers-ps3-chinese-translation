# -*- coding: utf-8 -*-
"""Deep analysis of the two cp932 LINKDATA text entries (#17336, #17636)."""
import json, sys, os, collections

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PROJ, "tools"))
import ktgl
import parse_text_container as P

OUT = os.path.join(PROJ, "data", "analysis", "cp932-tables")
os.makedirs(OUT, exist_ok=True)
TARGETS = [17336, 17636]
rows_all = [json.loads(l) for l in open(os.path.join(PROJ, "data", "text", "all_rows.jsonl"), encoding="utf-8")]
ENT = ktgl.load_entries()
clean_by_entry = collections.defaultdict(set)
for r in rows_all:
    if r.get("clean"):
        clean_by_entry[r["entry"]].add(r["clean"])


def payload(entry):
    return open(os.path.join(PROJ, "data", "extracted", f"{entry:05d}.bin"), "rb").read()


def analyze(entry):
    buf = payload(entry)
    rec = ENT[entry]
    print("=" * 110)
    print(f"ENTRY #{entry}: idx offset={rec.offset:#x} inflated={rec.inflated} stored={rec.stored} comp={rec.compressed}")
    print(f"  payload={len(buf)} head={buf[:24].hex()}")
    nodes = list(P.parse_payload(buf))
    print("  nodes:", [(n.kind, list(map(str, n.path))) for n in nodes])
    tables = [n for n in nodes if n.kind == "xl"]
    out_lines = []
    stats = collections.Counter()
    rel = collections.Counter()
    rel_entries = collections.defaultdict(set)
    for n in tables:
        t = n.table
        path = "/".join(map(str, n.path))
        names = P.LAYOUTS.get(tuple(t.opcodes), tuple(f"col{i}" for i in range(len(t.opcodes))))
        print(f"\n  XL {path}: version={t.version} file_size={t.file_size} type_count={t.types} "
              f"sets={t.sets} width={t.width} table_offset={t.table_offset} data_offset={t.data_offset} "
              f"table_size={t.table_size} opcodes={t.opcodes} names={names}")
        for row, cells in t.walk_rows():
            nums = [(nm, v) for nm, v in cells if nm != "text"]
            raw = dict(cells).get("text")
            line = {"path": path, "row": row, "nums": nums}
            if raw is None:
                stats["empty"] += 1
                line["raw"] = None
                line["text"] = None
            else:
                try:
                    utf8 = raw.decode("utf-8")
                    utf8_ok = True
                except UnicodeDecodeError:
                    utf8, utf8_ok = None, False
                try:
                    cp932 = raw.decode("cp932")
                    cp932_ok = True
                except UnicodeDecodeError:
                    cp932, cp932_ok = None, False
                clean = P.to_clean(raw, "utf-8" if utf8_ok else "cp932")
                stats["text"] += 1
                stats["utf8_ok"] += int(utf8_ok)
                stats["cp932_ok"] += int(cp932_ok)
                line.update({"raw": raw.hex(), "utf8_ok": utf8_ok, "cp932_ok": cp932_ok,
                             "cp932": cp932, "clean": clean})
                # duplicate relation
                hits = [e for e, texts in clean_by_entry.items() if e != entry and clean in texts]
                if hits:
                    stats["dup_known"] += 1
                    for e in hits:
                        rel[e] += 1
                        rel_entries[e].add(clean)
            out_lines.append(line)
            if row < 5:
                print("   ", json.dumps(line, ensure_ascii=False)[:240])
    print(f"\n  encoding stats: {dict(stats)}")
    print(f"  duplicate relations: {rel.most_common(20)}")
    print(f"  example duplicates: {[(e, list(v)[:3]) for e, v in list(rel_entries.items())[:5]]}")
    with open(os.path.join(OUT, f"entry{entry}_rows.jsonl"), "w", encoding="utf-8") as f:
        for line in out_lines:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
    return {"stats": dict(stats), "rel": dict(rel.most_common(50))}


def neighbours():
    print("\n" + "=" * 110)
    print("NEIGHBOUR SURVEY (entry: rows, encodings, first text)")
    for e in list(range(17325, 17345)) + list(range(17625, 17650)):
        if e not in ENT:
            continue
        rows = [r for r in rows_all if r["entry"] == e]
        enc = collections.Counter(r.get("encoding") for r in rows)
        sample = next((r["clean"] for r in rows if r.get("clean")), "")
        rec = ENT[e]
        print(f"  #{e}: idx_off={rec.offset:#x} infl={rec.inflated} comp={rec.compressed} rows={len(rows)} enc={dict(enc)} sample={sample[:60]!r}")


if __name__ == "__main__":
    rep = {}
    for e in TARGETS:
        rep[e] = analyze(e)
    neighbours()
    with open(os.path.join(OUT, "report.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    print("\nsaved", OUT)
