# -*- coding: utf-8 -*-
"""Locate the game font (G1T glyph atlas) and its character table in LINKDATA entries.

Usage (Python 3 via `py -3`):
    py -3 tools/find_font.py tags      # quick: 4-byte magic histogram over all entries
    py -3 tools/find_font.py hunt      # fast: G1T group parse + magic/string hunt  -> data/font/hunt.json
    py -3 tools/find_font.py fontscan  # scan for G1N (KTGL font) resources            -> data/font/fonts.json
    py -3 tools/find_font.py tscan     # heavy: strict UTF8TBL char-table scan         -> data/font/char_table_scan.json
    py -3 tools/find_font.py textchars # character set used by the game text           -> data/font/text_charset.json
    py -3 tools/find_font.py jis0213   # enumerate JIS X 0213:2004                      -> data/font/charset_jisx0213.json
    py -3 tools/find_font.py coverage  # JIS X 0213 vs GB2312 / common 3500 / sample text -> coverage.json, substitutes.json
    py -3 tools/find_font.py report    # assemble evidence                             -> data/font/report.json

Verified format notes (data + Cethleann sources):
- G1T (KTGL Texture Group), big-endian in this PS3 build:
      u32 magic "G1TG"; u32 version (ASCII digits, "0060"=60); u32 file_size;
      u32 table_offset; u32 texture_count; u32 system (1=PS3); u32 unknown;
      u32 usage[count]; pad; u32 offset[count] (relative to table_offset);
      per texture: u8 packed_info(low nibble?/high nibble mips), u8 type, u8 packed_dims
                   (low nibble=log2 w, high nibble=log2 h), u8 x4, u8 extra_version,
                   optional u32 extra_size + extra, then PS3-tiled image data.
- UTF8TBL character table (Cethleann/Text/UTF8TBL.cs): each char occupies 4 bytes =
  the char's UTF-8 bytes REVERSED and NUL-padded.  'あ'(E3 81 82) -> 82 81 E3 00,
  'A' -> 41 00 00 00, 'é'(C3 A9) -> A9 C3 00 00, '𠀋'(F0 A0 80 8B) -> 8B 80 A0 F0.
"""
import argparse
import json
import os
import re
import struct
import sys
import time
from collections import Counter

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXTRACTED = os.path.join(PROJECT, "data", "extracted")
MANIFEST = os.path.join(EXTRACTED, "manifest.json")
OUTDIR = os.path.join(PROJECT, "data", "font")
HUNT_JSON = os.path.join(OUTDIR, "hunt.json")
TSCAN_JSON = os.path.join(OUTDIR, "char_table_scan.json")
CHARSET_JSON = os.path.join(OUTDIR, "charset.json")
REPORT_JSON = os.path.join(OUTDIR, "report.json")

# magics / strings worth hunting for in every entry (as found in this big-endian build)
HUNT_MAGICS = [
    b"G1TG", b"GT1G", b"G1N_", b"G1H_", b"G1C\x00", b"G1V", b"G1L_",
    b"KSHL", b"KSCL", b"KSLT", b"KPS_", b"ECB\x00", b"ecb\x00",
    b"OTTO", b"ttcf", b"wOFF", b"ttf", b"\x00\x01\x00\x00",
    b"font", b"Font", b"FONT", b"Fnt", b"glyph", b"Glyph", b"GLYPH",
    b"UTF8", b"utf8", b"char", b"Char", b"CHR", b"charset", b"CharSet",
    b"msg", b"MSG", b"KTSL", b"KTSR",
]
HUNT_STRS = [b"STD-PtTm", b"PtTm", b"FontData", b"fontdata", b"CharTbl", b"char_tbl"]

PS3_FMT_BPPx8 = {}
for _f in (0x0, 0x1, 0x2, 0x3, 0x4, 0x9, 0xA):
    PS3_FMT_BPPx8[_f] = 32
for _f in (0xB, 0xD, 0xF):
    PS3_FMT_BPPx8[_f] = 8
for _f in (0x34, 0x36):
    PS3_FMT_BPPx8[_f] = 16
for _f in (0x6, 0x10, 0x3C, 0x3D, 0x56, 0x59, 0x5C, 0x60, 0x63):
    PS3_FMT_BPPx8[_f] = 4
for _f in (0x7, 0x8, 0x12, 0x5B, 0x5D, 0x5E, 0x5F, 0x62, 0x64, 0x65, 0x66, 0x6F):
    PS3_FMT_BPPx8[_f] = 8

# format families for human-readable guesses
def ps3_format_name(t):
    if t in (0x0, 0x1, 0x2, 0x3, 0x4, 0x9, 0xA):
        return "RGBA8/32bpp"
    if t in (0xB, 0xD, 0xF):
        return "A8/L8/8bpp"
    if t in (0x34, 0x36):
        return "16bpp"
    if t in (0x6, 0x10, 0x3C, 0x3D, 0x56, 0x59, 0x5C, 0x60, 0x63):
        return "DXT1/BC1-like 4bpp"
    if t in (0x7, 0x8, 0x12, 0x5B, 0x5D, 0x5E, 0x5F, 0x62, 0x64, 0x65, 0x66, 0x6F):
        return "DXT5/BC3-like 8bpp"
    return f"unknown type {t:#x}"


def load_manifest():
    with open(MANIFEST, "r", encoding="utf-8") as f:
        return json.load(f)


def entry_path(index):
    return os.path.join(EXTRACTED, f"{index:05d}.bin")


def iter_entries():
    for e in load_manifest():
        if e["size"] == 0:
            continue
        try:
            with open(entry_path(e["index"]), "rb") as f:
                data = f.read()
        except FileNotFoundError:
            continue
        yield e, data


def decode_version(v_be):
    raw = struct.pack(">I", v_be)
    if all(0x30 <= b <= 0x39 for b in raw):
        return int(raw.decode("ascii"))
    return None


def parse_g1t_at(data, pos, endian=">"):
    if pos + 28 > len(data):
        return None
    magic = data[pos:pos + 4]
    if magic == b"G1TG":
        endian = ">"
    elif magic == b"GT1G":
        endian = "<"
    else:
        return None
    try:
        version, file_size, table_offset, count, system, unk = struct.unpack_from(
            endian + "IIIIII", data, pos + 4)
    except struct.error:
        return None
    out = {
        "pos": pos, "endian": endian, "magic": magic.decode("latin1"),
        "version": decode_version(version), "version_raw": f"{version:08x}",
        "file_size": file_size, "table_offset": table_offset,
        "texture_count": count, "system": system,
        "system_name": "PS3" if system == 1 else str(system),
        "textures": [], "warnings": [],
    }
    if count > 64 or table_offset > len(data) - pos or 28 > table_offset:
        out["warnings"].append(f"implausible table_offset/count ({table_offset}/{count})")
        return out
    try:
        usages = list(struct.unpack_from(endian + f"{count}I", data, pos + 28))
        offs = list(struct.unpack_from(endian + f"{count}I", data, pos + table_offset))
    except struct.error:
        out["warnings"].append("short tables")
        return out
    out["usages"] = usages
    for i, off in enumerate(offs):
        tp = pos + table_offset + off
        if tp + 8 > len(data):
            out["warnings"].append(f"texture {i} offset out of range")
            continue
        packed_info, ttype, packed_dims, u1, u2, u3, u4, extra_ver = data[tp:tp + 8]
        mips = packed_info >> 4
        width = 1 << (packed_dims & 0xF)
        height = 1 << (packed_dims >> 4)
        header_size = 8
        extra = None
        if extra_ver > 0 and tp + 12 <= len(data):
            extra_size = struct.unpack_from(endian + "I", data, tp + 8)[0]
            header_size = 8 + max(extra_size, 4)
            extra = data[tp + 8:tp + 8 + min(extra_size + 4, 64)].hex()
        bpp = PS3_FMT_BPPx8.get(ttype)
        base_size = None
        if bpp is not None:
            base_size = width * height * bpp // 8
            if mips:
                base_size = int(base_size * sum(4 ** -k for k in range(mips)))
        rec = {
            "index": i, "offset": tp, "packed_info": packed_info, "mips": mips,
            "type": ttype, "fmt": ps3_format_name(ttype),
            "width": width, "height": height,
            "usage": usages[i] if i < len(usages) else None,
            "u1": u1, "u2": u2, "u3": u3, "u4": u4, "extra_version": extra_ver,
            "extra": extra, "header_size": header_size, "data_offset": tp + header_size,
            "data_bytes": base_size,
        }
        out["textures"].append(rec)
    avail = len(data) - pos
    out["entry_avail"] = avail
    out["size_matches_entry"] = (file_size == avail)
    out["trailing_bytes"] = avail - (pos + table_offset + offs[-1] + (out["textures"][-1]["data_bytes"] or 0)) if out["textures"] else None
    return out


