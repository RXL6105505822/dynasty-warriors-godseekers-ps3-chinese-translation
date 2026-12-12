# -*- coding: utf-8 -*-
"""Analyze the LX text block structure.

An LX block: magic 'LX\x00\x13' + u16 size + ... ; contains a table of text lines and
per-line records. This script locates:
  - text string offsets (Japanese UTF-8 runs)
  - candidate line records {u32 id, u32 offset} where string == offset + 0x14
and infers header layout for several sample blocks.
"""
import re, struct, sys
sys.path.insert(0, r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans\tools")
import ktgl

RUN = re.compile(rb'(?:[\xe3-\xe9][\x80-\xbf]{2}){1,}')


def get_inflated(entry_idx):
    d = open(rf"C:\Users\ranxi\Documents\deepseek-harness\ps3trans\data\extracted\{entry_idx:05d}.bin", "rb").read()
    a, b, c = struct.unpack_from(">III", d, 0)
    if a == 1 and b == 0x0C and c == len(d) - 12:
        d = d[12:]
        return ktgl.decompress_chunked_zlib(d, None)
    return d


def blocks(data, recursive=True):
    """Yield (offset, block_bytes) for each LX block found."""
    i = 0
    n = len(data)
    while True:
        j = data.find(b"LX\x00\x13", i)
        if j < 0 or j + 8 > n:
            break
        size = struct.unpack_from(">H", data, j + 4)[0]
        if 0x20 <= size <= n - j:
            yield j, data[j:j + size]
            i = j + size
        else:
            i = j + 1


def analyze(tag, block):
    size = struct.unpack_from(">H", block, 4)[0]
    print(f"\n===== {tag}: block size {size:#x} =====")
    head = " ".join(f"{b:02x}" for b in block[:40])
    print("head:", head)
    # find string offsets
    starts = []
    for m in RUN.finditer(block):
        if len(m.group()) >= 3:
            starts.append(m.start())
    print("first strings:", [hex(s) for s in starts[:12]], f"count={len(starts)}")
    # candidate table: search region 0x10..first_start for 8-byte records (id, off) with
    # 0x14-byte record header before text: block[off+0x14:...] decodes as japanese or starts string
    best = None
    for tstart in range(0x0C, min(0x100, len(block))):
        recs = []
        p = tstart
        while p + 8 <= len(block):
            idv, off = struct.unpack_from(">II", block, p)
            if off == 0xFFFFFFFF or idv == 0xFFFFFFFF:
                # empty line entries are common; accept if off small
                if off >= size:
                    break
                recs.append((idv, off))
                p += 8
                continue
            if off < 0x40 or off + 0x14 >= size:
                break
            if block[off + 0x14:off + 0x14 + 3] in (b"\xe3", b"\xe4", b"\xe5", b"\xe6", b"\xe7", b"\xe8", b"\xe9"):
                recs.append((idv, off))
                p += 8
                continue
            # allow empty text (0x00) as well
            if block[off + 0x14] == 0:
                recs.append((idv, off))
                p += 8
                continue
            break
        if best is None or len(recs) > best[1]:
            best = (tstart, len(recs), p)
    print("best table guess: start=%#x count=%d end=%#x" % (best[0], best[1], best[2]))
    tstart, cnt, tend = best
    # dump header words before tstart
    print("header u32:", [hex(struct.unpack_from(">I", block, i)[0]) for i in range(0, min(tstart, 0x20), 4)])
    # show first 6 records and the record headers
    for k in range(min(cnt, 8)):
        idv, off = struct.unpack_from(">II", block, tstart + k * 8)
        rec = block[off:off + 0x14]
        s = block[off + 0x14:off + 0x14 + 40]
        try:
            txt = s.split(b"\x00")[0].decode("utf-8", "replace")
        except Exception:
            txt = "?"
        print(f"  rec{k}: id={idv:#x} off={off:#x} rechdr={rec.hex()} text={txt!r}")


def main():
    idxs = [int(x) for x in sys.argv[1:]] or [21268, 21368, 21869, 3]
    for idx in idxs:
        data = get_inflated(idx)
        bl = list(blocks(data))
        print(f"\n########## entry #{idx}: {len(bl)} LX blocks, data {len(data)} ##########")
        for j, b in bl[:3]:
            analyze(f"#{idx} LX@{j:#x}", b)


if __name__ == "__main__":
    main()
