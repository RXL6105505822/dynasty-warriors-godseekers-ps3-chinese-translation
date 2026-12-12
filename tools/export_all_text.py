# -*- coding: utf-8 -*-
"""Export all translatable text rows (with location) to JSONL/TSV using the reference parser.

Output rows (JSONL): entry, node path, row, row_id, encoding, text (raw decoded), clean
(control codes as tokens), annotated, fields, and table header info.
"""
import json, os, re, sys

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXTRACTED = os.path.join(PROJECT, "data", "extracted")
OUTDIR = os.path.join(PROJECT, "data", "text")
sys.path.insert(0, os.path.join(PROJECT, "tools"))
import parse_text_container as P

JA = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff\uff00-\uffef]")


def main():
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else (1 << 20)
    manifest = json.load(open(os.path.join(EXTRACTED, "manifest.json"), encoding="utf-8"))
    rows = []
    for ent in manifest:
        size = ent["size"]
        if size == 0 or size > limit:
            continue
        idx = ent["index"]
        buf = open(os.path.join(EXTRACTED, f"{idx:05d}.bin"), "rb").read()
        try:
            nodes = list(P.parse_payload(buf))
        except Exception as e:
            print("ERR", idx, e, file=sys.stderr)
            continue
        for node in nodes:
            if node.kind != "xl":
                continue
            t = node.table
            for row, cells in t.walk_rows():
                text = None
                other = {}
                for col, val in cells:
                    if col == "text":
                        text = val
                    else:
                        other[col] = val
                if text is None:
                    continue
                decoded, enc = P.decode_text(text)
                if not JA.search(decoded):
                    continue
                clean = P.to_clean(text, enc)
                rows.append({
                    "entry": idx,
                    "path": node.path,
                    "row": row,
                    "encoding": enc,
                    "fields": other,
                    "text": decoded,
                    "clean": clean,
                    "annotated": P.annotate(text, enc),
                    "table": {
                        "size": node.size, "types": t.types, "sets": t.sets,
                        "width": t.width, "data_offset": t.data_offset,
                        "opcodes": t.opcodes,
                    },
                })
        if idx % 2000 == 0:
            print(idx, len(rows), file=sys.stderr, flush=True)
    os.makedirs(OUTDIR, exist_ok=True)
    with open(os.path.join(OUTDIR, "all_rows.jsonl"), "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    chars = sum(len(r["text"]) for r in rows)
    print(f"rows={len(rows)} chars={chars}")
    # TSV for CAT tools
    with open(os.path.join(OUTDIR, "all_rows.tsv"), "w", encoding="utf-8", newline="") as f:
        f.write("entry\tpath\trow\trow_id\tencoding\tannotated\tclean\n")
        for r in rows:
            path = "/".join(str(p) for p in r["path"])
            rid = r["fields"].get("id", "")
            f.write(f"{r['entry']}\t{path}\t{r['row']}\t{rid}\t{r['encoding']}\t{r['annotated']}\t{r['clean']}\n")


if __name__ == "__main__":
    main()