def find_g1t_group(data):
    """Return G1T groups inside an entry (usually offset 0; scan anywhere)."""
    res = []
    for magic, endian in ((b"G1TG", ">"), (b"GT1G", "<")):
        start = 0
        while len(res) < 64:
            i = data.find(magic, start)
            if i < 0:
                break
            g = parse_g1t_at(data, i, endian)
            if g:
                res.append(g)
            start = i + 1
    return res


# --- G1N (KTGL font) -----------------------------------------------------------
# Signature on disk is 8 bytes: "G1N_0000" (big-endian platforms) or
# "_N1G0000" (little-endian platforms, e.g. PC/Switch ports).
G1N_SIGNATURES = {
    b"G1N_0000": ">",
    b"_N1G0000": "<",
}


def parse_g1n_at(data, pos):
    """Parse a KTGL G1N font header at data[pos]; return dict or None.

    Layout (header, endian of the platform):
        char  signature[8]   "G1N_0000"
        u32   file_size
        u32   header_size
        u32   unk            0x10
        u32   atlas_offset
        u32   palette_count
        u32   table_count
        u32   table_offset[table_count]
        // if palette_count > 0: palette_count * (16 * u32 colors)
        // each table: 0x10000 * u16 glyph index map, then glyph metrics, ...
    """
    if pos + 32 > len(data):
        return None
    sig = data[pos:pos + 8]
    if sig not in G1N_SIGNATURES:
        return None
    endian = G1N_SIGNATURES[sig]
    try:
        file_size, header_size, unk, atlas_offset, palette_count, table_count = \
            struct.unpack_from(endian + "6I", data, pos + 8)
    except struct.error:
        return None
    avail = len(data) - pos
    out = {
        "pos": pos, "endian": endian, "signature": sig.decode("latin1"),
        "file_size": file_size, "header_size": header_size, "unk": unk,
        "atlas_offset": atlas_offset, "palette_count": palette_count,
        "table_count": table_count, "entry_avail": avail,
        "size_matches_entry": file_size == avail,
        "warnings": [], "tables": [],
    }
    if table_count > 64 or atlas_offset > avail or header_size > avail:
        out["warnings"].append("implausible header values")
        return out
    if table_count == 0:
        return out
    if pos + 32 + table_count * 4 > len(data):
        out["warnings"].append("short table offset array")
        return out
    table_offsets = list(struct.unpack_from(endian + f"{table_count}I", data, pos + 32))
    out["table_offsets"] = table_offsets
    # glyph index map: table_count * 0x10000 u16 -- only read if it fits
    for ti, toff in enumerate(table_offsets):
        tp = pos + toff
        map_end = tp + 0x10000 * 2
        rec = {"index": ti, "offset": toff, "glyph_count": None, "chars_mapped": None}
        if map_end > len(data):
            rec["warnings"] = "glyph map out of range"
            out["tables"].append(rec)
            continue
        raw_map = data[tp:map_end]
        ordinals = struct.unpack(endian + "65536H", raw_map)
        # glyph index 0xFFFF is conventionally "no glyph"; metrics start after map
        present = [j for j, v in enumerate(ordinals) if v != 0xFFFF]
        rec["glyph_count"] = len(present)
        rec["chars_mapped"] = "".join(chr(j) for j in present[:4000])
        rec["ordinal_min"] = min(ordinals)
        rec["ordinal_max"] = max(ordinals)
        # how many distinct ordinal values are non-FFFF (sanity for map format)
        rec["distinct_ordinals"] = len(set(ordinals)) - (1 if 0xFFFF in set(ordinals) else 0)
        out["tables"].append(rec)
    return out


def find_g1n(data):
    res = []
    for sig_endian, sig in ((">", b"G1N_"), ("<", b"_N1G")):
        start = 0
        while len(res) < 16:
            i = data.find(sig, start)
            if i < 0:
                break
            g = parse_g1n_at(data, i)
            if g:
                res.append(g)
            start = i + 1
    return res


# --- vectorized character-table detection -------------------------------------
REV3 = rb"[\x80-\xbf][\x80-\xbf][\xe0-\xef]\x00"        # reversed 3-byte UTF-8
REV2 = rb"[\x80-\xbf][\xc2-\xdf]\x00\x00"               # reversed 2-byte UTF-8
REV1 = rb"[\x20-\x7e]\x00\x00\x00"                      # ASCII
REV4 = rb"[\x80-\xbf][\x80-\xbf][\x80-\xbf][\xf0-\xf4]"  # reversed 4-byte UTF-8
BIG_REV = re.compile(b"(?:" + REV3 + b"|" + REV2 + b"|" + REV1 + b"|" + REV4 + b"){8,}")

# normal-order UTF-8 + NUL (alternative layout)
FWD3 = rb"[\xe0-\xef][\x80-\xbf][\x80-\xbf]\x00"
FWD2 = rb"[\xc2-\xdf][\x80-\xbf]\x00\x00"
FWD1 = rb"[\x20-\x7e]\x00\x00\x00"
BIG_FWD = re.compile(b"(?:" + FWD3 + b"|" + FWD2 + b"|" + FWD1 + b"){8,}")


def decode_rev_groups(blob):
    chars = []
    for i in range(0, len(blob) - len(blob) % 4, 4):
        try:
            s = blob[i:i + 4][::-1].decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            chars.append("\ufffd")
            continue
        chars.append(s[-1] if s else "\ufffd")
    return "".join(chars)


def decode_fwd_groups(blob):
    chars = []
    for i in range(0, len(blob) - len(blob) % 4, 4):
        s = blob[i:i + 4].decode("utf-8", errors="ignore")
        chars.append(s[0] if s else "\ufffd")
    return "".join(chars)


def classify_chars(chars):
    c = Counter()
    for ch in chars:
        o = ord(ch)
        if o < 0x80:
            c["ascii"] += 1
        elif 0x3040 <= o <= 0x309F:
            c["hiragana"] += 1
        elif 0x30A0 <= o <= 0x30FF:
            c["katakana"] += 1
        elif 0xFF61 <= o <= 0xFF9F:
            c["halfwidth_kana"] += 1
        elif 0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF:
            c["kanji"] += 1
        elif 0x3000 <= o <= 0x303F or 0xFF00 <= o <= 0xFF60 or 0xFFE0 <= o <= 0xFFE6:
            c["punct_fullwidth"] += 1
        else:
            c["other"] += 1
    return dict(c)


def find_char_tables(data, min_groups=8):
    tables = []
    for kind, regex, decode in (("rev", BIG_REV, decode_rev_groups),
                                ("fwd", BIG_FWD, decode_fwd_groups)):
        for m in regex.finditer(data):
            groups = m.group(0).__len__() // 4
            if groups < min_groups:
                continue
            chars = decode(m.group(0))
            tables.append({
                "kind": kind, "offset": m.start(), "groups": groups,
                "bytes": groups * 4, "unique_chars": len(set(chars)),
                "classes": classify_chars(chars),
                "preview": chars[:600],
            })
    return tables


def _np_runs(mask, min_len):
    """Return list of (start, length) runs of True in a 1-D bool array."""
    import numpy as np
    if mask.size == 0:
        return []
    padded = np.empty(mask.size + 2, dtype=np.int8)
    padded[0] = 0
    padded[-1] = 0
    padded[1:-1] = mask
    d = np.diff(padded)
    starts = np.flatnonzero(d == 1)
    ends = np.flatnonzero(d == -1)
    return [(int(s), int(e - s)) for s, e in zip(starts, ends) if e - s >= min_len]


