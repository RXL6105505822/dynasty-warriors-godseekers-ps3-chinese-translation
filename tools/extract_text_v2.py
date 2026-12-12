# -*- coding: utf-8 -*-
"""Extract XL19 text tables with strict validation (v2).

Same traversal as extract_text.py, but:
  - strict UTF-8 decode (no replacement chars)
  - rejects XL tables whose "strings" don't look like text (false positives in binary data)
  - records validated strings + table layout for rebuild
Outputs data/text/strings_v2.json, data/text/tables_v2.json
"""
import glob, json, os, re, struct, sys

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXTRACTED = os.path.join(PROJECT, "data", "extracted")
OUTDIR = os.path.join(PROJECT, "data", "text")
sys.path.insert(0, os.path.join(PROJECT, "tools"))
import ktgl
import xl19

LX = b"LX\x00\x13"
JA_RE = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff\uff00-\uffef]")
# allowed characters: printable ASCII, latin-1 supplement-ish, CJK, kana, fullwidth forms,
# general punctuation, CJK symbols, math symbols used in UI; newline and ESC sequences handled separately
ALLOWED_CTRL = {0x0A, 0x1B}


def looks_chunked_zlib(d):
    if len(d) < 16:
        return False
    cs, n, total = struct.unpack_from(">III", d, 0)
    return (cs >= 0x1000 and cs & (cs - 1) == 0 and 0 < n <= 4096
            and 0x100 <= total <= (1 << 30))


def find_xl_tables(buf, base=0, depth=0, out=None):
    if out is None:
        out = []
    if depth > 4 or not buf:
        return out
    if buf[:4] == LX:
        try:
            t = xl19.XLTable(buf)
            out.append((base, t))
        except Exception:
            pass
        return out
    if len(buf) >= 12:
        a, b, c = struct.unpack_from(">III", buf, 0)
        if a == 1 and b == 0x0C and c == len(buf) - 12:
            find_xl_tables(buf[12:], base + 12, depth + 1, out)
            return out
    if looks_chunked_zlib(buf):
        try:
            find_xl_tables(ktgl.decompress_chunked_zlib(buf, None), base, depth + 1, out)
        except Exception:
            pass
        return out
    if len(buf) >= 4:
        cnt = struct.unpack_from(">I", buf, 0)[0]
        if 0 < cnt <= 4096 and 4 + 8 * cnt <= len(buf):
            blocks = []
            for i in range(cnt):
                off, size = struct.unpack_from(">II", buf, 4 + 8 * i)
                if off + size > len(buf) or size < 16:
                    return out
                blocks.append((off, size))
            for off, size in blocks:
                find_xl_tables(buf[off:off + size], base + off, depth + 1, out)
    return out


def validate_char(ch):
    o = ord(ch)
    if o in ALLOWED_CTRL:
        return True
    if o < 0x20:
        return False
    if 0xE000 <= o <= 0xF8FF:  # private use
        return False
    # reject CJK compatibility / surrogate / noncharacters
    if o == 0xFFFD:
        return False
    return True


def table_text(t):
    """Return list of (row, field, rawstr, text) for validated strings, or None if table is not text."""
    strict = []
    total_nonempty = 0
    ja_count = 0
    for ri, fi, row, raw in t.strings():
        if not raw:
            continue
        total_nonempty += 1
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            return None
        if any(not validate_char(c) for c in text):
            return None
        if JA_RE.search(text.replace("\x1b", "")):
            ja_count += 1
        strict.append((ri, fi, row, raw, text))
    if not strict:
        return None
    # table must have a meaningful fraction of japanese-ish strings
    if ja_count < max(2, len(strict) // 3):
        return None
    # all string offsets must point after the row table
    rowoff = t.table_offset + t.sets * t.width
    for ri, fi, row, raw, text in strict:
        rel = row[fi][1]
        if rel == 0xFFFFFFFF:
            continue
        if t.table_offset + rel < rowoff:
            # strings inside the row table are suspicious
            return None
    return strict


def scan_entry(idx, path):
    d = open(path, "rb").read()
    tables = find_xl_tables(d)
    units, meta = [], []
    for bi, (boff, t) in enumerate(tables):
        try:
            strict = table_text(t)
        except Exception:
            strict = None
        if not strict:
            continue
        for ri, fi, row, raw, text in strict:
            units.append({
                "entry": idx, "table": bi, "boff": boff, "row": ri, "field": fi,
                "types": t.types, "width": t.width, "sets": t.sets,
                "table_offset": t.table_offset, "block_size": t.size,
                "rel": row[fi][1], "raw_len": len(raw), "text": text,
            })
        meta.append({
            "table": bi, "boff": boff, "types": t.types, "sets": t.sets,
            "width": t.width, "table_offset": t.table_offset,
            "block_size": t.size, "file_size": t.file_size,
            "text_fields": len(strict), "types_len": t.types_len,
        })
    return units, meta


def main():
    os.makedirs(OUTDIR, exist_ok=True)
    manifest = json.load(open(os.path.join(EXTRACTED, "manifest.json"), encoding="utf-8"))
    all_units, all_tables = [], []
    for ent in manifest:
        if ent["size"] == 0 or ent["size"] > (1 << 20):
            continue
        idx = ent["index"]
        try:
            units, meta = scan_entry(idx, os.path.join(EXTRACTED, f"{idx:05d}.bin"))
        except Exception as e:
            print("ERR", idx, e)
            continue
        if units:
            all_units.extend(units)
            all_tables.append({"entry": idx, "tables": meta})
    with open(os.path.join(OUTDIR, "strings_v2.json"), "w", encoding="utf-8") as f:
        json.dump(all_units, f, ensure_ascii=False)
    with open(os.path.join(OUTDIR, "tables_v2.json"), "w", encoding="utf-8") as f:
        json.dump(all_tables, f, ensure_ascii=False)
    print("entries:", len(all_tables), "tables:", sum(len(t['tables']) for t in all_tables))
    print("units:", len(all_units), "chars:", sum(len(u["text"]) for u in all_units))


if __name__ == "__main__":
    main()
