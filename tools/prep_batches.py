# -*- coding: utf-8 -*-
"""Prepare translation worklist + batches for a given scope of LINKDATA text entries.

Input : data/text/all_rows.jsonl (export_all_text.py output)
Output: data/translation/
  worklist_<scope>.jsonl   unique strings: {"id","text","count"}
  rows_<scope>.json        map unique id -> list of [entry, path, row]
  batches/<scope>_<nnn>.jsonl
  manifest_<scope>.json
Filters out (keep original Japanese):
  - empty / whitespace-only
  - pure katakana / ASCII strings (name readings, internal ids like スキル２０９, シナリオ１９)
  - development placeholders (予備NNの説明が入ります, ゲームヘルプNNが入ります, 攻撃タイプNNN...)
"""
import argparse, json, os, re, sys

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTDIR = os.path.join(PROJECT, "data", "translation")

KATA_RE = re.compile(r'^[\u3000-\u30ff\u30fc0-9０-９A-Za-z\s\-<>/%!?.,、。…・「」：:；;（）()\[\]【】〜~＋+=$#@*&^_|\\]*$')
PLACEHOLDER_RE = re.compile(
    r'(説明が入ります|が入ります|予備[0-9０-９]+|スキル[0-9０-９]+$|シナリオ[0-9０-９]+$'
    r'|ステージ[0-9０-９]+$|攻撃タイプ|ゲームヘルプ[0-9０-９]+|ヘルプ[0-9０-９]+'
    r'|DLC|ダミー|テスト|仮データ|内部ラベル)'
)


def scope_filter(entry, args):
    if args.entries:
        return entry in args.entries
    if args.scope == "entry1":
        return entry == 1
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scope", default="entry1")
    ap.add_argument("--entries", default="", help="comma separated entry indexes (overrides scope)")
    ap.add_argument("--batch-chars", type=int, default=6000)
    ap.add_argument("--max-rows", type=int, default=0, help="limit worklist rows (0 = all)")
    args = ap.parse_args()
    if args.entries:
        args.entries = [int(x) for x in args.entries.split(",")]

    os.makedirs(os.path.join(OUTDIR, "batches"), exist_ok=True)
    rows = [json.loads(l) for l in open(os.path.join(PROJECT, "data", "text", "all_rows.jsonl"), encoding="utf-8")]

    uniq = {}          # clean text -> id
    order = []
    id_rows = {}
    skipped = {"empty": 0, "kata": 0, "placeholder": 0}
    for r in rows:
        if not scope_filter(r["entry"], args):
            continue
        text = (r.get("clean") or "").strip()
        if not text:
            skipped["empty"] += 1
            continue
        if KATA_RE.match(text):
            skipped["kata"] += 1
            continue
        if PLACEHOLDER_RE.search(text):
            skipped["placeholder"] += 1
            continue
        if text not in uniq:
            uniq[text] = len(order)
            order.append(text)
            id_rows[uniq[text]] = []
        id_rows[uniq[text]].append([r["entry"], r["path"], r["row"]])

    if args.max_rows:
        order = order[:args.max_rows]
        id_rows = {i: id_rows[i] for i in range(len(order))}

    # split into batches by char budget
    batches = []
    cur, cur_chars = [], 0
    for i, text in enumerate(order):
        cur.append(i)
        cur_chars += len(text)
        if cur_chars >= args.batch_chars:
            batches.append(cur)
            cur, cur_chars = [], 0
    if cur:
        batches.append(cur)

    scope = args.scope
    base = f"{scope}"
    with open(os.path.join(OUTDIR, f"worklist_{base}.jsonl"), "w", encoding="utf-8") as f:
        for i, text in enumerate(order):
            f.write(json.dumps({"id": i, "text": text, "count": len(id_rows[i])}, ensure_ascii=False) + "\n")
    with open(os.path.join(OUTDIR, f"rows_{base}.json"), "w", encoding="utf-8") as f:
        json.dump({str(i): id_rows[i] for i in id_rows}, f, ensure_ascii=False)

    manifest = {"scope": scope, "unique": len(order),
                "chars": sum(len(t) for t in order), "skipped": skipped,
                "batches": []}
    for bi, ids in enumerate(batches):
        path = os.path.join(OUTDIR, "batches", f"{base}_{bi:03d}.jsonl")
        with open(path, "w", encoding="utf-8") as f:
            for i in ids:
                f.write(json.dumps({"id": i, "text": order[i]}, ensure_ascii=False) + "\n")
        manifest["batches"].append({"file": os.path.relpath(path, OUTDIR), "rows": len(ids),
                                    "chars": sum(len(order[i]) for i in ids)})
    with open(os.path.join(OUTDIR, f"manifest_{base}.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    print(json.dumps({k: v for k, v in manifest.items() if k != "batches"}, ensure_ascii=False))
    print("batches:", len(manifest["batches"]))
    for b in manifest["batches"]:
        print(" ", b)


if __name__ == "__main__":
    main()
