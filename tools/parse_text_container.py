# -*- coding: utf-8 -*-
"""KTGL "LX" text container parser for PS3 Shin Sangoku Musou: Eiketsuden (and sibling KTGL games).

This tool understands the full container chain used by the game's LINKDATA entries:

    LINKDATA entry payload
      = DataTable          u32 count; count * {u32 offset, u32 size}; children follow
          = XL table       "LX" magic + u16 0x0013 header + typed rows + NUL-terminated strings
          = chunked zlib   u32 chunk_size, u32 chunk_count, u32 inflated_total, u32 stored[n];
                           chunk data at align(0x80), each chunk = u32 zlib_len + zlib stream
                           (same scheme as the outer LINKDATA IDX compression, see tools/ktgl.py)
          = DataTable      (nested, e.g. entry #1 = DT -> DT -> 6 XL tables)
    XL table children may themselves be LX tables, DataTables, or chunked-zlib wrappers; the
    parser recurses until it hits LX tables (or RAW data).

Facts verified against the retail PS3 Japanese image (2,745 LINKDATA entries, 1,457 LX tables):

* Big-endian everywhere (PS3).  XL header = 16 bytes:
      u16 magic = 0x4C58 ("LX" bytes; Cethleann calls the format "XL", DataType.XL = 0x13<<16|'L'<<8|'X')
      u16 version = 0x0013 (XL19; 0x0014 = XL20 struct variant is not used by this game)
      u16 file_size          # block size; WRAPS mod 0x10000 for blocks > 64 KiB (e.g. entry #1 sub5)
      u16 types              # number of columns / bytes in the column-opcode array
      u16 sets               # number of rows
      u16 width              # bytes per row = sum of column sizes
      u16 table_offset       # observed 0 in every table of this game
      u16 data_offset        # start of the row array = align4(16 + types); string offsets are
                             # relative to THIS value (the "0x14 / 0x18" seen before strings)
  followed by `types` bytes of column opcodes (XLType): 00=StringPointer(u32), 01=Int32,
  02=Int16, 03=Int8, 04=UInt32, 05=UInt16, 06=UInt8, 07=Single; padded with 0xFF to 4 bytes.
  Then `sets` rows of `width` bytes, then NUL-terminated UTF-8 strings (2 legacy Shift-JIS
  tables: entries #17336, #17636 -- those are decoded as cp932 automatically).

Known WTFs (documented in docs/research/text-format-research.md):
* StringPointer = 0xFFFFFFFF (or an out-of-block value) means "empty row"; some tables instead
  point empty cells at a single 0x00 padding byte so every row has a distinct offset.
* Block size is u16; the authoritative size is the parent DataTable record (or the LINKDATA IDX
  length for direct-LX entries).
* Ruby/pronunciation control codes in story narration (entries #4/#21368/#22370):
      ESC 'F' '0' <base kanji>  ESC 'F' '1' <furigana>  ESC 'F' '2' <rest of sentence>
  i.e. bytes 1B 46 30 / 1B 46 31 / 1B 46 32 -- the "F0/F1/F2" tags are ESC-prefixed triplets.
* Other inline controls: ESC 'C' 1..5 = colour change, ESC 'R' = reset colour,
  ESC 'P' <key> = controller-button icon, ESC 'A' <n> = unknown (mission templates), 0x0A = newline,
  %s / %d / %2d = printf-style placeholders substituted by the EXE.

Usage
-----
  py -3 tools/parse_text_container.py --index 21368 --dump          # human readable dump
  py -3 tools/parse_text_container.py --index 1 --list              # table inventory only
  py -3 tools/parse_text_container.py --index 22000 --json          # JSONL of all strings
  py -3 tools/parse_text_container.py --index 4 --tsv               # TSV for CAT tools
  py -3 tools/parse_text_container.py --file data/extracted/00001.bin --dump
  py -3 tools/parse_text_container.py --all --stats                 # whole-game text inventory

--index N reads data/extracted/{N:05d}.bin when present, otherwise it falls back to
tools/ktgl.py + the LINKDATA on disk (LINKDATA_BIN env var or D:\\PS3_GAME\\USRDIR\\LINKDATA.BIN).
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import struct
import sys
import zlib

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXTRACTED_DIR = os.path.join(PROJECT, "data", "extracted")
IDX = os.path.join(PROJECT, "backup", "original", "LINKDATA.IDX")

# ---------------------------------------------------------------------------
# constants
# ---------------------------------------------------------------------------
MAGIC = b"LX"
XL_VERSIONS = {0x13: "XL19", 0x14: "XL20(struct)"}
CHUNK_SIZES = (0x1000, 0x2000, 0x4000, 0x8000, 0x10000, 0x20000, 0x40000, 0x80000)

# XLType opcode -> (name, size in bytes)
COLUMNS = {
    0x00: ("StringPointer", 4),
    0x01: ("Int32", 4),
    0x02: ("Int16", 2),
    0x03: ("Int8", 1),
    0x04: ("UInt32", 4),
    0x05: ("UInt16", 2),
    0x06: ("UInt8", 1),
    0x07: ("Single", 4),
    0xFF: ("NOP", 0),
}
FMT = {0x01: ">i", 0x02: ">h", 0x03: ">b", 0x04: ">I", 0x05: ">H", 0x06: ">B", 0x07: ">f"}

# CTRL_P<key> = controller button icon.  Names derived from the system message table (#1).
BUTTONS = {
    "L": "決定/次へ", "M": "戻る/終了", "J": "移動", "G": "拡大/全体",
    "H": "メニュー", "K": "モデル回転", "D": "カメラ左回転", "E": "カメラ右回転",
    "B": "共鳴/行動", "C": "共鳴/行動", "I": "初期設定/リスト非表示",
    "0": "入力", "2": "停止", "3": "習得予約", "5": "変更",
}
# ESC C<n> = colour; R = reset.  Colour assignment itself is done by the renderer, ids only.
COLORS = {"1": "color1", "2": "color2", "3": "color3", "4": "color4", "5": "color5"}

# Layouts (opcodes tuple) that carry user-visible text, with column labels.
LAYOUTS = {
    (0x00,): ("text",),
    (0x01, 0x00): ("id", "text"),
    (0x03, 0x03, 0x03, 0x00): ("a", "b", "c", "text"),
    (0x02, 0x02, 0x02, 0x02, 0x02, 0x00): (
        "scene_id", "msg_index", "timing_start", "timing_end", "char_id", "text"),
}


class ParseError(Exception):
    pass


# ---------------------------------------------------------------------------
# low level containers
# ---------------------------------------------------------------------------
def decompress_chunked_zlib(data: bytes, expected: int | None = None) -> bytes | None:
    """KTGL chunked-zlib stream (same layout as LINKDATA entries; big-endian).
    Returns None if `data` does not look like such a stream."""
    if len(data) < 12:
        return None
    chunk_size, nchunks, total = struct.unpack_from(">III", data, 0)
    if chunk_size not in CHUNK_SIZES or nchunks == 0 or nchunks > 1 << 20:
        return None
    if 12 + 4 * nchunks > len(data):
        return None
    stored = struct.unpack_from(f">{nchunks}I", data, 12)
    pos = (12 + 4 * nchunks + 0x7F) & ~0x7F
    out = []
    for i in range(nchunks):
        s = stored[i]
        want = min(chunk_size, total - i * chunk_size)
        if want < 0 or pos + s > len(data):
            return None
        blob = data[pos:pos + s]
        if s == want:                       # chunk stored uncompressed
            out.append(blob)
        else:                               # u32 zlib length + deflate stream
            if s < 4:
                return None
            clen = struct.unpack_from(">I", blob, 0)[0]
            if 4 + clen > s:
                return None
            try:
                out.append(zlib.decompress(blob[4:4 + clen]))
            except zlib.error:
                return None
        pos = (pos + s + 0x7F) & ~0x7F
    result = b"".join(out)
    if len(result) != total or (expected is not None and len(result) != expected):
        return None
    return result


def parse_datatable(data: bytes):
    """KTGL DataTable (a.k.a. StringTable/DataTable in Cethleann):
    u32 count; count * {u32 offset, u32 size} with offsets relative to `data` start.
    Returns list[(offset, size)] or None."""
    if len(data) < 8:
        return None
    n = struct.unpack_from(">I", data, 0)[0]
    if n == 0 or n > 200000 or 4 + 8 * n > len(data):
        return None
    pairs = []
    prev = -1
    for i in range(n):
        off, size = struct.unpack_from(">II", data, 4 + i * 8)
        if off < 4 + 8 * n - 1 or off > len(data) or size > len(data):
            return None
        if off < prev:               # offsets are ascending in every observed container
            return None
        prev = off
        pairs.append((off, size))
    return pairs


class XLTable:
    """A parsed "LX" (= Cethleann XL, version 19) typed table."""

    def __init__(self, data: bytes):
        if len(data) < 16 or data[:2] != MAGIC:
            raise ParseError("not an LX block")
        (magic, self.version, self.file_size, self.types, self.sets, self.width,
         self.table_offset, self.data_offset) = struct.unpack_from(">HHHHHHHH", data, 0)
        if self.version not in XL_VERSIONS:
            raise ParseError(f"unsupported LX version {self.version:#x}")
        self.raw = data
        self.opcodes = list(data[16:16 + self.types])
        for op in self.opcodes:
            if op not in COLUMNS:
                raise ParseError(f"unknown column opcode {op:#x}")
        if (16 + self.types + 3) // 4 * 4 != self.data_offset:
            raise ParseError("data_offset does not match align4(16+types)")
        expected_width = sum(COLUMNS[op][1] for op in self.opcodes)
        if expected_width != self.width:
            raise ParseError("row width mismatch")
        if self.data_offset + self.sets * self.width > len(data):
            raise ParseError("row array out of block")
        self.table_size = len(data)

    # -- header helpers -----------------------------------------------------
    @property
    def version_name(self):
        return XL_VERSIONS[self.version]

    @property
    def layout_name(self):
        lbl = LAYOUTS.get(tuple(self.opcodes))
        return "/".join(lbl) if lbl else "custom"

    # -- row/string access --------------------------------------------------
    def walk_rows(self):
        """Yield (row_index, cells) where cells is a list of (column_name, value).
        StringPointer cells get the raw (still encoded) bytes; None = empty/cell out of block."""
        names = LAYOUTS.get(tuple(self.opcodes),
                            tuple(f"col{i}" for i in range(len(self.opcodes))))
        base = self.data_offset
        for row in range(self.sets):
            pos = base + row * self.width
            cells = []
            off = 0
            for name, op in zip(names, self.opcodes):
                if op == 0x00:
                    value = struct.unpack_from(">I", self.raw, pos + off)[0]
                    off += 4
                    if value == 0xFFFFFFFF:
                        cells.append((name, None))
                        continue
                    start = base + value
                    if start >= len(self.raw):
                        cells.append((name, None))
                        continue
                    end = self.raw.find(b"\x00", start)
                    if end < 0:
                        end = len(self.raw)
                    cells.append((name, self.raw[start:end]))
                else:
                    if op == 0xFF:
                        cells.append((name, None))
                        continue
                    cells.append((name, struct.unpack_from(FMT[op], self.raw, pos + off)[0]))
                    off += COLUMNS[op][1]
            yield row, cells

    def iter_strings(self):
        for row, cells in self.walk_rows():
            for col, value in cells:
                if col == "text":
                    yield row, value


# ---------------------------------------------------------------------------
# text decoding / annotation
# ---------------------------------------------------------------------------
def decode_text(raw: bytes):
    """Decode one string cell.  Returns (text, encoding).  UTF-8 first, cp932 for the two
    legacy Shift-JIS mission tables (#17336 / #17636)."""
    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    try:
        return raw.decode("cp932"), "cp932"
    except UnicodeDecodeError:
        return raw.decode("utf-8", "replace"), "broken"


def _find_from(data: bytes, needle: bytes, start: int) -> int:
    pos = data.find(needle, start)
    return pos


def annotate(raw: bytes, encoding: str = "utf-8") -> str:
    """Render a string with inline control codes turned into readable tags.

    Ruby triplets are collapsed to [ruby:BASE/READING]; colours become [C<n>]/[R];
    controller icons become [btn:<key>]; unknown escapes become [ESC:hh].
    """
    out = []
    i = 0
    n = len(raw)
    segment = bytearray()

    def flush():
        if segment:
            out.append(bytes(segment).decode(encoding, "replace"))
            segment.clear()

    while i < n:
        b = raw[i]
        if b != 0x1B:
            segment.append(b)
            i += 1
            continue
        # Ruby triplet: ESC 'F' '0' <base> ESC 'F' '1' <reading> ESC 'F' '2'
        if raw[i:i + 3] == b"\x1bF0":
            f1 = _find_from(raw, b"\x1bF1", i + 3)
            f2 = _find_from(raw, b"\x1bF2", f1 + 3) if f1 >= 0 else -1
            if f1 >= 0 and f2 >= 0:
                base = raw[i + 3:f1].decode(encoding, "replace")
                reading = raw[f1 + 3:f2].decode(encoding, "replace")
                flush()
                out.append(f"[ruby:{base}/{reading}]")
                i = f2 + 3
                continue
        # Reset colour: ESC 'R' is only two bytes (no argument).
        if raw[i:i + 2] == b"\x1bR":
            flush()
            out.append("[R]")
            i += 2
            continue
        # Three-byte controls: ESC 'C' <colour>, ESC 'P' <button>, ESC 'A' <n>
        if raw[i:i + 1] == b"\x1b" and i + 2 < n:
            kind = raw[i + 1:i + 2]
            arg = raw[i + 2:i + 3]
            if kind == b"C" and arg.decode("latin-1") in COLORS:
                flush()
                out.append(f"[C{arg.decode()}]")
                i += 3
                continue
            if kind == b"P":
                flush()
                key = arg.decode("latin-1")
                out.append(f"[btn:{key}{'/' + BUTTONS[key] if key in BUTTONS else ''}]")
                i += 3
                continue
            if kind == b"A":
                flush()
                out.append(f"[A{arg.decode('latin-1')}]")
                i += 3
                continue
        flush()
        out.append(f"[ESC:{raw[i:i + 3].hex()}]")
        i += 3
    flush()
    return "".join(out)


def to_clean(raw: bytes, encoding: str = "utf-8") -> str:
    """Ruby stripped (base text only), other control codes kept as [C1]/[btn:L]/... tags
    so translators keep the placeholders."""
    text = annotate(raw, encoding)
    import re
    return re.sub(r"\[ruby:([^/]*)/([^\]]*)\]", r"\1", text)


# ---------------------------------------------------------------------------
# recursive walker
# ---------------------------------------------------------------------------
class Node:
    __slots__ = ("path", "kind", "table", "size", "head")

    def __init__(self, path, kind, table=None, size=0, head=b""):
        self.path = path
        self.kind = kind        # 'xl' | 'zlib' | 'datatable' | 'raw'
        self.table = table
        self.size = size
        self.head = head

    def __repr__(self):
        return f"Node({self.path}, {self.kind}, size={self.size})"


def parse_payload(buf: bytes, path=(), depth=0, max_depth=8):
    """Recursively walk one payload.  Yields Node for every node; XL tables carry .table."""
    if depth > max_depth:
        yield Node(list(path), "raw", size=len(buf), head=b"<max depth>")
        return
    if len(buf) >= 16 and buf[:2] == MAGIC:
        try:
            table = XLTable(buf)
        except ParseError:
            yield Node(list(path), "raw", size=len(buf), head=buf[:8])
            return
        yield Node(list(path), "xl", table=table, size=len(buf))
        return
    pairs = parse_datatable(buf)
    if pairs is not None:
        yield Node(list(path), "datatable", size=len(buf))
        for i, (off, size) in enumerate(pairs):
            child = buf[off:off + size]
            yield from parse_payload(child, path + (i,), depth + 1, max_depth)
        return
    inflated = decompress_chunked_zlib(buf)
    if inflated is not None:
        yield Node(list(path), "zlib", size=len(buf))
        yield from parse_payload(inflated, path + ("zlib",), depth + 1, max_depth)
        return
    yield Node(list(path), "raw", size=len(buf), head=buf[:8])


# ---------------------------------------------------------------------------
# entry loading
# ---------------------------------------------------------------------------
def _ktgl():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import ktgl  # noqa: E402  (tools/ktgl.py)
    return ktgl


def load_entry(index: int, entry_dir: str | None = None) -> bytes:
    """Read one decompressed LINKDATA entry (extracted file first, then ISO via ktgl)."""
    entry_dir = entry_dir or EXTRACTED_DIR
    if os.path.isdir(entry_dir):
        candidate = os.path.join(entry_dir, f"{index:05d}.bin")
        if os.path.isfile(candidate):
            return open(candidate, "rb").read()
    ktgl = _ktgl()
    entries = ktgl.load_entries()
    if not 0 <= index < len(entries):
        raise SystemExit(f"entry #{index} out of range (0..{len(entries) - 1})")
    entry = entries[index]
    if entry.inflated == 0:
        return b""
    with open(ktgl.BIN, "rb") as fh:
        return ktgl.read_entry(fh, entry)


# ---------------------------------------------------------------------------
# reporting
# ---------------------------------------------------------------------------
def table_header_line(node: Node) -> str:
    t = node.table
    return (f"table path={node.path or '(root)'} {t.version_name} size={node.size} "
            f"file_size_field={t.file_size} types={t.types} sets={t.sets} width={t.width} "
            f"data_offset={t.data_offset} opcodes={t.opcodes} layout={t.layout_name}")


def cmd_list(index: int | None, buf: bytes) -> None:
    tables = [n for n in parse_payload(buf) if n.kind == "xl"]
    label = f"#{index}" if index is not None else "(file)"
    print(f"{label} payload={len(buf)} bytes, {len(tables)} LX table(s)")
    for i, node in enumerate(tables):
        t = node.table
        counts = collections.Counter()
        nonempty = 0
        for _row, cells in t.walk_rows():
            for col, value in cells:
                if col == "text" and value:
                    nonempty += 1
                    counts[decode_text(value)[1]] += 1
        print(f"[{i}] {table_header_line(node)}")
        print(f"     non_empty_text={nonempty} encodings={dict(counts)}")


def cmd_dump(index: int | None, buf: bytes, include_empty: bool = False) -> None:
    for node in parse_payload(buf):
        if node.kind == "datatable":
            print(f"DataTable path={node.path or '(root)'} size={node.size}")
            continue
        if node.kind == "zlib":
            print(f"chunked-zlib path={node.path} size={node.size}")
            continue
        if node.kind != "xl":
            print(f"RAW path={node.path or '(root)'} size={node.size} head={node.head.hex()}")
            continue
        t = node.table
        print(f"\n== XL {node.path} {t.version_name} size={node.size} "
              f"file_size_field={t.file_size} layout={t.layout_name} "
              f"opcodes={t.opcodes} sets={t.sets} width={t.width} data_offset={t.data_offset}")
        extra_names = [n for n in LAYOUTS.get(tuple(t.opcodes), ()) if n != "text"]
        for row, cells in t.walk_rows():
            text = None
            fields = []
            for col, value in cells:
                if col == "text":
                    text = value
                else:
                    fields.append(f"{col}={value}")
            if not text and not include_empty:
                continue
            if text:
                decoded, enc = decode_text(text)
                annot = annotate(text, enc)
                flag = "" if enc == "utf-8" else f" enc={enc}"
                print(f"  r{row}: {' '.join(fields)} |{flag} {annot}")
            else:
                print(f"  r{row}: {' '.join(fields)} | <empty>")


def cmd_json(index: int | None, buf: bytes) -> None:
    for node in parse_payload(buf):
        if node.kind != "xl":
            continue
        t = node.table
        for row, cells in t.walk_rows():
            text = None
            other = {}
            for col, value in cells:
                if col == "text":
                    text = value
                else:
                    other[col] = value
            rec = {
                "entry": index,
                "path": node.path,
                "row": row,
                "encoding": None,
                "text": None,
                "annotated": None,
                "clean": None,
                "fields": other,
                "table": {
                    "version": t.version, "option": t.version_name, "size": node.size,
                    "file_size_field": t.file_size, "types": t.types, "sets": t.sets,
                    "width": t.width, "data_offset": t.data_offset, "opcodes": t.opcodes,
                },
            }
            if text is not None:
                decoded, enc = decode_text(text)
                rec.update(encoding=enc, text=decoded,
                           annotated=annotate(text, enc), clean=to_clean(text, enc))
            print(json.dumps(rec, ensure_ascii=False))


def cmd_tsv(index: int | None, buf: bytes) -> None:
    print("entry\tpath\trow\trow_id\ttext_raw\tencoding\tannotated\tclean")
    for node in parse_payload(buf):
        if node.kind != "xl":
            continue
        t = node.table
        for row, cells in t.walk_rows():
            text = None
            row_id = row
            for col, value in cells:
                if col == "text":
                    text = value
                elif col in ("id", "msg_index"):
                    row_id = value
            if text is None:
                continue
            decoded, enc = decode_text(text)
            raw = "".join(
                ch if ord(ch) >= 0x20 and ord(ch) != 0x7F else f"\\x{ord(ch):02x}"
                for ch in decoded
            )
            print("\t".join(str(x) for x in (
                index, ".".join(map(str, node.path)), row, row_id,
                raw.replace("\t", " "), enc,
                annotate(text, enc).replace("\t", " "),
                to_clean(text, enc).replace("\t", " "))))


def iter_all_entries(entry_dir: str | None = None):
    """Yield (index, payload) for every extracted entry (fast) or every ISO entry (slow)."""
    entry_dir = entry_dir or EXTRACTED_DIR
    if os.path.isdir(entry_dir):
        names = sorted(n for n in os.listdir(entry_dir) if n.endswith(".bin") and n[:-4].isdigit())
        if names:
            for name in names:
                yield int(name[:-4]), open(os.path.join(entry_dir, name), "rb").read()
            return
    ktgl = _ktgl()
    entries = ktgl.load_entries()
    with open(ktgl.BIN, "rb") as fh:
        for entry in entries:
            if entry.inflated == 0:
                continue
            yield entry.index, ktgl.read_entry(fh, entry)


def cmd_stats(entry_dir: str | None = None) -> None:
    """Whole-game text inventory: text-bearing entries, unique lines and character counts."""
    import re
    jp_re = re.compile(rb"(?:\xe3[\x81\x82\x83][\x80-\xbf]|[\xe4-\xe9][\x80-\xbf]{2})")
    escapec = re.compile(rb"\x1b[A-Za-z][0-9A-Za-z]{0,2}")
    per_entry = []
    totals = collections.Counter()
    uniq = set()
    for index, buf in iter_all_entries(entry_dir):
        if not buf:
            continue
        tables = [n for n in parse_payload(buf) if n.kind == "xl"]
        if not tables:
            continue
        strings = 0
        jp = 0
        chars = 0
        esc = collections.Counter()
        ruby = 0
        cp932 = 0
        for node in tables:
            for _row, value in node.table.iter_strings():
                if not value:
                    continue
                decoded, enc = decode_text(value)
                if enc == "cp932":
                    cp932 += 1
                if jp_re.search(value) or any("\u3040" <= ch <= "\u30ff" for ch in decoded):
                    strings += 1
                    jp += 1
                    chars += len(decoded)
                    uniq.add(decoded)
                    for m in escapec.finditer(value):
                        esc[m.group(0).hex()] += 1
                    if b"\x1bF0" in value:
                        ruby += 1
        if strings:
            per_entry.append((index, len(tables), jp, chars, ruby, cp932,
                              [k for k, _v in esc.most_common(3)]))
            totals["entries"] += 1
            totals["tables"] += len(tables)
            totals["lines"] += jp
            totals["chars"] += chars
            totals["ruby_lines"] += ruby
            totals["cp932_lines"] += cp932
            for k, v in esc.items():
                totals["esc_" + k] += v
    for index, ntables, jp, chars, ruby, cp932, top_esc in per_entry:
        print(f"#{index:5d} tables={ntables:3d} jp_lines={jp:5d} chars={chars:6d} "
              f"ruby={ruby:3d} cp932={cp932:3d} esc={top_esc}")
    print("\n== total text-bearing entries:", totals["entries"],
          "tables:", totals["tables"], "jp lines:", totals["lines"],
          "unique lines:", len(uniq), "chars:", totals["chars"],
          "ruby lines:", totals["ruby_lines"], "cp932 lines:", totals["cp932_lines"])
    print("ESC inventory:",
          {k[4:]: v for k, v in sorted(totals.items(), key=lambda kv: -kv[1])
           if k.startswith("esc_")})


# ---------------------------------------------------------------------------
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Parse KTGL 'LX' text containers from Shin Sangoku Musou: Eiketsuden")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--index", type=int, help="LINKDATA entry index (e.g. 21368)")
    src.add_argument("--file", help="parse an already decompressed payload file")
    src.add_argument("--all", action="store_true", help="walk every entry (with --stats)")
    ap.add_argument("--entry-dir", default=None,
                    help=f"directory of extracted NNNNN.bin payloads (default {EXTRACTED_DIR})")
    out = ap.add_mutually_exclusive_group()
    out.add_argument("--list", action="store_true", help="list LX tables (default)")
    out.add_argument("--dump", action="store_true", help="dump rows with annotated text")
    out.add_argument("--json", action="store_true", help="JSONL of all text rows")
    out.add_argument("--tsv", action="store_true", help="TSV (for CAT tools)")
    out.add_argument("--stats", action="store_true", help="whole-game text inventory")
    ap.add_argument("--include-empty", action="store_true", help="dump rows whose text is empty")
    args = ap.parse_args(argv)

    if args.all or args.stats:
        cmd_stats(args.entry_dir)
        return 0

    if args.file:
        buf = open(args.file, "rb").read()
        index = None
    else:
        buf = load_entry(args.index, args.entry_dir)
        index = args.index
    if not buf:
        print(f"entry #{index} is empty", file=sys.stderr)
        return 1
    if args.dump:
        cmd_dump(index, buf, args.include_empty)
    elif args.json:
        cmd_json(index, buf)
    elif args.tsv:
        cmd_tsv(index, buf)
    else:
        cmd_list(index, buf)
    return 0


if __name__ == "__main__":
    sys.exit(main())