def find_char_tables_np(data, min_groups=8, chunk=1 << 22):
    """Vectorized scan for 4-byte character tables (reversed-UTF8 or forward-UTF8).

    Returns [(kind, byte_offset, groups)] for runs of >= min_groups valid groups.
    """
    import numpy as np
    total = len(data)
    if total < 4 * min_groups:
        return []
    hits = []  # (kind, offset, groups)
    pos = 0
    while pos < total:
        end = min(total, pos + chunk + 3)
        seg = np.frombuffer(data, dtype=np.uint8, count=end - pos, offset=pos)
        n = seg.size - 3
        if n < 4 * min_groups:
            break
        a0 = seg[0:n]
        a1 = seg[1:n + 1]
        a2 = seg[2:n + 2]
        a3 = seg[3:n + 3]
        cont0 = (a0 >= 0x80) & (a0 <= 0xBF)
        # reversed layout
        rev3 = cont0 & (a1 >= 0x80) & (a1 <= 0xBF) & (a2 >= 0xE0) & (a2 <= 0xEF) & (a3 == 0)
        rev2 = cont0 & (a1 >= 0xC2) & (a1 <= 0xDF) & (a2 == 0) & (a3 == 0)
        rev1 = (a0 >= 0x20) & (a0 <= 0x7E) & (a1 == 0) & (a2 == 0) & (a3 == 0)
        rev4 = cont0 & (a1 >= 0x80) & (a1 <= 0xBF) & (a2 >= 0x80) & (a2 <= 0xBF) & (a3 >= 0xF0) & (a3 <= 0xF4)
        rev = rev3 | rev2 | rev1 | rev4
        # forward layout
        fwd3 = (a0 >= 0xE0) & (a0 <= 0xEF) & (a1 >= 0x80) & (a1 <= 0xBF) & (a2 >= 0x80) & (a2 <= 0xBF) & (a3 == 0)
        fwd2 = (a0 >= 0xC2) & (a0 <= 0xDF) & (a1 >= 0x80) & (a1 <= 0xBF) & (a2 == 0) & (a3 == 0)
        fwd1 = (a0 >= 0x20) & (a0 <= 0x7E) & (a1 == 0) & (a2 == 0) & (a3 == 0)
        fwd = fwd3 | fwd2 | fwd1
        for kind, mask in (("rev", rev), ("fwd", fwd)):
            for r in range(4):
                v = mask[r::4]
                groups_start = r
                for s, ln in _np_runs(v, min_groups):
                    off = pos + groups_start + 4 * s
                    hits.append((kind, off, ln))
        pos += chunk
    return hits


# --- commands -----------------------------------------------------------------
def cmd_tags(args):
    hist = Counter()
    examples = {}
    for e, data in iter_entries():
        tag = bytes(data[:4])
        try:
            key = tag.decode("ascii")
            if not all(32 <= ord(c) < 127 for c in key):
                raise ValueError
        except (UnicodeDecodeError, ValueError):
            key = "0x" + tag.hex()
        hist[key] += 1
        examples.setdefault(key, [e["index"], e["size"], data[:32].hex()])
    print(f"entries scanned: {sum(hist.values())}")
    for key, n in hist.most_common(80):
        idx, size, head = examples[key]
        print(f"  {key!r:14s} {n:6d}  first=#{idx} size={size} head={head}")
    os.makedirs(OUTDIR, exist_ok=True)
    with open(os.path.join(OUTDIR, "entry_tags.json"), "w", encoding="utf-8") as f:
        json.dump({"histogram": dict(hist), "examples": examples}, f,
                  ensure_ascii=False, indent=1)


def cmd_hunt(args):
    t0 = time.time()
    out = {"g1t_groups": [], "magic_hits": [], "interesting": []}
    n = 0
    for e, data in iter_entries():
        n += 1
        if n % 1000 == 0:
            print(f"  hunted {n} entries ({time.time()-t0:.0f}s)", flush=True)
        idx = e["index"]
        low = data.lower()
        # G1T groups
        for g in find_g1t_group(data):
            g["entry"] = idx
            out["g1t_groups"].append(g)
        # magic/string occurrences
        hits = []
        for magic in HUNT_MAGICS + HUNT_STRS:
            pos = data.find(magic)
            if pos >= 0:
                allpos = []
                p = pos
                while p >= 0 and len(allpos) < 12:
                    allpos.append(p)
                    p = data.find(magic, p + 1)
                hits.append({"magic": magic.decode("latin1"), "positions": allpos,
                             "count": len(data.split(magic)) - 1})
        if hits:
            out["magic_hits"].append({"entry": idx, "size": e["size"], "hits": hits})
        # font-ish words in ASCII strings
        words = []
        for m in re.finditer(rb"[\x20-\x7e]{5,}", data):
            s = m.group(0)
            if any(w in s.lower() for w in (b"font", b"glyph", b"pttm", b"charset", b"utf8tbl")):
                words.append([m.start(), s.decode("latin1")[:120]])
        if words:
            out["interesting"].append({"entry": idx, "size": e["size"], "words": words[:20]})
    out["elapsed_s"] = round(time.time() - t0, 1)
    out["entry_count_scanned"] = n
    os.makedirs(OUTDIR, exist_ok=True)
    with open(HUNT_JSON, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"\nhunted {n} entries in {out['elapsed_s']}s")
    print(f"G1T groups: {len(out['g1t_groups'])}; magic-hit entries: {len(out['magic_hits'])}; "
          f"font-ish string entries: {len(out['interesting'])}")
    # summary: g1t format budget
    fmt = Counter()
    dims = Counter()
    for g in out["g1t_groups"]:
        for t in g["textures"]:
            fmt[(t["type"], t["fmt"])] += 1
            dims[(t["width"], t["height"], t["type"])] += 1
    print("\nG1T texture formats:")
    for (t, name), c in fmt.most_common(20):
        print(f"  type={t:#04x} {name:28s} {c}")
    print("\ntop texture dimensions:")
    for (w, h, t), c in dims.most_common(25):
        print(f"  {w:5d}x{h:<5d} type={t:#04x} {ps3_format_name(t):28s} x{c}")


FONTS_JSON = os.path.join(OUTDIR, "fonts.json")


def cmd_fontscan(args):
    """Scan every entry for G1N font resources and report their glyph maps."""
    t0 = time.time()
    out = {"fonts": [], "entries_with_font_sig": []}
    n = 0
    for e, data in iter_entries():
        n += 1
        if n % 1000 == 0:
            print(f"  fontscan {n} entries ({time.time()-t0:.0f}s)", flush=True)
        fonts = find_g1n(data)
        if fonts:
            for f in fonts:
                f["entry"] = e["index"]
                f["entry_size"] = e["size"]
                out["fonts"].append(f)
            out["entries_with_font_sig"].append(e["index"])
    out["elapsed_s"] = round(time.time() - t0, 1)
    out["entry_count_scanned"] = n
    os.makedirs(OUTDIR, exist_ok=True)
    with open(FONTS_JSON, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"\nfontscan {n} entries in {out['elapsed_s']}s; G1N fonts={len(out['fonts'])}")
    for f in out["fonts"]:
        print(f"  G1N: entry #{f['entry']:5d} pos={f['pos']:#x} {f['signature']} "
              f"size={f['file_size']} tables={f['table_count']} atlas={f['atlas_offset']:#x} "
              f"pal={f['palette_count']} size_matches={f['size_matches_entry']} "
              f"glyphs={[t['glyph_count'] for t in f['tables']]}")


def find_rev3_runs_np(data, min_groups=64, chunk=1 << 23):
    """Find runs (stride 4) of reversed-3-byte-UTF8 groups: [cont][cont][E0-EF][00].

    This is the kana/kanji section of a UTF8TBL character table.  Requiring many
    CONSECUTIVE 3-byte groups makes the detector immune to ASCII/padding runs and
    to accidental matches in binary data.
    """
    import numpy as np
    total = len(data)
    if total < 4 * min_groups:
        return []
    hits = []
    pos = 0
    while pos < total:
        end = min(total, pos + chunk + 3)
        seg = np.frombuffer(data, dtype=np.uint8, count=end - pos, offset=pos)
        n = seg.size - 3
        if n < 4 * min_groups:
            break
        a0 = seg[0:n]
        a1 = seg[1:n + 1]
        a2 = seg[2:n + 2]
        a3 = seg[3:n + 3]
        mask = ((a0 >= 0x80) & (a0 <= 0xBF) & (a1 >= 0x80) & (a1 <= 0xBF) &
                (a2 >= 0xE0) & (a2 <= 0xEF) & (a3 == 0))
        for r in range(4):
            v = mask[r::4]
            for s, ln in _np_runs(v, min_groups):
                hits.append((pos + r + 4 * s, ln))
        pos += chunk
    return hits


