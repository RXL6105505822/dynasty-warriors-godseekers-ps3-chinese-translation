# -*- coding: utf-8 -*-
"""Map S (stage-data) and D (dialogue) text entries to their stage/chapter by message keywords."""
import sys, os, collections

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PROJ, "tools"))
import parse_text_container as P

EXT = os.path.join(PROJ, "data", "extracted")
KWS = ["黄巾", "汜水関", "虎牢関", "洛陽", "董卓", "袁紹", "袁術", "曹操", "劉備", "孫堅",
       "呂布", "長安", "徐州", "官渡", "赤壁", "江東", "成都", "漢中", "合肥", "樊城", "夷陵",
       "許昌", "下邳", "寿春", "南陽", "荊州", "冀州", "幽州", "華雄", "張角", "董白"]


def tables(entry):
    buf = open(os.path.join(EXT, f"{entry:05d}.bin"), "rb").read()
    out = {}
    for n in P.parse_payload(buf):
        if n.kind != "xl":
            continue
        path = "/".join(map(str, n.path))
        texts = []
        for row, cells in n.table.walk_rows():
            raw = dict(cells).get("text")
            if raw is None:
                continue
            try:
                raw.decode("utf-8")
                enc = "utf-8"
            except UnicodeDecodeError:
                enc = "cp932"
            texts.append(P.to_clean(raw, enc))
        out[path] = texts
    return out


def main():
    print("=== S entries (stage data) ===")
    for e in list(range(17037, 17078)) + list(range(17107, 17176)) + list(range(17237, 17261)) + list(range(17307, 17314)):
        ts = tables(e).get("0/0", [])
        joined = " ".join(ts)
        cnt = {k: joined.count(k) for k in KWS if joined.count(k)}
        topics = []
        for k in ["弩砲", "衝車", "投石機", "兵站", "兵糧", "奇襲", "火計", "伏兵", "開門"]:
            if k in joined:
                topics.append(k)
        print(f"  #{e}: msgs={len([t for t in ts if t.strip()])} kw={cnt} topics={topics}")
    print("\n=== D entries (dialogue) ===")
    for e in list(range(17337, 17378)) + list(range(17410, 17476)) + list(range(17537, 17561)) + list(range(17607, 17614)):
        ts = tables(e).get("0/zlib", [])
        joined = " ".join(ts)
        cnt = {k: joined.count(k) for k in KWS if joined.count(k)}
        # first line as hint
        first = next((t for t in ts if t.strip()), "")[:40]
        print(f"  #{e}: lines={len([t for t in ts if t.strip()])} kw={cnt} first={first!r}")


if __name__ == "__main__":
    main()
