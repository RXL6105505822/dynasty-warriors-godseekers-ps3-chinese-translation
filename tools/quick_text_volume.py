# -*- coding: utf-8 -*-
"""Quick text volume estimate: only processes 'wrapper' entries (u32 1, u32 0x0C, u32 len).

For each wrapper entry: unwrap payload, decompress inner chunked zlib if present, then
extract Japanese text runs and count characters. Also reports LX block count.
Output: data/analysis/text_volume_quick.json
"""
import glob, json, os, re, struct, sys

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXTRACTED = os.path.join(PROJECT, "data", "extracted")
OUT = os.path.join(PROJECT, "data", "analysis", "text_volume_quick.json")
sys.path.insert(0, os.path.join(PROJECT, "tools"))
import ktgl

RUN = re.compile(rb'(?:[\xe3-\xe9][\x80-\xbf]{2})+')
JA = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff\uff00-\uffef]")


def text_chars(buf):
    chars = 0
    for m in RUN.finditer(buf):
        s = m.group().decode("utf-8", "ignore")
        chars += len(JA.findall(s))
    return chars


def unwrap(idx, d):
    a, b, c = struct.unpack_from(">III", d, 0)
    if not (a == 1 and b == 0x0C and c == len(d) - 12):
        return None
    payload = d[12:]
    layers = [payload]
    cs, n, total = struct.unpack_from(">III", payload, 0) if len(payload) >= 12 else (0, 0, 0)
    if cs >= 0x1000 and cs & (cs - 1) == 0 and 0 < n <= 4096 and 0x100 <= total <= (1 << 30):
        try:
            raw = ktgl.decompress_chunked_zlib(payload, None)
            layers.append(raw)
        except Exception:
            pass
    return layers


def main():
    rows = []
    for p in glob.glob(os.path.join(EXTRACTED, "*.bin")):
        idx = int(os.path.basename(p).split(".")[0])
        with open(p, "rb") as f:
            head = f.read(12)
        if len(head) < 12:
            continue
        a, b, c = struct.unpack(">III", head)
        size = os.path.getsize(p)
        if not (a == 1 and b == 0x0C and c == size - 12):
            continue
        d = open(p, "rb").read()
        layers = unwrap(idx, d) or []
        chars = sum(text_chars(x) for x in layers)
        lx = sum(x.count(b"LX\x00\x13") for x in layers)
        rows.append({"index": idx, "size": size, "layers": len(layers), "lx": lx, "chars": chars})
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(rows, f)
    rows.sort(key=lambda r: r["index"])
    print(f"wrapper entries: {len(rows)}")
    print(f"total chars: {sum(r['chars'] for r in rows)}")
    print(f"total LX blocks: {sum(r['lx'] for r in rows)}")
    print("top 20 by chars:")
    for r in sorted(rows, key=lambda r: -r["chars"])[:20]:
        print(f"  #{r['index']:5d} size={r['size']:8d} chars={r['chars']:7d} lx={r['lx']}")


if __name__ == "__main__":
    main()
