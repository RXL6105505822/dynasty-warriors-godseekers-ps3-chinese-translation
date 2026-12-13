# -*- coding: utf-8 -*-
"""Extract all PS Vita LINKDATA entries (little-endian KTGL) to data/psv/extracted/."""
import os, sys, struct, zlib

PROJ = r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans"
BASE = os.path.join(PROJ, "data", "psv", "app", "PCSH10006")
IDX = os.path.join(BASE, "LINKDATA.IDX")
BIN = os.path.join(BASE, "LINKDATA.BIN")
OUT = os.path.join(PROJ, "data", "psv", "extracted")


def decompress_chunked_zlib(d, expect=None):
    if len(d) < 12:
        raise ValueError("entry too small")
    chunk_size, nchunks, total = struct.unpack_from("<III", d, 0)
    if 12 + 4 * nchunks > len(d):
        raise ValueError("entry too small for chunk table")
    stored = struct.unpack_from(f"<{nchunks}I", d, 12)
    out = []
    pos = (12 + 4 * nchunks + 0x7F) & ~0x7F
    for i in range(nchunks):
        s = stored[i]
        want = min(chunk_size, total - i * chunk_size)
        blob = d[pos:pos + s]
        if len(blob) != s:
            raise ValueError(f"chunk {i} truncated")
        if s == want:
            out.append(blob)
        else:
            clen = struct.unpack_from("<I", blob, 0)[0]
            out.append(zlib.decompress(blob[4:4 + clen]))
        pos = (pos + s + 0x7F) & ~0x7F
    data = b"".join(out)
    if expect is not None and len(data) != expect:
        raise ValueError(f"inflated mismatch {len(data)} != {expect}")
    return data


def main():
    os.makedirs(OUT, exist_ok=True)
    idx = open(IDX, "rb").read()
    n = len(idx) // 32
    with open(BIN, "rb") as f:
        ok = 0
        bad = []
        empty = 0
        for i in range(n):
            off, inf, sto, comp = struct.unpack_from("<QQQQ", idx, i * 32)
            fn = os.path.join(OUT, f"{i:05d}.bin")
            if inf == 0:
                empty += 1
                continue
            f.seek(off)
            raw = f.read(sto)
            try:
                if comp == 0:
                    data = raw
                else:
                    data = decompress_chunked_zlib(raw, inf)
                assert len(data) == inf
            except Exception as e:
                bad.append((i, str(e)))
                continue
            open(fn, "wb").write(data)
            ok += 1
            if ok % 3000 == 0:
                print("extracted", ok, "bad", len(bad), flush=True)
    print(f"DONE entries={n} extracted={ok} empty={empty} bad={len(bad)}")
    for b in bad[:20]:
        print("BAD", b)


if __name__ == "__main__":
    main()