def cmd_tscan(args):
    """Strict scan for UTF8TBL-style character tables in every entry.

    Only runs of >= min_groups consecutive reversed-3-byte-UTF8 groups are kept
    (a real table's kana/kanji section is thousands of groups long); each hit is
    decoded and checked for character variety.
    """
    t0 = time.time()
    out = {"tables": [], "params": {"min_groups": args.min_groups}, "notes": [
        "Detects runs of 4-byte groups [UTF8 byte3][byte2][lead E0-EF][00] (reversed",
        "UTF-8, Cethleann UTF8TBL layout) of length >= min_groups with stride 4.",
        "False positives from binary data never produce long runs of varied kanji.",
    ]}
    n = 0
    for e, data in iter_entries():
        n += 1
        if n % 1000 == 0:
            print(f"  tscan {n} entries ({time.time()-t0:.0f}s)", flush=True)
        for off, groups in find_rev3_runs_np(data, min_groups=args.min_groups):
            blob = data[off:off + groups * 4]
            chars = decode_rev_groups(blob)
            classes = classify_chars(chars)
            uniq = len(set(chars))
            t = {
                "entry": e["index"], "offset": off, "groups": groups,
                "bytes": groups * 4, "unique_chars": uniq,
                "unique_ratio": round(uniq / groups, 3), "classes": classes,
                "preview": chars[:400],
            }
            out["tables"].append(t)
            print(f"  HIT #{e['index']:5d} off={off:#x} groups={groups} uniq={uniq} "
                  f"{classes} {chars[:60]}")
    out["elapsed_s"] = round(time.time() - t0, 1)
    out["entry_count_scanned"] = n
    # classify hits: a real font table has hundreds+ of varied kanji/kana
    real = [t for t in out["tables"]
            if t["groups"] >= 300 and t["unique_chars"] >= 200
            and t["classes"].get("kanji", 0) + t["classes"].get("hiragana", 0)
            + t["classes"].get("katakana", 0) >= 100]
    out["likely_font_tables"] = real
    os.makedirs(OUTDIR, exist_ok=True)
    with open(TSCAN_JSON, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"\ntscan {n} entries in {out['elapsed_s']}s; hits={len(out['tables'])}; "
          f"likely font tables={len(real)}")


# ---------------------------------------------------------------------------
# character-set analysis: game text, JIS X 0213, coverage of Chinese
# ---------------------------------------------------------------------------
TEXT_CHARSET_JSON = os.path.join(OUTDIR, "text_charset.json")
JIS0213_JSON = os.path.join(OUTDIR, "charset_jisx0213.json")
CHARSET_JSON = os.path.join(OUTDIR, "charset.json")
COVERAGE_JSON = os.path.join(OUTDIR, "coverage.json")
SUBSTITUTES_JSON = os.path.join(OUTDIR, "substitutes.json")
VENDOR = os.path.join(OUTDIR, "vendor")
STRINGS_V2 = os.path.join(PROJECT, "data", "text", "strings_v2.json")


def enumerate_jisx0213():
    """Enumerate the JIS X 0213:2004 character set via the euc_jis_2004 codec.

    Plane 1: EUC 2-byte (0xA1-0xFE, 0xA1-0xFE); Plane 2: 0x8F + 2 bytes.
    """
    chars = set()
    for hi in range(0xA1, 0xFF):
        for lo in range(0xA1, 0xFF):
            try:
                ch = bytes([hi, lo]).decode("euc_jis_2004")
            except UnicodeDecodeError:
                continue
            if len(ch) == 1:
                chars.add(ch)
    plane1 = set(chars)
    for hi in range(0xA1, 0xFF):
        for lo in range(0xA1, 0xFF):
            try:
                ch = bytes([0x8F, hi, lo]).decode("euc_jis_2004")
            except UnicodeDecodeError:
                continue
            if len(ch) == 1:
                chars.add(ch)
    return chars, plane1


def enumerate_jisx0208():
    chars = set()
    for hi in range(0xA1, 0xFF):
        for lo in range(0xA1, 0xFF):
            try:
                ch = bytes([hi, lo]).decode("euc_jp")
            except UnicodeDecodeError:
                continue
            if len(ch) == 1:
                chars.add(ch)
    return chars


def enumerate_gb2312():
    """Return (all, level1) GB2312 character sets (level 1 = 一级常用汉字 3755)."""
    allc = set()
    lvl1 = set()
    for hi in range(0xA1, 0xF8):
        for lo in range(0xA1, 0xFF):
            try:
                ch = bytes([hi, lo]).decode("gb2312")
            except UnicodeDecodeError:
                continue
            if len(ch) != 1:
                continue
            allc.add(ch)
            if 0xB0 <= hi <= 0xD7:
                lvl1.add(ch)
    return allc, lvl1


def charset_stats(chars):
    import unicodedata
    c = Counter()
    for ch in chars:
        o = ord(ch)
        if o < 0x80:
            c["ascii"] += 1
        elif 0x3040 <= o <= 0x309F:
            c["hiragana"] += 1
        elif 0x30A0 <= o <= 0x30FF:
            c["katakana"] += 1
        elif 0xFF61 <= o <= 0xFF9F:
            c["halfwidth_kana"] += 1
        elif 0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF:
            c["kanji"] += 1
        elif 0x3000 <= o <= 0x303F or 0xFF00 <= o <= 0xFF60 or 0xFFE0 <= o <= 0xFFE6:
            c["punct_fullwidth"] += 1
        else:
            c["other"] += 1
    return dict(c), len(chars)


def load_text_chars():
    """Union of characters in the game's own text (extracted by the text pipeline)."""
    if not os.path.exists(STRINGS_V2):
        raise SystemExit(f"missing {STRINGS_V2}; run the text extraction first")
    recs = json.load(open(STRINGS_V2, encoding="utf-8"))
    chars = set()
    n_strings = 0
    n_chars = 0
    for rec in recs:
        text = rec.get("text") or ""
        if not text:
            continue
        n_strings += 1
        n_chars += len(text)
        chars.update(text)
    chars.discard("\n")
    return chars, {"strings": n_strings, "chars": n_chars}


