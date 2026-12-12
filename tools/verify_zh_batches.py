# -*- coding: utf-8 -*-
"""Check translation batch outputs: ids complete/unique, tokens, placeholders, kana leftovers."""
import json, os, re, sys, glob

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TR = os.path.join(PROJECT, "data", "translation")
TOKEN_RE = re.compile(r'\[(C[1-5]|R|A\d|btn:[^\]]*)\]')
PLACE_RE = re.compile(r'%%|%[-+ #0]*\d*(?:\.\d+)?[sdifuxX]')
KANA_RE = re.compile(r'[\u3041-\u30fa\u30fd-\u30ff]')   # exclude ・(U+30FB) middle dot


def main():
    scope = sys.argv[1] if len(sys.argv) > 1 else "entry1"
    man = json.load(open(os.path.join(TR, f"manifest_{scope}.json"), encoding="utf-8"))
    total_bad = 0
    done = 0
    total_lines = 0
    for b in man["batches"]:
        base = os.path.basename(b["file"]).replace(".jsonl", "")
        src_p = os.path.join(TR, "batches", base + ".jsonl")
        out_p = os.path.join(TR, "out", base + ".zh.jsonl")
        if not os.path.exists(out_p):
            print(f"[ -- ] {base}: no output yet")
            continue
        src = {}
        for l in open(src_p, encoding="utf-8"):
            r = json.loads(l)
            src[r["id"]] = r["text"]
        dst = {}
        dup = 0
        bad_parse = 0
        for l in open(out_p, encoding="utf-8"):
            l = l.strip()
            if not l:
                continue
            try:
                r = json.loads(l)
                if r["id"] in dst:
                    dup += 1
                dst[r["id"]] = r["zh"]
            except Exception:
                bad_parse += 1
        missing = sorted(set(src) - set(dst))
        extra = sorted(set(dst) - set(src))
        tok_bad, ph_bad, kana, empty = [], [], [], []
        for i, s in src.items():
            z = dst.get(i)
            if z is None:
                continue
            if sorted(t[0] for t in TOKEN_RE.findall(s)) != sorted(t[0] for t in TOKEN_RE.findall(z)):
                tok_bad.append(i)
            if sorted(PLACE_RE.findall(s)) != sorted(PLACE_RE.findall(z)):
                ph_bad.append(i)
            if KANA_RE.search(TOKEN_RE.sub("", z)):
                kana.append(i)
            if not z.strip():
                empty.append(i)
        bad = len(missing) + len(extra) + dup + bad_parse + len(tok_bad) + len(ph_bad)
        total_bad += bad
        done += 1
        total_lines += len(dst)
        flag = "OK " if bad == 0 else "BAD"
        print(f"[{flag}] {base}: lines={len(dst)}/{len(src)} missing={len(missing)} extra={len(extra)} "
              f"dup={dup} tok_bad={len(tok_bad)} ph_bad={len(ph_bad)} kana={len(kana)} empty={len(empty)}")
        if tok_bad[:5]:
            print("   tok_bad examples:", [src[i][:60] for i in tok_bad[:3]])
        if kana[:5]:
            print("   kana examples:", [dst[i][:60] for i in kana[:3]])
    print(f"\nfiles done={done}/{len(man['batches'])} lines={total_lines} total_bad={total_bad}")


if __name__ == "__main__":
    main()
