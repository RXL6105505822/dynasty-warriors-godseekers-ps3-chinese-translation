# -*- coding: utf-8 -*-
"""XL19 text-table parser (Koei Tecmo 'XL' localization tables), big-endian PS3 variant.

Format (derived from Cethleann Tables/XL19.cs, Cethleann.Structure.Table.XLHeader):
  XLHeader (16 bytes, big-endian u16 fields):
    +0x00 ushort magic      0x4C58 ('LX')
    +0x02 ushort version    0x0013
    +0x04 ushort file_size  (truncated to 16 bit; use container size for big blocks)
    +0x06 ushort types      number of BYTES in the types array (1 type = 1 byte)
    +0x08 ushort sets       number of rows
    +0x0A short  width      row width in bytes
    +0x0C ushort unknown    (0 observed)
    +0x0E ushort table_offset  base for the row table and for string pointers
  types array at +0x10 (types bytes), padded to 4-byte alignment
  rows: sets * width bytes at table_offset
  each row: fields decoded by types:
    StringPointer(0x00): u32 BE value V -> string at table_offset + V (NUL terminated)
    Int32(0x01): u32 BE; Int16(0x02): s16 BE; Int8(0x03): s8
    UInt32(0x04); UInt16(0x05); UInt8(0x06); Single(0x07); NOP(0xFF): no bytes
"""
import struct

TYPE_STRING = 0x00
TYPE_INT32 = 0x01
TYPE_INT16 = 0x02
TYPE_INT8 = 0x03
TYPE_UINT32 = 0x04
TYPE_UINT16 = 0x05
TYPE_UINT8 = 0x06
TYPE_SINGLE = 0x07
TYPE_NOP = 0xFF

TYPE_NAMES = {
    TYPE_STRING: "str", TYPE_INT32: "i32", TYPE_INT16: "i16", TYPE_INT8: "i8",
    TYPE_UINT32: "u32", TYPE_UINT16: "u16", TYPE_UINT8: "u8", TYPE_SINGLE: "f32",
    TYPE_NOP: "nop",
}
TYPE_SIZES = {TYPE_STRING: 4, TYPE_INT32: 4, TYPE_INT16: 2, TYPE_INT8: 1,
              TYPE_UINT32: 4, TYPE_UINT16: 2, TYPE_UINT8: 1, TYPE_SINGLE: 4, TYPE_NOP: 0}


class XLTable:
    def __init__(self, data, offset=0, size=None):
        self.raw = data
        self.offset = offset
        if size is None:
            size = len(data) - offset
        self.size = size
        d = data[offset:offset + size]
        if len(d) < 16 or d[0:4] != b"LX\x00\x13":
            raise ValueError("not an XL table")
        (self.magic, self.version, self.file_size, self.types_len, self.sets,
         self.width, self.unknown, self.table_offset) = struct.unpack_from(">8H", d, 0)
        self.types = list(d[0x10:0x10 + self.types_len])
        self.types_pad = (4 - (0x10 + self.types_len) % 4) % 4
        # first row position
        self.rows_offset = self.table_offset
        self.row_width = self.width
        if self.table_offset + self.sets * self.width > len(d):
            raise ValueError("rows out of range")
        self.rows = []
        for i in range(self.sets):
            p = self.table_offset + i * self.width
            self.rows.append(self._parse_row(d, p))

    def _parse_row(self, d, p):
        vals = []
        for t in self.types:
            if t == TYPE_STRING:
                v = struct.unpack_from(">I", d, p)[0]
                p += 4
                vals.append(("str", v))
            elif t == TYPE_INT32:
                vals.append(("i32", struct.unpack_from(">i", d, p)[0])); p += 4
            elif t == TYPE_INT16:
                vals.append(("i16", struct.unpack_from(">h", d, p)[0])); p += 2
            elif t == TYPE_INT8:
                vals.append(("i8", struct.unpack_from(">b", d, p)[0])); p += 1
            elif t == TYPE_UINT32:
                vals.append(("u32", struct.unpack_from(">I", d, p)[0])); p += 4
            elif t == TYPE_UINT16:
                vals.append(("u16", struct.unpack_from(">H", d, p)[0])); p += 2
            elif t == TYPE_UINT8:
                vals.append(("u8", d[p])); p += 1
            elif t == TYPE_SINGLE:
                vals.append(("f32", struct.unpack_from(">f", d, p)[0])); p += 4
            elif t == TYPE_NOP:
                vals.append(("nop", None))
            else:
                raise ValueError(f"unknown XL type {t:#x}")
        return vals

    def string_at(self, rel_offset, d=None):
        """Read NUL-terminated UTF-8 string at table_offset + rel_offset."""
        if d is None:
            d = self.raw[self.offset:self.offset + self.size]
        p = self.table_offset + rel_offset
        e = d.find(b"\x00", p)
        if e < 0:
            e = len(d)
        return d[p:e]

    def strings(self):
        """Yield (row_index, field_index, row, utf8_text) for StringPointer fields,
        skipping 0xFFFFFFFF sentinel offsets."""
        d = self.raw[self.offset:self.offset + self.size]
        for i, row in enumerate(self.rows):
            for j, (kind, val) in enumerate(row):
                if kind == "str" and val != 0xFFFFFFFF:
                    yield i, j, row, self.string_at(val, d)

    def summary(self):
        return {
            "file_size": self.file_size, "size": self.size, "types": self.types,
            "sets": self.sets, "width": self.width, "unknown": self.unknown,
            "table_offset": self.table_offset, "row_width": self.row_width,
        }


def is_xl(d, off=0):
    return d[off:off + 4] == b"LX\x00\x13"


if __name__ == "__main__":
    import sys
    path = sys.argv[1]
    d = open(path, "rb").read()
    t = XLTable(d)
    print("summary:", t.summary())
    for i, (ri, fi, row, s) in enumerate(t.strings()):
        print(f"[{ri:3d}.{fi}] {s.decode('utf-8', 'replace')!r}")
        if i > 40:
            break
