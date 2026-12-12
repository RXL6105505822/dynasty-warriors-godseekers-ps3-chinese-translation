# -*- coding: utf-8 -*-
"""Minimal TrueType/OpenType cmap reader: return the set of covered Unicode codepoints.

Supports 'cmap' subtable formats 4 (BMP) and 12 (UCS-4). Stdlib only.
"""
import struct


def _tables(d):
    assert d[:4] in (b"\x00\x01\x00\x00", b"OTTO", b"true", b"typ1"), d[:4]
    num = struct.unpack_from(">H", d, 4)[0]
    out = {}
    for i in range(num):
        p = 12 + i * 16
        tag = d[p:p + 4].decode("latin1")
        off, length = struct.unpack_from(">II", d, p + 8)
        out[tag] = (off, length)
    return out


def _fmt4(d, off):
    (segX2,) = struct.unpack_from(">H", d, off + 6)
    seg = segX2 // 2
    end = struct.unpack_from(f">{seg}H", d, off + 14)
    start_off = off + 16 + segX2
    start = struct.unpack_from(f">{seg}H", d, start_off)
    delta_off = start_off + segX2
    delta = struct.unpack_from(f">{seg}h", d, delta_off)
    ro_off = delta_off + segX2
    ro = struct.unpack_from(f">{seg}H", d, ro_off)
    covered = set()
    for i in range(seg):
        s, e = start[i], end[i]
        if s == 0xFFFF and e == 0xFFFF:
            continue
        if ro[i] == 0:
            for c in range(s, e + 1):
                g = (c + delta[i]) & 0xFFFF
                if g != 0:
                    covered.add(c)
        else:
            for c in range(s, e + 1):
                gpos = ro_off + i * 2 + ro[i] + 2 * (c - s)
                if gpos + 2 > len(d):
                    continue
                g = struct.unpack_from(">H", d, gpos)[0]
                if g:
                    g = (g + delta[i]) & 0xFFFF
                    covered.add(c)
    return covered


def _fmt12(d, off):
    (ngroups,) = struct.unpack_from(">I", d, off + 12)
    covered = set()
    for i in range(ngroups):
        p = off + 16 + i * 12
        s, e, g0 = struct.unpack_from(">III", d, p)
        for c in range(s, e + 1):
            covered.add(c)
    return covered


def glyph_map(d):
    """Return dict codepoint -> glyph id (best cmap subtable)."""
    tabs = _tables(d)
    off, _ = tabs["cmap"]
    (n,) = struct.unpack_from(">H", d, off + 2)
    best = None
    best_rank = -1
    for i in range(n):
        p = off + 4 + i * 8
        plat, enc, sub = struct.unpack_from(">HHI", d, p)
        sub_off = off + sub
        (fmt,) = struct.unpack_from(">H", d, sub_off)
        rank = -1
        if fmt == 12 and plat == 3 and enc == 10:
            rank = 100
        elif fmt == 4 and plat == 3 and enc == 1:
            rank = 90
        elif fmt == 12 and plat == 0:
            rank = 80
        elif fmt == 4 and plat == 0:
            rank = 70
        if rank > best_rank:
            best_rank = rank
            best = (fmt, sub_off)
    if best is None:
        return {}
    fmt, sub_off = best
    if fmt == 12:
        return {c: 0 for c in _fmt12(d, sub_off)}
    return {c: 0 for c in _fmt4(d, sub_off)}


def coverage(path):
    d = open(path, "rb").read()
    return set(glyph_map(d))


if __name__ == "__main__":
    import sys
    for p in sys.argv[1:]:
        cov = coverage(p)
        print(f"{p}: {len(cov)} codepoints")
