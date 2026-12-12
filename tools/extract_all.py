# -*- coding: utf-8 -*-
"""Extract every non-empty LINKDATA entry to data/extracted/<index>.bin and write a manifest.

Usage: py -3 extract_all.py [--out DIR]
"""
import argparse, hashlib, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ktgl

PROJECT = ktgl.PROJECT


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(PROJECT, "data", "extracted"))
    args = ap.parse_args()
    outdir = args.out
    os.makedirs(outdir, exist_ok=True)
    ents = ktgl.load_entries()
    manifest = []
    t0 = time.time()
    with open(ktgl.BIN, "rb") as f:
        for n, ent in enumerate(ents):
            path = os.path.join(outdir, f"{ent.index:05d}.bin")
            if ent.inflated == 0:
                manifest.append({"index": ent.index, "offset": ent.offset, "size": 0,
                                 "stored": 0, "compressed": ent.compressed, "sha1": None})
                continue
            exists = os.path.exists(path) and os.path.getsize(path) == ent.inflated
            if exists:
                d = None
                sha1 = hashlib.sha1(open(path, "rb").read()).hexdigest()
            else:
                d = ktgl.read_entry(f, ent)
                sha1 = hashlib.sha1(d).hexdigest()
                with open(path, "wb") as fo:
                    fo.write(d)
            manifest.append({"index": ent.index, "offset": ent.offset, "size": ent.inflated,
                             "stored": ent.stored, "compressed": ent.compressed, "sha1": sha1})
            if n % 1000 == 0:
                print(f"progress {n}/{len(ents)} {time.time()-t0:.0f}s", flush=True)
    with open(os.path.join(outdir, "manifest.json"), "w", encoding="utf-8") as fo:
        json.dump(manifest, fo)
    print(f"done: {len(ents)} entries, {time.time()-t0:.0f}s -> {outdir}")


if __name__ == "__main__":
    main()
