# -*- coding: utf-8 -*-
"""KTGL LINKDATA (PS3, big-endian) reader.

IDX format (23,745 entries, 32 bytes each, big-endian):
    u64 offset      - offset in LINKDATA.BIN
    u64 inflated    - uncompressed size
    u64 stored      - bytes stored in LINKDATA.BIN
    u64 compressed  - 0 = stored raw, 1 = chunked zlib

Compressed entry format (big-endian):
    u32 chunk_inflated_size   (0x10000, 0x20000, 0x40000, 0x80000)
    u32 chunk_count
    u32 total_inflated_size
    u32 stored_size[chunk_count]     (size of each stored chunk, may be > compressed size)
    ... padding to 0x80 ...
    for each chunk:
        u32 compressed_length        (if stored_size == chunk inflated size -> raw bytes)
        zlib stream of compressed_length bytes
"""
import struct, zlib, sys, os

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IDX = os.path.join(PROJECT, "backup", "original", "LINKDATA.IDX")
BIN = os.environ.get("LINKDATA_BIN", r"D:\PS3_GAME\USRDIR\LINKDATA.BIN")


class Entry:
    __slots__ = ("index", "offset", "inflated", "stored", "compressed")

    def __init__(self, index, offset, inflated, stored, compressed):
        self.index = index
        self.offset = offset
        self.inflated = inflated
        self.stored = stored
        self.compressed = compressed

    def __repr__(self):
        return f"Entry(#{self.index} off={self.offset:#x} inf={self.inflated:#x} sto={self.stored:#x} comp={self.compressed})"


def load_entries(idx_path=IDX):
    data = open(idx_path, "rb").read()
    n = len(data) // 32
    assert len(data) % 32 == 0
    ents = []
    for i in range(n):
        off, inf, sto, comp = struct.unpack_from(">QQQQ", data, i * 32)
        ents.append(Entry(i, off, inf, sto, comp))
    return ents


def decompress_chunked_zlib(d, expect=None):
    """d = bytes of the stored compressed entry (starting with its chunk header)."""
    if len(d) < 12:
        raise ValueError("entry too small")
    chunk_size, nchunks, total = struct.unpack_from(">III", d, 0)
    hdr = 12 + 4 * nchunks
    if 12 + 4 * nchunks > len(d):
        raise ValueError("entry too small for chunk table")
    stored = struct.unpack_from(f">{nchunks}I", d, 12)
    out = []
    # chunk data starts after the header+table, aligned up to 0x80
    pos = (12 + 4 * nchunks + 0x7f) & ~0x7f
    for i in range(nchunks):
        s = stored[i]
        want = min(chunk_size, total - i * chunk_size)
        blob = d[pos:pos + s]
        if len(blob) != s:
            raise ValueError(f"chunk {i} truncated: {len(blob)} != {s}")
        if s == want:
            out.append(blob)          # stored raw
        else:
            clen = struct.unpack_from(">I", blob, 0)[0]
            raw = zlib.decompress(blob[4:4 + clen])
            out.append(raw)
        pos = (pos + s + 0x7f) & ~0x7f
    data = b"".join(out)
    if expect is not None and len(data) != expect:
        raise ValueError(f"inflated size mismatch: {len(data)} != {expect}")
    return data


def read_entry(f, entry):
    f.seek(entry.offset)
    raw = f.read(entry.stored)
    if len(raw) != entry.stored:
        raise ValueError(f"short read entry #{entry.index}")
    if entry.compressed == 0:
        return raw
    return decompress_chunked_zlib(raw, entry.inflated)


def read_entry_bytes(data, entry):
    """From a full memory-mapped/bytes of the BIN."""
    raw = data[entry.offset:entry.offset + entry.stored]
    if entry.compressed == 0:
        return raw
    return decompress_chunked_zlib(raw, entry.inflated)


def test():
    ents = load_entries()
    print("entries:", len(ents))
    with open(BIN, "rb") as f:
        ok = 0
        bad = []
        for ent in ents:
            if ent.inflated == 0:
                continue
            try:
                d = read_entry(f, ent)
                assert len(d) == ent.inflated
                ok += 1
            except Exception as e:
                bad.append((ent.index, str(e)))
                if len(bad) < 10:
                    print("BAD", ent, e)
        print(f"decompressed OK: {ok}, bad: {len(bad)}")
        # dump a couple
        for i in (2, 7):
            d = read_entry(f, ents[i])
            print(f"\nentry #{i} first 128 bytes ({len(d)} bytes):")
            for j in range(0, 128, 16):
                chunk = d[j:j+16]
                print(f"{j:04X}  " + " ".join(f"{b:02X}" for b in chunk) + "  " + "".join(chr(b) if 32 <= b < 127 else "." for b in chunk))


if __name__ == "__main__":
    test()