def cmd_textchars(args):
    chars, meta = load_text_chars()
    stats, total = charset_stats(chars)
    out = {"source": "data/text/strings_v2.json", "strings": meta["strings"],
           "chars_total": meta["chars"], "unique_chars": total,
           "classes": stats, "chars": "".join(sorted(chars)),
           "codepoints": sorted(ord(c) for c in chars)}
    os.makedirs(OUTDIR, exist_ok=True)
    json.dump(out, open(TEXT_CHARSET_JSON, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"text charset: {total} unique chars from {meta['strings']} strings / {meta['chars']} chars")
    print("classes:", stats)


def cmd_jis0213(args):
    chars, plane1 = enumerate_jisx0213()
    jis0208 = enumerate_jisx0208()
    stats, total = charset_stats(chars)
    p1_stats, p1_total = charset_stats(plane1)
    added = chars - jis0208
    out = {
        "charset": "JIS X 0213:2004",
        "source": "enumerated with Python codec euc_jis_2004 (plane1: 2-byte EUC, plane2: 0x8F prefix)",
        "total": total,
        "classes": stats,
        "plane1": {"total": p1_total, "classes": p1_stats},
        "contains_jisx0208": {"total": len(jis0208), "jisx0213_contains_all":
                              jis0208 <= chars},
        "added_vs_jisx0208": {"total": len(added),
                              "classes": charset_stats(added)[0]},
        "chars": "".join(sorted(chars)),
        "codepoints": sorted(ord(c) for c in chars),
    }
    os.makedirs(OUTDIR, exist_ok=True)
    json.dump(out, open(JIS0213_JSON, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"JIS X 0213: {total} chars ({stats}); plane1 {p1_total}")
    print(f"  contains JIS X 0208 ({len(jis0208)}) all: {jis0208 <= chars}; "
          f"extra chars vs 0208: {len(added)} {charset_stats(added)[0]}")


def _load_opencc(name):
    path = os.path.join(VENDOR, name)
    table = {}
    if not os.path.exists(path):
        return table
    for line in open(path, encoding="utf-8"):
        parts = line.rstrip("\n").split("\t")
        if len(parts) >= 2:
            table[parts[0]] = parts[1].split(" ")
    return table


def _load_common_chars():
    path = os.path.join(VENDOR, "common_3500.txt")
    if not os.path.exists(path):
        return []
    text = open(path, encoding="utf-8").read()
    seen = []
    for ch in text:
        if ch.strip() and ch not in seen:
            seen.append(ch)
    return seen


# Hand-curated simplified -> Japanese/traditional kanji forms where OpenCC's
# traditional variants are not sufficient (Japanese shinjitai, etc.).
SIMPLIFIED_TO_JP = {
    "说": "説", "战": "戦", "关": "関", "对": "対", "图": "図", "经": "経",
    "应": "応", "单": "単", "变": "変", "实": "実", "发": "発", "气": "気",
    "边": "辺", "择": "択", "泽": "沢", "译": "訳", "释": "釈", "铁": "鉄",
    "钱": "銭", "卖": "売", "团": "団", "围": "囲", "圆": "円", "龙": "竜",
    "凤": "鳳", "龟": "亀", "兽": "獣", "鸟": "鳥", "鱼": "魚", "车": "車",
    "长": "長", "万": "万", "与": "与", "为": "為", "无": "無", "术": "術",
    "义": "義", "书": "書", "学": "学", "体": "体", "点": "点", "争": "争",
    "请": "請", "谢": "謝", "敌": "敵", "杀": "殺", "击": "撃", "剑": "剣",
    "枪": "槍", "骑": "騎", "队": "隊", "阵": "陣", "陆": "陸", "阳": "陽",
    "阴": "陰", "际": "際", "随": "随", "险": "険", "难": "難", "双": "双",
    "领": "領", "头": "頭", "页": "頁", "题": "題", "额": "額", "风": "風",
    "飞": "飛", "云": "雲", "电": "電", "话": "話", "语": "語", "读": "読",
    "写": "書", "见": "見", "现": "現", "观": "観", "欢": "歓", "权": "権",
    "劝": "勧", "县": "県", "验": "験", "养": "養", "样": "様", "总": "総",
    "织": "織", "纪": "紀", "级": "級", "纯": "純", "纸": "紙", "线": "線",
    "练": "練", "组": "組", "细": "細", "终": "終", "结": "結", "给": "給",
    "统": "統", "绝": "絶", "继": "継", "绩": "績", "绿": "緑", "纲": "綱",
    "网": "網", "红": "紅", "军": "軍", "马": "馬", "将": "将", "军": "軍",
    "术": "術", "战": "戦", "斗": "闘", "击": "撃", "择": "択", "泽": "沢",
    "译": "訳", "铁": "鉄", "银": "銀", "铜": "銅", "钱": "銭", "财": "財",
    "货": "貨", "买": "買", "赏": "賞", "赐": "賜", "贺": "賀", "资": "資",
    "质": "質", "购": "購", "贝": "貝", "负": "負", "责": "責", "败": "敗",
    "胜": "勝", "备": "備", "员": "員", "园": "園", "圆": "円", "国": "国",
    "会": "会", "来": "来", "后": "後", "里": "裏", "过": "過", "还": "還",
    "进": "進", "动": "動", "开": "開", "们": "們", "这": "這", "时": "時",
    "门": "門", "问": "問", "间": "間", "闻": "聞", "闭": "閉", "阁": "閣",
    "队": "隊", "终": "終", "机": "機", "权": "権", "条": "条", "东": "東",
    "西": "西", "南": "南", "北": "北", "华": "華", "汉": "漢", "刘": "劉",
    "孙": "孫", "曹": "曹", "赵": "趙", "张": "張", "诸": "諸", "吕": "呂",
    "董": "董", "袁": "袁", "绍": "紹", "术": "術", "布": "布",
    "值": "値", "娱": "娯", "岁": "歳", "户": "戸", "乡": "郷", "众": "衆",
    "从": "従", "优": "優", "尽": "尽", "决": "決", "况": "況", "冲": "衝",
    "减": "減", "凉": "涼", "净": "浄", "凑": "湊", "冻": "凍", "广": "広",
    "坛": "壇", "坏": "壊", "块": "塊", "坚": "堅", "垦": "墾", "够": "夠",
    "层": "層", "岗": "崗", "岛": "島", "岭": "嶺", "峡": "峡", "币": "幣",
    "帅": "帥", "师": "師", "带": "帯", "帮": "幇", "幸": "幸", "废": "廃",
    "异": "異", "弃": "棄", "弥": "弥", "弯": "弯", "归": "帰", "当": "当",
    "录": "録", "彻": "徹", "径": "径", "忆": "憶", "忧": "憂", "怀": "懐",
    "态": "態", "总": "総", "恶": "悪", "恼": "悩", "悦": "悦", "悬": "懸",
    "惊": "驚", "惧": "惧", "惨": "惨", "愤": "憤", "愿": "願", "懒": "懶",
    "戏": "戯", "战": "戦", "户": "戸", "扑": "撲", "执": "執", "扩": "拡",
    "扫": "掃", "扬": "揚", "扰": "擾", "抚": "撫", "抢": "搶", "护": "護",
    "报": "報", "担": "担", "拟": "擬", "拢": "篭", "拥": "擁", "择": "択",
    "挂": "掛", "挥": "揮", "损": "損", "换": "換", "据": "拠", "掷": "擲",
    "揽": "攬", "摆": "擺", "摇": "揺", "撑": "撑", "撒": "撒", "操": "操",
    "敌": "敵", "敛": "斂", "断": "断", "无": "無", "旧": "旧", "时": "時",
    "显": "顕", "晓": "暁", "晕": "暈", "术": "術", "机": "機", "杀": "殺",
    "杂": "雑", "权": "権", "条": "条", "来": "来", "杨": "楊", "极": "極",
    "构": "構", "枪": "槍", "标": "標", "栏": "欄", "树": "樹", "样": "様",
    "桥": "橋", "械": "械", "梦": "夢", "检": "検", "楼": "楼", "横": "横",
    "欢": "歓", "欧": "欧", "歼": "殲", "残": "残", "杀": "殺", "毁": "毀",
    "气": "気", "汉": "漢", "汤": "湯", "沟": "溝", "没": "没", "河": "河",
    "济": "済", "洒": "洒", "涨": "漲", "渐": "漸", "湾": "湾", "满": "満",
    "滤": "濾", "灭": "滅", "灯": "灯", "灵": "霊", "灾": "災", "炉": "炉",
    "点": "点", "炼": "錬", "烂": "爛", "烦": "煩", "烧": "焼", "热": "熱",
    "焕": "煥", "爷": "爺", "牵": "牽", "犹": "猶", "独": "独", "狭": "狭",
    "狮": "獅", "狱": "獄", "猎": "猟", "献": "献", "环": "環", "现": "現",
    "玺": "璽", "画": "画", "畅": "暢", "疗": "療", "盖": "蓋", "盘": "盤",
    "着": "着", "矫": "矯", "码": "碼", "础": "礎", "硕": "碩", "确": "確",
    "祝": "祝", "神": "神", "祸": "禍", "离": "離", "种": "種", "积": "積",
    "称": "称", "稳": "穏", "穷": "窮", "窃": "窃", "竞": "競", "笔": "筆",
    "筑": "築", "筛": "篩", "简": "簡", "签": "簽", "筹": "籌", "粮": "糧",
    "紧": "緊", "骂": "罵", "罢": "罷", "罗": "羅", "罚": "罰", "义": "義",
    "习": "習", "联": "連", "肃": "粛", "肠": "腸", "肤": "膚", "胜": "勝",
    "胡": "胡", "脑": "脳", "脱": "脱", "脸": "顔", "腊": "臘", "舰": "艦",
    "艺": "芸", "节": "節", "芦": "芦", "苏": "蘇", "苹": "蘋", "范": "範",
    "荐": "薦", "草": "草", "荣": "栄", "药": "薬", "莱": "莱", "获": "獲",
    "营": "営", "萧": "蕭", "萨": "薩", "落": "落", "蓝": "藍", "藩": "藩",
    "处": "処", "虚": "虚", "号": "号", "虫": "虫", "虽": "虽", "蚀": "蝕",
    "蚁": "蟻", "蛮": "蛮", "衅": "釁", "补": "補", "表": "表", "衬": "襯",
    "装": "装", "观": "観", "规": "規", "视": "視", "览": "覧", "触": "触",
    "计": "計", "订": "訂", "认": "認", "讨": "討", "让": "譲", "训": "訓",
    "议": "議", "讯": "訊", "记": "記", "讲": "講", "许": "許", "论": "論",
    "设": "設", "访": "訪", "证": "証", "识": "識", "诉": "訴", "词": "詞",
    "译": "訳", "试": "試", "诗": "詩", "诚": "誠", "话": "話", "诞": "誕",
    "询": "詢", "该": "該", "详": "詳", "语": "語", "误": "誤", "说": "説",
    "请": "請", "诸": "諸", "读": "読", "课": "課", "谁": "誰", "调": "調",
    "谈": "談", "谋": "謀", "谓": "謂", "谢": "謝", "谦": "謙", "谨": "謹",
    "谱": "譜", "贝": "貝", "负": "負", "贡": "貢", "财": "財", "责": "責",
    "败": "敗", "货": "貨", "质": "質", "贩": "販", "贪": "貪", "贫": "貧",
    "购": "購", "贯": "貫", "贱": "賎", "贴": "貼", "贵": "貴", "费": "費",
    "贺": "賀", "贼": "賊", "贾": "賈", "资": "資", "赏": "賞", "赐": "賜",
    "赔": "賠", "赚": "賺", "赛": "賽", "赞": "賛", "赠": "贈", "赢": "贏",
    "赵": "趙", "赶": "趕", "趋": "趨", "趣": "趣", "跃": "躍", "践": "践",
    "踪": "踪", "车": "車", "轨": "軌", "转": "転", "轮": "輪", "软": "軟",
    "轻": "軽", "载": "載", "较": "較", "辅": "輔", "辆": "輛", "辈": "輩",
    "辉": "輝", "输": "輸", "辖": "轄", "辞": "辞", "边": "辺", "达": "達",
    "迁": "遷", "过": "過", "迎": "迎", "运": "運", "还": "還", "进": "進",
    "远": "遠", "违": "違", "连": "連", "迟": "遅", "述": "述", "迷": "迷",
    "迹": "跡", "追": "追", "退": "退", "送": "送", "逃": "逃", "选": "選",
    "逊": "遜", "递": "逓", "逻": "邏", "遍": "遍", "遗": "遺", "遥": "遥",
    "邓": "鄧", "邕": "邕", "邮": "郵", "邻": "隣", "郑": "鄭", "部": "部",
    "郭": "郭", "鄂": "鄂", "鄱": "鄱", "配": "配", "酒": "酒", "酸": "酸",
    "释": "釈", "里": "裏", "量": "量", "金": "金", "针": "針", "钉": "釘",
    "钓": "釣", "钙": "鈣", "钝": "鈍", "钞": "鈔", "钟": "鐘", "钠": "鈉",
    "钢": "鋼", "钥": "鑰", "钦": "欽", "钩": "鉤", "钮": "鈕", "钱": "銭",
    "钳": "鉗", "钻": "鑽", "钾": "鉀", "铁": "鉄", "铃": "鈴", "铅": "鉛",
    "铜": "銅", "铝": "鋁", "铭": "銘", "银": "銀", "铺": "舗", "链": "鎖",
    "销": "銷", "锁": "錠", "锅": "鍋", "锋": "鋒", "锐": "鋭", "错": "錯",
    "锡": "錫", "锣": "鑼", "锤": "鎚", "锻": "鍛", "镀": "鍍", "镇": "鎮",
    "镜": "鏡", "赞": "賛", "长": "長", "门": "門", "闪": "閃", "闭": "閉",
    "问": "問", "闯": "闖", "闰": "閏", "闲": "閑", "间": "間", "闷": "悶",
    "闸": "閘", "闹": "鬧", "闻": "聞", "阁": "閣", "阅": "閲", "阈": "閾",
    "队": "隊", "阴": "陰", "阵": "陣", "阶": "階", "阻": "阻", "阿": "阿",
    "附": "付", "际": "際", "陈": "陳", "降": "降", "限": "限", "陕": "陝",
    "院": "院", "除": "除", "险": "険", "陪": "陪", "陵": "陵", "陶": "陶",
    "陷": "陥", "隆": "隆", "随": "随", "隐": "隠", "隔": "隔", "障": "障",
    "难": "難", "雀": "雀", "雄": "雄", "雅": "雅", "集": "集", "雇": "雇",
    "雕": "彫", "雨": "雨", "雪": "雪", "零": "零", "雷": "雷", "雾": "霧",
    "需": "需", "震": "震", "霖": "霖", "霜": "霜", "霞": "霞", "露": "露",
    "霸": "覇", "静": "静", "非": "非", "面": "面", "革": "革", "鞋": "靴",
    "韦": "韋", "韩": "韓", "音": "音", "韵": "韻", "页": "頁", "顶": "頂",
    "项": "項", "顺": "順", "须": "須", "顽": "頑", "顾": "顧", "顿": "頓",
    "颂": "頌", "预": "予", "领": "領", "颇": "頗", "颊": "頬", "频": "頻",
    "颗": "顆", "题": "題", "颜": "顔", "额": "額", "风": "風", "飘": "飄",
    "飞": "飛", "食": "食", "餐": "餐", "饭": "飯", "饮": "飲", "饰": "飾",
    "饱": "飽", "饲": "飼", "饶": "饒", "饺": "餃", "饼": "餅", "馆": "館",
    "首": "首", "香": "香", "马": "馬", "驭": "馭", "驮": "駄", "驯": "馴",
    "驰": "馳", "驱": "駆", "驳": "駁", "驴": "馿", "驶": "駛", "驹": "駒",
    "驻": "駐", "驼": "駝", "驾": "駕", "骂": "罵", "骄": "驕", "骆": "駱",
    "验": "験", "骑": "騎", "骗": "騙", "骤": "驟", "骨": "骨", "髅": "髏",
    "高": "高", "鬼": "鬼", "魁": "魁", "魂": "魂", "魏": "魏", "魔": "魔",
    "鱼": "魚", "鲁": "魯", "鲜": "鮮", "鲤": "鯉", "鲨": "鯊", "鲸": "鯨",
    "鳄": "鰐", "鳍": "鰭", "鸟": "鳥", "鸡": "鶏", "鸣": "鳴", "鸦": "鴉",
    "鸭": "鴨", "鸽": "鳩", "鹅": "鵝", "鹏": "鵬", "鹤": "鶴", "鹰": "鷹",
    "鹿": "鹿", "麻": "麻", "黄": "黄", "黑": "黒", "默": "黙", "鼓": "鼓",
    "鼠": "鼠", "鼻": "鼻", "齐": "斉", "齿": "歯", "龙": "竜", "龟": "亀",
    "器": "器", "团": "団", "围": "囲", "图": "図", "圆": "円", "圣": "聖",
    "场": "場", "坏": "壊", "块": "塊", "坚": "堅", "垒": "塁", "坝": "垻",
    "坟": "墳", "亩": "畝", "庞": "龐", "广": "広", "庆": "慶", "库": "庫",
    "应": "応", "庙": "廟", "废": "廃", "开": "開", "弃": "棄", "张": "張",
    "弹": "弾", "强": "強", "归": "帰", "当": "当", "录": "録", "彻": "徹",
    "径": "径", "徊": "徊", "忆": "憶", "忧": "憂", "怀": "懐", "态": "態",
    "怜": "憐", "总": "総", "恋": "恋", "恳": "懇", "恶": "悪", "恼": "悩",
    "悦": "悦", "悬": "懸", "惊": "驚", "惧": "惧", "惨": "惨", "惩": "懲",
    "愣": "愣", "愤": "憤", "愿": "願", "慎": "慎", "慧": "慧", "愤": "憤",
    "慰": "慰", "庆": "慶", "懂": "懂", "戏": "戯", "截": "截", "戮": "戮",
    "戴": "戴", "房": "房", "所": "所", "扁": "扁", "扇": "扇", "扉": "扉",
    "手": "手", "才": "才", "扎": "紮", "扑": "撲", "执": "執", "扩": "拡",
    "扪": "捫", "扫": "掃", "扬": "揚", "扰": "擾", "抚": "撫", "抛": "抛",
    "投": "投", "抗": "抗", "折": "折", "抚": "撫", "抢": "搶", "护": "護",
    "报": "報", "披": "披", "抬": "抬", "抱": "抱", "拦": "攔", "拧": "捩",
    "拨": "撥", "择": "択", "挂": "掛", "持": "持", "挎": "挎", "挞": "撻",
    "挟": "挟", "挠": "撓", "挡": "擋", "挣": "掙", "挤": "擠", "挥": "揮",
    "挨": "挨", "挪": "挪", "振": "振", "挺": "挺", "捂": "捂", "捆": "梱",
    "捉": "捉", "捌": "捌", "捏": "捏", "捐": "捐", "捕": "捕", "捞": "撈",
    "损": "損", "捡": "拾", "换": "換", "捣": "搗", "据": "拠", "捷": "捷",
    "授": "授", "掉": "掉", "掌": "掌", "掏": "掏", "排": "排", "掘": "掘",
    "掠": "掠", "探": "探", "接": "接", "控": "控", "推": "推", "掩": "掩",
    "措": "措", "描": "描", "提": "提", "插": "挿", "揖": "揖", "握": "握",
    "揣": "揣", "揩": "揩", "揪": "揪", "揭": "掲", "援": "援", "揶": "揶",
    "揽": "攬", "搀": "攙", "搁": "搁", "搂": "抱", "搅": "撹", "搏": "搏",
    "搓": "搓", "搔": "掻", "搜": "捜", "搞": "搞", "搬": "搬", "搭": "搭",
    "搴": "搴", "携": "携", "摄": "摂", "摅": "攄", "摆": "擺", "摇": "揺",
    "摊": "攤", "撵": "撵", "摧": "摧", "摩": "摩", "摸": "摸", "撂": "撂",
    "撇": "撇", "撑": "撑", "撒": "撒", "撕": "撕", "撙": "撙", "撞": "撞",
    "撤": "撤", "撩": "撩", "撬": "撬", "播": "播", "撮": "撮", "撰": "撰",
    "撵": "撵", "撷": "擷", "撸": "擼", "操": "操", "擎": "擎", "擐": "擐",
    "擒": "擒", "担": "担", "据": "拠", "搁": "搁", "搂": "抱", "搅": "撹",
}


def _substitute_candidates(ch, jis, jis0208, st, ts_rev):
    """Best JIS X 0213 forms that can stand in for simplified char ``ch``."""
    cands = []
    # 1) hand-curated Japanese shinjitai form (semantically verified)
    jp = SIMPLIFIED_TO_JP.get(ch)
    if jp and jp in jis:
        cands.append(jp)
    # 2) traditional variants from OpenCC that exist in JIS X 0213
    for t in st.get(ch, []):
        if t in jis and t != ch:
            cands.append(t)
    # 3) reverse OpenCC: JIS chars whose traditional form maps to this simplified char
    for c in ts_rev.get(ch, []):
        if c in jis and c not in cands:
            cands.append(c)
    # keep curated/OpenCC order, but put JIS X 0208-level chars first inside each group
    head = [c for c in cands if c in jis0208]
    tail = [c for c in cands if c not in jis0208]
    cands = head + tail
    return cands


def _sample_text_coverage(sample, jis, st, rev_cand):
    total = covered_direct = covered_variant = 0
    missing = Counter()
    for ch in sample:
        if not ch.strip() or ch == "\n":
            continue
        total += 1
        if ch in jis:
            covered_direct += 1
            covered_variant += 1
        elif rev_cand(ch):
            covered_variant += 1
        else:
            missing[ch] += 1
    return {
        "chars": total,
        "direct": covered_direct,
        "direct_rate": round(covered_direct / total, 4) if total else None,
        "with_variants": covered_variant,
        "with_variants_rate": round(covered_variant / total, 4) if total else None,
        "missing": "".join(sorted(missing)),
    }


def cmd_coverage(args):
    chars_text, _ = load_text_chars()
    jis, _plane1 = enumerate_jisx0213()
    jis0208 = enumerate_jisx0208()
    gb_all, gb_l1 = enumerate_gb2312()
    st = _load_opencc("opencc_STCharacters.txt")
    ts = _load_opencc("opencc_TSCharacters.txt")
    common = _load_common_chars()
    # usable repertoire: JIS X 0213 + ASCII + halfwidth katakana (also renderable)
    ascii_set = {chr(c) for c in range(0x20, 0x7F)}
    halfwidth = {chr(c) for c in range(0xFF61, 0xFFA0)}
    available = jis | ascii_set | halfwidth

    # reverse index: simplified char -> JIS chars that map to it through OpenCC TS
    ts_rev = {}
    for c in jis:
        for s in ts.get(c, []):
            ts_rev.setdefault(s, []).append(c)

    def cand(ch):
        return _substitute_candidates(ch, jis, jis0208, st, ts_rev)

    def coverage_of(charset_name, chars):
        direct = [c for c in chars if c in available]
        variant_only = [c for c in chars if c not in available and cand(c)]
        missing = [c for c in chars if c not in available and not cand(c)]
        return {
            "set": charset_name,
            "total": len(chars),
            "direct_in_jisx0213": len(direct),
            "direct_rate": round(len(direct) / len(chars), 4) if chars else None,
            "with_variant_forms": len(direct) + len(variant_only),
            "with_variant_rate": round((len(direct) + len(variant_only)) / len(chars), 4) if chars else None,
            "needs_rewording": len(missing),
            "needs_rewording_chars": "".join(missing[:800]),
        }

    # --- comparisons ---
    gb_kanji = {c for c in gb_all if "\u4e00" <= c <= "\u9fff"}
    common_kanji = [c for c in common if "\u4e00" <= c <= "\u9fff"]
    game_kanji = {c for c in chars_text if "\u4e00" <= c <= "\u9fff"}

    result = {
        "jisx0213_total": len(jis),
        "jisx0213_kanji": len([c for c in jis if "\u4e00" <= c <= "\u9fff"]),
        "jisx0208_total": len(jis0208),
        "common_3500_source": "data/font/vendor/common_3500.txt (github elephantnose/characters)",
        "opencc_source": "data/font/vendor/opencc_STCharacters.txt (github BYVoid/OpenCC)",
        "game_text_unique_chars": len(chars_text),
        "game_text_kanji": len(game_kanji),
        "game_text_not_in_jisx0213": "".join(sorted(c for c in chars_text if c not in jis)),
        "game_text_not_in_jisx0213_count": len([c for c in chars_text if c not in jis]),
        "coverage": {
            "common_3500": coverage_of("现代汉语常用字表 3500", common),
            "common_3500_kanji": coverage_of("常用汉字-汉字部分", common_kanji),
            "gb2312_level1": coverage_of("GB2312 一级汉字 3755", gb_l1),
            "gb2312_all": coverage_of("GB2312 全部", gb_all),
            "game_text": coverage_of("游戏原文用字", sorted(chars_text)),
        },
        "jisx0213_covers_game_text": {
            ch: (ch in jis) for ch in []  # placeholder replaced below
        },
    }
    # which JIS X 0213 chars are *not* reachable from the game text: n/a; store
    # which game text chars are outside JIS X 0213 with context counts
    result.pop("jisx0213_covers_game_text")
    outside = sorted(c for c in chars_text if c not in available)
    result["game_text_outside_jisx0213"] = outside
    # --- sample Chinese text (representative translation) ---
    sample_path = os.path.join(VENDOR, "sample_zh_game.txt")
    if os.path.exists(sample_path):
        sample = open(sample_path, encoding="utf-8").read()
        result["sample_zh_game"] = _sample_text_coverage(sample, jis, st, cand)
    os.makedirs(OUTDIR, exist_ok=True)
    json.dump(result, open(COVERAGE_JSON, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    # merged charset view: full available repertoire + proven subset (chars used by game text)
    avail_chars = "".join(sorted(available))
    merged = {
        "description": "实际可用字符集（按 PS3 系统字体假设）：JIS X 0213 可编码集合 + ASCII + 半角片假名；"
                       "另附'已证明可显示'子集（游戏原文用字）",
        "available": {"chars": avail_chars, "total": len(avail_chars),
                      "jisx0213": len(jis), "ascii": len(ascii_set),
                      "halfwidth_katakana": len(halfwidth)},
        "proven_subset": {"chars": "".join(sorted(chars_text)), "total": len(chars_text),
                          "source": "data/text/strings_v2.json（游戏原文用字）"},
        "outside_available_in_game_text": outside,
        "see_also": ["charset_jisx0213.json", "text_charset.json", "coverage.json"],
    }
    json.dump(merged, open(CHARSET_JSON, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    print("JIS X 0213 total:", len(jis))
    for k, v in result["coverage"].items():
        print(f"  {k:20s} total={v['total']:5d} direct={v['direct_in_jisx0213']:5d} "
              f"({v['direct_rate']}) with_variants={v['with_variant_forms']:5d} "
              f"({v['with_variant_rate']}) needs_rewording={v['needs_rewording']}")
    print("  game text chars outside JIS X 0213:", "".join(outside), [hex(ord(c)) for c in outside])
    if "sample_zh_game" in result:
        s = result["sample_zh_game"]
        print(f"  sample_zh_game: chars={s['chars']} direct={s['direct_rate']} "
              f"with_variants={s['with_variants_rate']} missing={s['missing']}")

    # --- substitute table for missing common chars ---
    sub = {"notes": "simplified char -> candidate JIS X 0213 forms (prefer traditional "
                    "first, then Japanese shinjitai); order = preference",
           "mapping": {}, "unresolved": []}
    for ch in common:
        if ch in available:
            continue
        cands = cand(ch)
        if cands:
            sub["mapping"][ch] = cands[:4]
        else:
            sub["unresolved"].append(ch)
    json.dump(sub, open(SUBSTITUTES_JSON, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    s2j = {
        "description": "常用简体字 -> JIS X 0213 内可用的替代字形（繁体形优先，其次日文新字体）。"
                       "用于'只用现有日文字形写中文'的翻译替换表。",
        "source_charsets": {"jisx0213": "charset_jisx0213.json",
                            "common": "data/font/vendor/common_3500.txt",
                            "variants": "OpenCC STCharacters/TSCharacters + 人工日文新字体表"},
        "stats": {
            "common_3500_with_substitute": len(sub["mapping"]),
            "common_3500_unresolved": len(sub["unresolved"]),
        },
        "mapping": sub["mapping"],
        "unresolved": sub["unresolved"],
    }
    json.dump(s2j, open(sub_s2j := os.path.join(OUTDIR, "simplified_to_jis_map.json"),
                        "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"\nmissing common chars with substitutes: {len(sub['mapping'])}; "
          f"unresolved: {len(sub['unresolved'])}")
    print("  unresolved chars:", "".join(sub["unresolved"][:200]))


def cmd_report(args):
    """Assemble the evidence report for docs/04-font-analysis.md."""
    out = {"generated_by": "tools/find_font.py report"}
    # 1) negative evidence: no font resource / no character table found
    neg = {}
    fonts_json = os.path.join(OUTDIR, "fonts.json")
    if os.path.exists(fonts_json):
        fj = json.load(open(fonts_json, encoding="utf-8"))
        neg["g1n_font_resources"] = {
            "entries_scanned": fj.get("entry_count_scanned"),
            "found": len(fj.get("fonts", [])),
            "note": "KTGL G1N font format signatures 'G1N_0000'/'_N1G0000' searched in every entry",
        }
    tscan_json = os.path.join(OUTDIR, "char_table_scan.json")
    if os.path.exists(tscan_json):
        tj = json.load(open(tscan_json, encoding="utf-8"))
        neg["utf8tbl_scan"] = {
            "entries_scanned": tj.get("entry_count_scanned"),
            "hits": len(tj.get("tables", [])),
            "likely_font_tables": len(tj.get("likely_font_tables", [])),
        }
    lead_json = os.path.join(OUTDIR, "utf8tbl_hunt.json")
    if os.path.exists(lead_json):
        lj = json.load(open(lead_json, encoding="utf-8"))
        neg["lead_utf8tbl_hunt"] = {"candidates": len(lj), "note": "all 4 are binary false positives"}
    hunt_json = HUNT_JSON
    if os.path.exists(hunt_json):
        hj = json.load(open(hunt_json, encoding="utf-8"))
        magic = Counter()
        for rec in hj["magic_hits"]:
            for hit in rec["hits"]:
                magic[hit["magic"]] += 1
        neg["font_magic_scan"] = {
            "entries_scanned": hj.get("entry_count_scanned"),
            "G1N_font": magic.get("G1N_", 0),
            "OTTO": magic.get("OTTO", 0),
            "wOFF": magic.get("wOFF", 0),
            "ttcf": magic.get("ttcf", 0),
            "G1H_morph": magic.get("G1H_", 0),
            "font_string_entries": len(hj.get("interesting", [])),
            "note": "ASCII raw scan; EBOOT.BIN is SCE-encrypted SELF and not analyzable",
        }
        # G1T inventory summary
        fmt = Counter()
        dims = Counter()
        for g in hj["g1t_groups"]:
            for t in g["textures"]:
                fmt[t["type"]] += 1
                dims[(t["width"], t["height"], t["type"])] += 1
        neg["g1t_inventory"] = {
            "groups": len(hj["g1t_groups"]),
            "all_ps3": all(g.get("system_name") == "PS3" for g in hj["g1t_groups"]),
            "version_60": all(g.get("version") == 60 for g in hj["g1t_groups"]),
            "texture_types": {f"0x{k:02x}": v for k, v in fmt.items()},
            "no_single_channel_alpha_type": all(k not in (0x0B, 0x0D, 0x0F) for k in fmt),
            "top_dims": [list(k) + [v] for k, v in dims.most_common(15)],
        }
    out["negative_evidence"] = neg
    # 2) positive evidence: text charset vs JIS X 0213
    cov_path = COVERAGE_JSON
    if os.path.exists(cov_path):
        cov = json.load(open(cov_path, encoding="utf-8"))
        out["text_vs_jisx0213"] = {
            "game_text_unique_chars": cov["game_text_unique_chars"],
            "outside_jisx0213_count": cov["game_text_not_in_jisx0213_count"],
            "outside_jisx0213": cov["game_text_outside_jisx0213"],
            "jisx0213_total": cov["jisx0213_total"],
            "jisx0213_kanji": cov["jisx0213_kanji"],
            "coverage": cov["coverage"],
            "sample_zh_game": cov.get("sample_zh_game"),
        }
    jis_path = JIS0213_JSON
    if os.path.exists(jis_path):
        jj = json.load(open(jis_path, encoding="utf-8"))
        out["jisx0213"] = {k: jj[k] for k in ("total", "classes", "plane1",
                                             "contains_jisx0208", "added_vs_jisx0208")}
    os.makedirs(OUTDIR, exist_ok=True)
    json.dump(out, open(REPORT_JSON, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(out, ensure_ascii=False, indent=1)[:4000])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("tags", help="quick 4-byte magic histogram")
    sub.add_parser("hunt", help="G1T parse + magic/string hunt")
    sub.add_parser("fontscan", help="scan for G1N font resources")
    p_ts = sub.add_parser("tscan", help="strict UTF8TBL character-table scan")
    p_ts.add_argument("--min-groups", type=int, default=64,
                      help="minimum run length of consecutive 3-byte reversed-UTF8 "
                           "groups (default 64; a real font table has thousands)")
    sub.add_parser("textchars", help="character set used by the game text")
    sub.add_parser("jis0213", help="enumerate JIS X 0213 and write charset_jisx0213.json")
    sub.add_parser("coverage", help="coverage of Chinese charsets by JIS X 0213 + substitutes")
    sub.add_parser("report", help="assemble data/font/report.json evidence")
    args = ap.parse_args(argv)
    if args.cmd == "tags":
        cmd_tags(args)
    elif args.cmd == "hunt":
        cmd_hunt(args)
    elif args.cmd == "fontscan":
        cmd_fontscan(args)
    elif args.cmd == "tscan":
        cmd_tscan(args)
    elif args.cmd == "textchars":
        cmd_textchars(args)
    elif args.cmd == "jis0213":
        cmd_jis0213(args)
    elif args.cmd == "coverage":
        cmd_coverage(args)
    elif args.cmd == "report":
        cmd_report(args)


if __name__ == "__main__":
    main()
