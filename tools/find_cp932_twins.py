# -*- coding: utf-8 -*-
"""Find UTF-8 twins of the two cp932 tables (#17336, #17636) and identify their stage."""
import json, sys, os, collections

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PROJ, "tools"))
import parse_text_container as P
import ktgl

EXTRACT = os.path.join(PROJ, "data", "extracted")
OUT = os.path.join(PROJ, "data", "analysis", "cp932-tables")


def table_contents(entry):
    """Return dict path -> list of (row, clean_text) using the table's own encoding detection."""
    buf = open(os.path.join(EXTRACT, f"{entry:05d}.bin"), "rb").read()
    out = {}
    for n in P.parse_payload(buf):
        if n.kind != "xl":
            continue
        path = "/".join(map(str, n.path))
        items = []
        for row, cells in n.table.walk_rows():
            raw = dict(cells).get("text")
            if raw is None:
                continue
            enc = "utf-8"
            try:
                raw.decode("utf-8")
            except UnicodeDecodeError:
                enc = "cp932"
            items.append((row, P.to_clean(raw, enc)))
        out[path] = items
    return out


def similarity(entry_a_content, entry_b_content):
    """Compare same-named tables by multiset of clean texts."""
    score = collections.Counter()
    total = 0
    for path, items in entry_a_content.items():
        a = [t for _, t in items]
        b = [t for _, t in entry_b_content.get(path, [])]
        total += len(a)
        cnt_a, cnt_b = collections.Counter(a), collections.Counter(b)
        score["same"] += sum((cnt_a & cnt_b).values())
    return score["same"], total


def main():
    c17336 = table_contents(17336)
    c17636 = table_contents(17636)
    print("17336 tables:", {p: len(v) for p, v in c17336.items()})
    print("17636 tables:", {p: len(v) for p, v in c17636.items()})

    # ---- find best objective twin for 17336 ----
    print("\n=== #17336 vs objective entries (17107-17313) ===")
    best = []
    for e in range(17107, 17314):
        try:
            c = table_contents(e)
        except Exception:
            continue
        if "0/0" not in c:
            continue
        s, t = similarity(c17336, c)
        best.append((s / max(1, t), s, t, e))
    best.sort(reverse=True)
    for r in best[:10]:
        print(f"  #{r[3]}: same={r[1]}/{r[2]} ratio={r[0]:.3f}")

    # detailed diff with best
    top = best[0][3]
    print(f"\n  --- detail vs #{top} (rows per table) ---")
    ct = table_contents(top)
    for path in c17336:
        a = [t for _, t in c17336[path]]
        b = [t for _, t in ct.get(path, [])]
        same = sum((collections.Counter(a) & collections.Counter(b)).values())
        print(f"    {path}: 17336={len(a)} top={len(b)} same={same}")
    for path in c17336:
        a = [t for _, t in c17336[path]]
        b = [t for _, t in ct.get(path, [])]
        diff = [(x, y) for x, y in zip(a, b) if x != y][:5]
        print(f"    {path} first diffs: {diff}")

    # ---- find best battle-event twin for 17636 ----
    print("\n=== #17636 vs battle-event entries (17337-17613) ===")
    best2 = []
    for e in range(17337, 17614):
        try:
            c = table_contents(e)
        except Exception:
            continue
        if not c:
            continue
        s, t = similarity(c17636, c)
        best2.append((s / max(1, t), s, t, e))
    best2.sort(reverse=True)
    for r in best2[:10]:
        print(f"  #{r[3]}: same={r[1]}/{r[2]} ratio={r[0]:.3f}")
    top2 = best2[0][3]
    print(f"\n  --- detail vs #{top2} ---")
    ct2 = table_contents(top2)
    a = [t for _, t in c17636.get("0/zlib", [])]
    b = [t for _, t in ct2.get("0/zlib", [])]
    print(f"    17636 rows={len(a)} twin rows={len(b)} same={sum((collections.Counter(a)&collections.Counter(b)).values())}")
    diff = [(x, y) for x, y in zip(a, b) if x != y]
    print(f"    differing rows: {len(diff)}")
    for x, y in diff[:10]:
        print(f"      cp932: {x[:60]!r}")
        print(f"      utf8 : {y[:60]!r}")

    print("\n=== 17336 content overview by table ===")
    for path, items in c17336.items():
        print(f"  table {path}: {len(items)} rows, first 8: {[t[:30] for _, t in items[:8]]}")
        print(f"    last 5: {[t[:40] for _, t in items[-5:]]}")

    print("\n=== 17636 content overview ===")
    for path, items in c17636.items():
        print(f"  table {path}: {len(items)} rows, first 12:")
        for row, t in items[:12]:
            print(f"    row{row}: {t[:70]!r}")
        print(f"    last 5: {[t[:50] for _, t in items[-5:]]}")


if __name__ == "__main__":
    main()
