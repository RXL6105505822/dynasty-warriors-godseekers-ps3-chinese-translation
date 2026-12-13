# -*- coding: utf-8 -*-
"""Build a test ISO with a patched LINKDATA entry (default #7 font atlas).

Handles compressed (chunked zlib) entries: repack payload, write stored bytes into the same
BIN slot, update the IDX record (stored size only, same offset), all inside an ISO copy.
"""
import os, sys, shutil, struct, hashlib

PROJ = r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans"
sys.path.insert(0, os.path.join(PROJ, "tools"))
import iso_patch
import repack

V4 = os.path.join(PROJ, "data", "patch2", "game.zh-v4.iso")
ORIG_IDX = os.path.join(PROJ, "backup", "original", "LINKDATA.IDX")


def main():
    args = sys.argv
    payload_path = os.path.join(PROJ, "data", "font", "research", "atlas_patched.bin")
    if "--payload" in args:
        payload_path = args[args.index("--payload") + 1]
    entry = 7
    if "--entry" in args:
        entry = int(args[args.index("--entry") + 1])
    out = os.path.join(PROJ, "data", "patch2", "test-atlas.iso")
    if "--out" in args:
        out = args[args.index("--out") + 1]
    source = V4
    if "--source-iso" in args:
        source = args[args.index("--source-iso") + 1]
    inplace = "--inplace" in args
    payload = open(payload_path, "rb").read()

    entries = repack.load_idx(ORIG_IDX)
    e = entries[entry]
    print("entry #%d: off=%#x inflated=%d stored=%d compressed=%d" %
          (entry, e["offset"], e["inflated"], e["stored"], e["compressed"]))

    img = iso_patch.UdfImage(source)
    try:
        bin_info = img.file_info("PS3_GAME/USRDIR/LINKDATA.BIN")
        idx_info = img.file_info("PS3_GAME/USRDIR/LINKDATA.IDX")
        stored_ranges = img.map_file_offset(bin_info["extents"], e["offset"], e["stored"])
        idx_off = entry * 32
        idx_ranges = img.map_file_offset(idx_info["extents"], idx_off, 32)
    finally:
        img.close()

    with open(source, "rb") as f:
        rec = b""
        for a, ln in idx_ranges:
            f.seek(a)
            rec += f.read(ln)
        cur = struct.unpack(">QQQQ", rec)
        print("v4 idx record:", [hex(x) for x in cur])
        data = b""
        for a, ln in stored_ranges:
            f.seek(a)
            data += f.read(ln)
    if cur[0] != e["offset"] or cur[1] != e["inflated"]:
        raise SystemExit("v4 changed entry #7 layout!")

    layout = repack.parse_stored_header(data)
    rep = repack.repack_entry_data(e, payload, layout=layout, keep_compression=True)
    print("repacked: stored", rep["stored"], "inflated", rep["inflated"])

    offs = sorted({ent["offset"] for ent in entries if ent["inflated"] > 0})
    idx = offs.index(e["offset"])
    slot = (offs[idx + 1] - e["offset"]) if idx + 1 < len(offs) else (os.path.getsize(source) - e["offset"])
    print("slot size", slot, "needed", rep["stored"])
    if rep["stored"] > slot:
        raise SystemExit("new stored does not fit in original slot")

    new_rec = struct.pack(">QQQQ", e["offset"], rep["inflated"], rep["stored"], 1)
    if not inplace:
        if os.path.exists(out):
            os.remove(out)
        print("copying", source, "->", out)
        shutil.copyfile(source, out)
    else:
        out = source
        print("in-place patch:", out)
    with open(out, "r+b") as f:
        pos = 0
        for a, ln in stored_ranges:
            f.seek(a)
            n = min(ln, len(rep["stored_bytes"]) - pos)
            if n <= 0:
                break
            f.write(rep["stored_bytes"][pos:pos + n])
            pos += n
        for a, ln in idx_ranges:
            f.seek(a)
            f.write(new_rec)
        f.flush()
        os.fsync(f.fileno())
    print("written:", out, os.path.getsize(out))

    with open(out, "rb") as f:
        data = b""
        for a, ln in stored_ranges:
            f.seek(a)
            data += f.read(ln)
    raw = data[:rep["stored"]]
    dec = repack.inflate_stored(raw, e["inflated"])
    ok = dec == payload
    print("verify inflated:", len(dec), "match:", ok)
    if not ok:
        raise SystemExit("verify failed")


if __name__ == "__main__":
    main()
