# -*- coding: utf-8 -*-
"""Search for tables that reference LINKDATA entry indices (17107.., 17336/17337, 17636/17637)."""
import sys, os, struct, json

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXT = os.path.join(PROJ, "data", "extracted")
OUT = os.path.join(PROJ, "data", "analysis", "cp932-tables")


def pat(*vals, fmt=">I"):
    return b"".join(struct.pack(fmt, v) for v in vals)


PAIRS = {
    "obj_17107_17108": pat(17107, 17108),
    "obj_17107_seq": pat(17107, 17108, 17109, 17110),
    "battle_17337_17338": pat(17337, 17338),
    "battle_17337_seq": pat(17336, 17337, 17338, 17339),
    "17636_17637": pat(17636, 17637),
    "17636_17637_17638": pat(17636, 17637, 17638),
    "sys_16732_16733": pat(16732, 16733),
    "story_21268_21269": pat(21268, 21269),
    "tut_17037_17038": pat(17037, 17038),
}


def main():
    results = {}
    for fn in sorted(os.listdir(EXT)):
        if not fn.endswith(".bin"):
            continue
        e = int(fn.split(".")[0])
        data = open(os.path.join(EXT, fn), "rb").read()
        for name, p in PAIRS.items():
            start = 0
            while True:
                i = data.find(p, start)
                if i < 0:
                    break
                results.setdefault(name, []).append((e, i))
                start = i + 1
    for name, hits in sorted(results.items()):
        dedup = {}
        for e, i in hits:
            dedup.setdefault(e, []).append(i)
        print(f"{name}: {len(hits)} hits in {len(dedup)} files -> {[(e, v[:4]) for e, v in list(dedup.items())[:8]]}")
    json.dump({k: [(e, i) for e, i in v] for k, v in results.items()},
              open(os.path.join(OUT, "entry_refs.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
