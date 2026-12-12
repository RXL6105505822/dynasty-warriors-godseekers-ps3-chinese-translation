# -*- coding: utf-8 -*-
"""Text inventory v3: accounts for the inner chunked-zlib layer inside LINKDATA entries.

For each extracted entry:
 - always analyze raw bytes
 - if entry is a 'u32 1, u32 0x0C, u32 payload_len' wrapper, analyze payload; if payload
   is chunked-zlib (same format as LINKDATA compression) inflate it and analyze the result
 - recursively (depth 3)
Text detection: valid UTF-8 runs containing Japanese kana/kanji, control bytes
0x00/0x1B allowed at boundaries. Count characters/strings; record samples.
Output: data/analysis/text_inventory_v3.json
"""
import glob, json, os, re, struct, sys, zlib

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXTRACTED = os.path.join(PROJECT, "data", "extracted")
OUT = os.path.join(PROJECT, "data", "analysis", "text_inventory_v3.json")

sys.path.insert(0, os.path.join(PROJECT, "tools"))
import ktgl

# a Japanese text run: 2+ consecutive 3-byte UTF-8 sequences (kana/kanji/fullwidth)
RUN_RE = re.compile(rb'(?:[\xe3-\xe9][\x80-\xbf]{2}){2,}')
JA_RE = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff\uff00-\uffef]")
RUBY_RE = re.compile(rb'\x1bF[012]')


def looks_like_chunked_zlib(d):
    if len(d) < 16:
        return False
    cs, n, total = struct.unpack_from(">III", d, 0)
    if cs < 0x1000 or cs & (cs - 1) or n == 0 or n > 4096:
        return False
    if total < 0x100 or total > (1 << 30):
        return False
    return True


def collect_buffers(d, depth=0, out=None):
    if out is None:
        out = []
    if depth > 4 or not d:
        return out
    out.append(d)
    # unwrap {u32 1, u32 0x0C, u32 payload_len}
    if len(d) >= 12:
        a, b, c = struct.unpack_from(">III", d, 0)
        if a == 1 and b == 0x0C and c == len(d) - 12:
            payload = d[12:]
            out.append(payload)
            collect_buffers(payload, depth + 1, out)
            return out
    # inner chunked zlib
    if looks_like_chunked_zlib(d):
        try:
            raw = ktgl.decompress_chunked_zlib(d, None)
            collect_buffers(raw, depth + 1, out)
        except Exception:
            pass
    return out


def text_stats(buffers):
    """Count Japanese text characters and strings across buffers (dedupe by content hash of runs)."""
    seen = set()
    chars = 0
    strings = 0
    ruby = 0
    samples = []
    for buf in buffers:
        ruby += buf.count(b"\x1bF0") + buf.count(b"\x1bF1") + buf.count(b"\x1bF2")
        for m in RUN_RE.finditer(buf):
            try:
                s = m.group().decode("utf-8")
            except UnicodeDecodeError:
                continue
            n = len(JA_RE.findall(s))
            if n < 2:
                continue
            key = (len(s), s)
            if key in seen:
                continue
            seen.add(key)
            chars += n
            strings += 1
            if len(samples) < 6 and n >= 4:
                samples.append(s)
    return chars, strings, ruby, samples


def main():
    files = sorted(glob.glob(os.path.join(EXTRACTED, "*.bin")))
    rows = []
    for i, p in enumerate(files):
        idx = int(os.path.basename(p).split(".")[0])
        d = open(p, "rb").read()
        bufs = collect_buffers(d)
        chars, strings, ruby, samples = text_stats(bufs)
        if chars >= 20 or (strings and ruby):
            rows.append({"index": idx, "size": len(d), "chars": chars, "strings": strings,
                         "ruby": ruby, "layers": len(bufs), "samples": samples})
        if i % 2000 == 0:
            print(f"{i}/{len(files)}", flush=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False)
    print("text entries:", len(rows))
    print("total chars:", sum(r["chars"] for r in rows))
    print("total strings:", sum(r["strings"] for r in rows))


if __name__ == "__main__":
    main()
