# -*- coding: utf-8 -*-
"""Extract all XL19 text tables and their strings from LINKDATA entries.

Traversal rules (empirically verified for this game):
  entry bytes
    - if wrapper {u32 1, u32 0x0C, u32 len}: payload = bytes[12:]
        - if payload begins with 'LX\\x00\\x13': single XL table
        - elif payload looks like chunked-zlib: inflate -> XL table(s)
        - else: container {u32 count, count * {u32 offset, u32 size}} of sub-blocks
                (offset relative to container start), each may be an XL table
    - elif begins with 'LX\\x00\\x13': single XL table
    - elif begins with {u32 count, count * {u32 offset,u32 size}}: container of XL tables
Output: data/text/strings.json  (all text units) and data/text/tables.json (table index)
"""
import glob, json, os, re, struct, sys

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXTRACTED = os.path.join(PROJECT, "data", "extracted")
OUTDIR = os.path.join(PROJECT, "data", "text")
sys.path.insert(0, os.path.join(PROJECT, "tools"))
import ktgl
import xl19

LX = b"LX\x00\x13"
ESC_RE = re.compile(rb"\x1b.")


def looks_chunked_zlib(d):
    if len(d) < 16:
        return False
    cs, n, total = struct.unpack_from(">III", d, 0)
    return (cs >= 0x1000 and cs & (cs - 1) == 0 and 0 < n <= 4096
            and 0x100 <= total <= (1 << 30))


def find_xl_tables(buf, base=0, depth=0, out=None):
    """Recursively locate XL tables in buf; append (abs_offset, XLTable) to out."""
    if out is None:
        out = []
    if depth > 4 or not buf:
        return out
    # direct XL table
    if buf[:4] == LX:
        try:
            t = xl19.XLTable(buf)
            out.append((base, t))
        except Exception:
            pass
        return out
    # wrapper
    if len(buf) >= 12:
        a, b, c = struct.unpack_from(">III", buf, 0)
        if a == 1 and b == 0x0C and c == len(buf) - 12:
            find_xl_tables(buf[12:], base + 12, depth + 1, out)
            return out
    # chunked zlib
    if looks_chunked_zlib(buf):
        try:
            raw = ktgl.decompress_chunked_zlib(buf, None)
            find_xl_tables(raw, base, depth + 1, out)
        except Exception:
            pass
        return out
    # container {count, count * (offset,size)} with offsets relative to buffer start
    if len(buf) >= 4:
        cnt = struct.unpack_from(">I", buf, 0)[0]
        if 0 < cnt <= 4096 and 4 + 8 * cnt <= len(buf):
            ok = True
            blocks = []
            for i in range(cnt):
                off, size = struct.unpack_from(">II", buf, 4 + 8 * i)
                if off + size > len(buf) or size < 16:
                    ok = False
                    break
                blocks.append((off, size))
            if ok:
                for off, size in blocks:
                    find_xl_tables(buf[off:off + size], base + off, depth + 1, out)
                return out
    return out


def scan_entry(idx, path):
    d = open(path, "rb").read()
    tables = find_xl_tables(d)
    units = []
    meta = []
    for bi, (boff, t) in enumerate(tables):
        has_text = False
        try:
            for ri, fi, row, s in t.strings():
                if not s:
                    continue
                try:
                    st = s.decode("utf-8")
                except UnicodeDecodeError:
                    st = s.decode("utf-8", "replace")
                if not re.search(r"[\u3040-\u30ff\u4e00-\u9fff\uff00-\uffef]", st):
                    continue
                has_text = True
                units.append({
                    "entry": idx, "table": bi, "boff": boff, "row": ri, "field": fi,
                    "types": t.types, "width": t.width, "sets": t.sets,
                    "table_offset": t.table_offset, "block_size": t.size,
                    "rel": row[fi][1], "text": st,
                })
            meta.append({
                "table": bi, "boff": boff, "types": t.types, "sets": t.sets,
                "width": t.width, "table_offset": t.table_offset,
                "block_size": t.size, "file_size": t.file_size, "has_text": has_text,
            })
        except Exception as e:
            meta.append({"table": bi, "boff": boff, "error": str(e)})
    return units, meta


def main():
    os.makedirs(OUTDIR, exist_ok=True)
    manifest = json.load(open(os.path.join(EXTRACTED, "manifest.json"), encoding="utf-8"))
    all_units = []
    all_tables = []
    for ent in manifest:
        if ent["size"] == 0 or ent["size"] > (1 << 20):
            continue
        idx = ent["index"]
        path = os.path.join(EXTRACTED, f"{idx:05d}.bin")
        try:
            units, meta = scan_entry(idx, path)
        except Exception as e:
            print("ERR", idx, e)
            continue
        if units:
            all_units.extend(units)
            all_tables.append({"entry": idx, "tables": meta})
        if idx % 2000 == 0:
            print(idx, len(all_units), flush=True)
    with open(os.path.join(OUTDIR, "strings.json"), "w", encoding="utf-8") as f:
        json.dump(all_units, f, ensure_ascii=False)
    with open(os.path.join(OUTDIR, "tables.json"), "w", encoding="utf-8") as f:
        json.dump(all_tables, f, ensure_ascii=False)
    chars = sum(len(u["text"]) for u in all_units)
    print("entries with text:", len(all_tables))
    print("tables:", sum(len(t["tables"]) for t in all_tables))
    print("text units:", len(all_units), "chars:", chars)


if __name__ == "__main__":
    main()
