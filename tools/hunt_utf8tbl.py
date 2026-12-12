# -*- coding: utf-8 -*-
"""Hunt for a UTF-8 character table (Cethleann UTF8TBL style) anywhere in the extracted entries.

UTF8TBL: each character occupies 4 bytes = UTF-8 bytes reversed, NUL padded:
  'A'      -> 41 00 00 00
  'あ' E3 81 82 -> 82 81 E3 00
  'é' C3 A9     -> A9 C3 00 00
Detect 4-byte aligned groups with byte3==0 and byte2 in 0xE0..0xEF (3-byte UTF-8 lead).
Report entries with high density and contiguous runs; also dump the decoded character run.
"""
import glob, json, os, struct, sys

import numpy as np

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXTRACTED = os.path.join(PROJECT, "data", "extracted")
OUT = os.path.join(PROJECT, "data", "font", "utf8tbl_hunt.json")

MASK_3BYTE = (0xE0, 0xEF)
CONT = (0x80, 0xBF)


def scan_entry(d):
    a = np.frombuffer(d, dtype=np.uint8)
    best = []
    n = len(a) - 3
    if n <= 0:
        return []
    for phase in range(4):
        b = a[phase:]
        m = (len(b) // 4) * 4
        if m < 4:
            continue
        q = b[:m].reshape(-1, 4)
        b0, b1, b2, b3 = q[:, 0], q[:, 1], q[:, 2], q[:, 3]
        hit = (b3 == 0) & (b2 >= MASK_3BYTE[0]) & (b2 <= MASK_3BYTE[1]) & \
              (b1 >= CONT[0]) & (b1 <= CONT[1]) & (b0 >= CONT[0]) & (b0 <= CONT[1])
        # sliding window density per 256 groups
        idx = np.nonzero(hit)[0]
        if len(idx) == 0:
            continue
        # record the hit positions (byte offsets) -> find clusters
        best.append((phase, idx * 4 + phase))
    return best


def decode_reversed(buf):
    """Decode a region made of 4-byte reversed-UTF8 groups; return (text, ok_count, bad_count)."""
    chars = []
    ok = bad = 0
    for i in range(0, len(buf) - 3, 4):
        g = buf[i:i + 4]
        # find first zero
        if g[0] == 0:
            if g[1] == 0 and g[2] == 0 and g[3] == 0:
                continue
            bad += 1
            continue
        if g[1] == 0:
            try:
                chars.append(bytes([g[0]]).decode("utf-8"))
                ok += 1
            except UnicodeDecodeError:
                bad += 1
        elif g[2] == 0:
            try:
                chars.append(bytes([g[1], g[0]]).decode("utf-8"))
                ok += 1
            except UnicodeDecodeError:
                bad += 1
        elif g[3] == 0:
            try:
                chars.append(bytes([g[2], g[1], g[0]]).decode("utf-8"))
                ok += 1
            except UnicodeDecodeError:
                bad += 1
        else:
            bad += 1
    return "".join(chars), ok, bad


def main():
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    manifest = json.load(open(os.path.join(EXTRACTED, "manifest.json"), encoding="utf-8"))
    found = []
    for ent in manifest:
        if ent["size"] == 0 or ent["size"] > (1 << 24):
            continue
        idx = ent["index"]
        d = open(os.path.join(EXTRACTED, f"{idx:05d}.bin"), "rb").read()
        for phase, positions in scan_entry(d):
            if len(positions) < 200:
                continue
            # cluster positions with gaps < 4096
            clusters = []
            cur = [positions[0]]
            for p in positions[1:]:
                if p - cur[-1] <= 4096:
                    cur.append(p)
                else:
                    clusters.append(cur)
                    cur = [p]
            clusters.append(cur)
            for cl in clusters:
                if len(cl) < 200:
                    continue
                start, end = int(cl[0]), int(cl[-1]) + 4
                text, ok, bad = decode_reversed(d[start:end])
                if ok >= 200:
                    found.append({
                        "entry": idx, "phase": phase, "start": start, "end": end,
                        "groups": ok + bad, "ok": ok, "bad": bad,
                        "text_head": text[:400], "text_len": len(text),
                    })
        if idx % 1000 == 0:
            print(idx, len(found), flush=True)
    found.sort(key=lambda r: -r["ok"])
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(found, f, ensure_ascii=False)
    print("candidates:", len(found))
    for r in found[:20]:
        print(r["entry"], hex(r["start"]), "ok", r["ok"], "bad", r["bad"], repr(r["text_head"][:80]))


if __name__ == "__main__":
    main()
