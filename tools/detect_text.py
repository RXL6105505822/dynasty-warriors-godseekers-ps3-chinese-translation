# -*- coding: utf-8 -*-
"""Strict UTF-8 Japanese text inventory for KTGL LINKDATA entries.

Background
----------
`tools/extract_all.py` dumps every non-empty LINKDATA entry to
`data/extracted/NNNNN.bin` (index = LINKDATA entry id).  The game text is
UTF-8 with ESC-based markup codes, but the text is *not* always stored
directly in the entry:

  * entry #1            : plain UI/help message table (UTF-8, 0x00 separated)
  * entries 17000-17499 : plain battle/mission message tables (UTF-8 + ESC C1/C2/R)
  * entry #4/#21368/#22370 : plain LX script containers (UTF-8 + ESC F0/F1/F2 ruby)
  * entries 21268+      : the SAME KIND of LX script container, but the whole
                          inner payload is an extra zlib stream stored inside
                          the entry (e.g. #22000: zlib starts at 0x90 and
                          inflates to a 3170-byte "LX\\x00\\x13" script blob).
                          These nested blobs hold the bulk of the story /
                          event dialogue, so a naive raw-byte scan misses
                          them.

This tool therefore, for every extracted entry:
  1. runs a strict UTF-8 text detector on the raw bytes
     (a run must be made of valid UTF-8 sequences / printable ASCII /
      ESC markup codes and must contain Japanese characters),
  2. recursively finds zlib streams inside the entry (magic 78 01/5E/9C/DA),
     inflates them (depth <= 3, size/stream budget guarded) and runs the same
     detector on every inflated blob,
  3. aggregates per-entry statistics: translatable Japanese character counts
     (kana / kanji / full-width punctuation), number of text strings,
     ESC F0/F1/F2 ruby-code counts, other ESC code counts, %s style
     placeholders, LX script-block counts and shown samples.

Outputs
-------
  data/analysis/text_inventory.json   full per-entry inventory + summary
  data/analysis/text_inventory.csv    flat table, one row per text-bearing entry

Usage
-----
    py -3 tools/detect_text.py                # full run (~2-6 min)
    py -3 tools/detect_text.py --limit 500    # quick smoke test
    py -3 tools/detect_text.py --out DIR      # override data/analysis
"""
import argparse
import csv
import json
import os
import re
import sys
import time
import zlib

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_EXTRACTED = os.path.join(PROJECT, "data", "extracted")
DEFAULT_OUTDIR = os.path.join(PROJECT, "data", "analysis")

# ---------------------------------------------------------------------------
# byte patterns
# ---------------------------------------------------------------------------
# one ESC markup code, e.g. ESC F0 / ESC F1 / ESC F2 / ESC C1 / ESC R / ESC PL
ESC = rb"\x1b[A-Za-z0-9]{1,2}"

# maximal "text run": printable ASCII / tab / newline / valid strict UTF-8 /
# ESC markup codes.  0x00 and any other control byte terminate a run, so one
# regex match == one null-separated string.
TEXT_RUN = re.compile(
    rb"(?:[\x09\x0a\x0d\x20-\x7e]|" + ESC + rb"|"
    rb"[\xc2-\xdf][\x80-\xbf]|"
    rb"\xe0[\xa0-\xbf][\x80-\xbf]|"
    rb"[\xe1-\xec\xee\xef][\x80-\xbf]{2}|"
    rb"\xed[\x80-\x9f][\x80-\xbf]|"
    rb"[\xf1-\xf3][\x80-\xbf]{3}|"
    rb"\xf4[\x80-\x8f][\x80-\xbf]{2})+"
)

# "anchor": at least two consecutive Japanese glyphs (hiragana/katakana
# U+3040-U+30FF or CJK U+4E00-U+9FFF).  Binary data almost never produces this,
# so it is a very cheap and reliable prefilter that lets us skip raw binary
# without running TEXT_RUN on gigabytes of model/texture data.
# The same check written as ``(?:X){2,}`` makes the regex engine backtrack and
# is ~4x slower, while a look-ahead for the *second* glyph keeps the scan at
# ~190 MB/s on pure binary data.
JA_ANCHOR = re.compile(
    rb"[\xe3-\xe9][\x80-\xbf]{2}(?=[\xe3-\xe9][\x80-\xbf]{2})"
)

ZLIB_MAGIC = re.compile(rb"\x78[\x01\x5e\x9c\xda]")

# a single ESC code with its payload captured
ESC_RE = re.compile(rb"\x1b([A-Za-z0-9]{1,2})")

# printf-ish placeholder (%s, %d, %1$s, %02d ...)
PLACEHOLDER_RE = re.compile(r"%(?:\d+\$)?[-+ #0]*\d*(?:\.\d+)?[sdifuxXc%]")

# LX script container magic (Koei "LX\x00\x13" chunk)
LX_MAGIC = b"LX\x00\x13"

# heuristics used only for reporting "how much of the raw text is dev filler"
# (Japanese release data is full of unused-reserve slot strings, e.g.
#  "予備37" / "スキル２５５の効果説明が入ります" / "ゲームヘルプ24が入ります").
DEV_PH_RE = re.compile(
    r"(の説明が入ります|の説明文を表示|^ゲームヘルプ[0-9０-９]+が入ります$"
    r"|予備|^スキル[0-9０-９]+$|^アイテム[0-9０-９]+$"
    r"|^シナリオ[0-9０-９]+$|^シナリオ[0-9０-９]+の説明"
    r"|^(DLC)?攻撃タイプ[0-9０-９]+|^DLC"
    r"|^汎用[・]|^(計略|汎用)[0-9０-９]+$)")
# pure-katakana strings = Japanese name readings (オウゲンキ / シャクビオウケン ...)
READING_RE = re.compile(r"^[\u30a0-\u30ff\u30fc]+$")

MARGIN = 256          # bytes of context kept around each Japanese anchor
MAX_DEPTH = 3         # raw entry = depth 0, inflated blobs = depth 1..3
MAX_STREAM_OUT = 64 << 20    # max bytes inflated from one zlib stream
MAX_ENTRY_OUT = 256 << 20    # max bytes inflated per entry (all streams)
MAX_ENTRY_STREAMS = 4000     # max zlib streams processed per entry
FEED = 1 << 20        # zlib input feed size

KANA_RANGES = ((0x3040, 0x30FF), (0x31F0, 0x31FF), (0xFF66, 0xFF9F))
KANJI_RANGES = ((0x3400, 0x4DBF), (0x4E00, 0x9FFF), (0xF900, 0xFAFF),
                (0x3005, 0x3007))
PUNCT_RANGES = ((0x3000, 0x3004), (0x3008, 0x303F), (0xFF01, 0xFF60),
                (0x2010, 0x2027), (0x2030, 0x205E), (0x00B7, 0x00B7))


def _in_ranges(cp, ranges):
    for lo, hi in ranges:
        if lo <= cp <= hi:
            return True
    return False


def new_acc():
    return {
        "ja_chars": 0, "kana": 0, "kanji": 0, "punct": 0,
        "ascii": 0, "chars_total": 0,
        "strings": 0,            # text runs containing Japanese
        "strings_all": 0,        # all text runs (incl. ASCII-only)
        "f0": 0, "f1": 0, "f2": 0, "esc_other": 0,
        "placeholders": 0,
        "dev_strings": 0, "dev_ja": 0,
        "reading_strings": 0, "reading_ja": 0,
        "zlib_streams": 0, "zlib_out_bytes": 0,
        "lx_raw": 0, "lx_nested": 0,
        "layer_ja": {},
        "samples": [],
    }


def _count_text(s, layer, acc):
    """Count characters of one strictly-decoded text piece."""
    ja = kana = kanji = punct = ascii_ = 0
    for ch in s:
        cp = ord(ch)
        if _in_ranges(cp, KANA_RANGES):
            kana += 1
        elif _in_ranges(cp, KANJI_RANGES):
            kanji += 1
        elif _in_ranges(cp, PUNCT_RANGES):
            punct += 1
        elif 0x20 <= cp < 0x7F:
            ascii_ += 1
        continue
    n_ja = kana + kanji + punct
    acc["kana"] += kana
    acc["kanji"] += kanji
    acc["punct"] += punct
    acc["ascii"] += ascii_
    acc["ja_chars"] += n_ja
    acc["chars_total"] += len(s)
    key = str(layer)
    acc["layer_ja"][key] = acc["layer_ja"].get(key, 0) + n_ja
    return n_ja


def _decode_piece(raw):
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("utf-8", "replace")


def _sample_string(raw, maxlen=120):
    """Render a text run with ESC codes shown as {F0}/{C1}/... markers."""
    disp = ESC_RE.sub(lambda m: b"{" + m.group(1) + b"}", raw)
    disp = disp.decode("utf-8", "replace").strip()
    if len(disp) > maxlen:
        disp = disp[:maxlen] + "…"
    return disp


def analyze_run(raw, layer, acc):
    """Statistics + samples for one null-separated text run."""
    acc["strings_all"] += 1
    n_ja = 0
    pos = 0
    for em in ESC_RE.finditer(raw):
        piece = raw[pos:em.start()]
        if piece:
            n_ja += _count_text(_decode_piece(piece), layer, acc)
        code = em.group(1)
        if code == b"F0":
            acc["f0"] += 1
        elif code == b"F1":
            acc["f1"] += 1
        elif code == b"F2":
            acc["f2"] += 1
        else:
            acc["esc_other"] += 1
        pos = em.end()
    piece = raw[pos:]
    if piece:
        n_ja += _count_text(_decode_piece(piece), layer, acc)

    if n_ja <= 0:
        return
    acc["strings"] += 1
    plain = _decode_piece(ESC_RE.sub(b"", raw))
    if DEV_PH_RE.search(plain):
        acc["dev_strings"] += 1
        acc["dev_ja"] += n_ja
    elif READING_RE.match(plain.strip()):
        acc["reading_strings"] += 1
        acc["reading_ja"] += n_ja
    if len(acc["samples"]) < 6:
        disp = _sample_string(raw)
        if len(disp) >= 3:
            acc["samples"].append({"layer": layer, "text": disp, "ja": n_ja})
    # placeholders are counted on the rendered form (markers removed)
    rendered = ESC_RE.sub(b"", raw).decode("utf-8", "replace")
    n_ph = len(PLACEHOLDER_RE.findall(rendered))
    if n_ph:
        acc["placeholders"] += n_ph


def analyze_text(blob, layer, acc):
    """Deep/extract all Japanese text runs from one blob."""
    n = len(blob)
    if n < 4:
        return
    intervals = []
    for m in JA_ANCHOR.finditer(blob):
        s = m.start() - MARGIN
        if s < 0:
            s = 0
        e = m.end() + 3 + MARGIN      # +3 = the second glyph of the anchor pair
        if e > n:
            e = n
        if intervals and s <= intervals[-1][1]:
            if e > intervals[-1][1]:
                intervals[-1][1] = e
        else:
            intervals.append([s, e])
    if not intervals:
        return
    covered = sum(e - s for s, e in intervals)
    if covered > n * 0.6:               # text dominates this blob: scan it whole
        intervals = [None]
    elif len(intervals) > 200000:       # pathological binary noise, clamp
        intervals = intervals[:200000]

    for iv in intervals:
        piece = blob if iv is None else blob[iv[0]:iv[1]]
        for m in TEXT_RUN.finditer(piece):
            analyze_run(m.group(), layer, acc)


def try_zlib(blob, pos):
    """Try to inflate one zlib stream starting at blob[pos].

    Returns (inflated_bytes, consumed_bytes) or None.  Requires o.eof, i.e. the
    zlib adler32 checksum matched -- random binary data practically never
    passes this, which keeps false positives at zero.
    """
    n = len(blob)
    if n - pos < 8:
        return None
    mv = memoryview(blob)
    o = zlib.decompressobj()
    out = bytearray()
    p = min(n, pos + 4096)          # cheap first probe: random data fails fast
    try:
        out += o.decompress(mv[pos:p])
    except zlib.error:
        return None
    while not o.eof and p < n:
        q = min(n, p + FEED)
        try:
            out += o.decompress(mv[p:q])
        except zlib.error:
            return None
        p = q
        if len(out) > MAX_STREAM_OUT:
            return None
    if not o.eof:
        return None
    consumed = p - len(o.unused_data) - pos
    if consumed <= 0:
        return None
    return bytes(out), consumed


def process_blob(blob, layer, acc, budget):
    """Scan one blob: text statistics now, nested zlib streams recursively."""
    analyze_text(blob, layer, acc)

    if layer >= MAX_DEPTH:
        return
    if budget["streams"] >= MAX_ENTRY_STREAMS:
        return
    if budget["out"] >= MAX_ENTRY_OUT:
        return

    skip_until = 0
    for m in ZLIB_MAGIC.finditer(blob):
        pos = m.start()
        if pos < skip_until:
            continue
        res = try_zlib(blob, pos)
        if res is None:
            continue
        out, consumed = res
        if len(out) < 24:
            continue
        skip_until = pos + consumed
        budget["streams"] += 1
        budget["out"] += len(out)
        acc["zlib_streams"] += 1
        acc["zlib_out_bytes"] += len(out)
        if layer == 0:
            acc["lx_raw"] += blob.count(LX_MAGIC)
            child = 1
        else:
            child = layer + 1
        acc["lx_nested"] += out.count(LX_MAGIC)
        if child <= MAX_DEPTH:
            process_blob(out, child, acc, budget)
        if budget["streams"] >= MAX_ENTRY_STREAMS or budget["out"] >= MAX_ENTRY_OUT:
            break


def classify(idx, acc):
    """Content category.

    The categories are derived from the empirically verified block layout of
    LINKDATA (see docs/03-text-inventory.md): several long contiguous index
    ranges are homogeneous tables of one content type, which was confirmed by
    sampling every range.  Inside a range the rules fall back to content
    heuristics.
    """
    ja = acc["ja_chars"]
    if ja < 20:
        return "non_text"
    # Japanese prose always contains kana.  Long binary blocks (models, textures,
    # audio) can accidentally yield a few hundred valid CJK code points inside
    # the +-256 byte windows around random anchors, but essentially no kana.
    if acc["kana"] < max(5, ja * 0.05):
        return "binary_noise"
    # --- per-range categories (verified by sampling; see docs) ------------
    if idx == 1:
        return "system_ui"                 # 6 LX sub-banks: network/save/UI/master data
    if idx == 3:
        return "battle_barks"              # battle barks / officer lines & announcements
    if idx == 16732:
        return "battle_system_msg"         # in-battle system messages
    if 17037 <= idx <= 17077:
        return "tutorial_battle"           # tutorial ("指南戦闘") objectives & tips
    if 17078 <= idx <= 17313:
        return "battle_objective"          # mission objectives + battle hints
    if 17337 <= idx <= 17613:
        return "battle_event"              # in-battle event dialogue
    if 21268 <= idx <= 21287:
        return "story_recap"               # chapter recaps / narration summaries
    if idx in (21368, 22370) or acc["f0"] + acc["f1"] + acc["f2"] > 3:
        return "story_ruby"                # story scenes with F0/F1/F2 ruby markup
    if 21000 <= idx < 22500 or idx == 4:
        return "story_scene"               # ADV story / event dialogue
    return "text_other"


def scan_entry(idx, data, compressed, acc_extra=None):
    acc = new_acc()
    budget = {"streams": 0, "out": 0}
    process_blob(data, 0, acc, budget)
    ja = acc["ja_chars"]
    row = {
        "index": idx,
        "size": len(data),
        "compressed": compressed,
        "ja_chars": ja,
        "kana_kanji": acc["kana"] + acc["kanji"],
        "kana": acc["kana"],
        "kanji": acc["kanji"],
        "punct": acc["punct"],
        "ascii": acc["ascii"],
        "kana_ratio": round(acc["kana"] / ja, 4) if ja else 0.0,
        "chars_total": acc["chars_total"],
        "strings": acc["strings"],
        "strings_all": acc["strings_all"],
        "f0": acc["f0"],
        "f1": acc["f1"],
        "f2": acc["f2"],
        "esc_other": acc["esc_other"],
        "placeholders": acc["placeholders"],
        "dev_strings": acc["dev_strings"],
        "dev_ja": acc["dev_ja"],
        "reading_strings": acc["reading_strings"],
        "reading_ja": acc["reading_ja"],
        "zlib_streams": acc["zlib_streams"],
        "zlib_out_bytes": acc["zlib_out_bytes"],
        "lx_raw": acc["lx_raw"],
        "lx_nested": acc["lx_nested"],
        "layer_ja": acc["layer_ja"],
        "kind": classify(idx, acc),
        "samples": acc["samples"],
    }
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--extracted", default=DEFAULT_EXTRACTED)
    ap.add_argument("--out", default=DEFAULT_OUTDIR)
    ap.add_argument("--limit", type=int, default=0, help="only first N non-empty entries")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    manifest_path = os.path.join(args.extracted, "manifest.json")
    with open(manifest_path, encoding="utf-8") as f:
        manifest = json.load(f)
    manifest = [m for m in manifest if m.get("size", 0) > 0]
    if args.limit:
        manifest = manifest[:args.limit]
    print(f"entries with data: {len(manifest)}", flush=True)

    rows = []
    t0 = time.time()
    total_bytes = 0
    for n, m in enumerate(manifest):
        idx = m["index"]
        path = os.path.join(args.extracted, f"{idx:05d}.bin")
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError as e:
            print(f"  !! cannot read #{idx}: {e}", file=sys.stderr, flush=True)
            continue
        if len(data) != m["size"]:
            print(f"  !! size mismatch #{idx}: {len(data)} != {m['size']}",
                  file=sys.stderr, flush=True)
        total_bytes += len(data)
        rows.append(scan_entry(idx, data, m.get("compressed", -1)))
        if (n + 1) % 500 == 0 or n + 1 == len(manifest):
            el = time.time() - t0
            rate = total_bytes / max(el, 1e-9) / 1e6
            print(f"progress {n+1}/{len(manifest)}  {total_bytes/1e9:.2f}GB  "
                  f"{el:.0f}s  {rate:.0f}MB/s", flush=True)

    elapsed = time.time() - t0
    rows.sort(key=lambda r: -r["ja_chars"])

    # ---- summary -----------------------------------------------------
    text_rows = [r for r in rows if r["kind"] != "non_text"
                 and r["kind"] != "binary_noise"]
    strong_rows = [r for r in text_rows if r["ja_chars"] >= 200]
    big_rows = [r for r in text_rows if r["ja_chars"] >= 1000]
    kinds = {}
    for r in text_rows:
        k = r["kind"]
        d = kinds.setdefault(k, {"entries": 0, "ja_chars": 0, "kana_kanji": 0})
        d["entries"] += 1
        d["ja_chars"] += r["ja_chars"]
        d["kana_kanji"] += r["kana_kanji"]
    summary = {
        "entries_scanned": len(rows),
        "bytes_scanned": total_bytes,
        "text_entries": len(text_rows),
        "text_entries_ja_ge_200": len(strong_rows),
        "text_entries_ja_ge_1000": len(big_rows),
        "total_ja_chars": sum(r["ja_chars"] for r in text_rows),
        "total_kana_kanji": sum(r["kana_kanji"] for r in text_rows),
        "total_kana": sum(r["kana"] for r in text_rows),
        "total_kanji": sum(r["kanji"] for r in text_rows),
        "total_punct": sum(r["punct"] for r in text_rows),
        "total_strings": sum(r["strings"] for r in text_rows),
        "total_f0_f1_f2": sum(r["f0"] + r["f1"] + r["f2"] for r in text_rows),
        "total_placeholders": sum(r["placeholders"] for r in text_rows),
        "total_zlib_streams": sum(r["zlib_streams"] for r in text_rows),
        "total_zlib_out_bytes": sum(r["zlib_out_bytes"] for r in text_rows),
        "ja_chars_from_raw_layer": sum(
            r["layer_ja"].get("0", 0) for r in text_rows),
        "ja_chars_from_nested_layers": sum(
            v for r in text_rows for k, v in r["layer_ja"].items() if k != "0"),
        "binary_noise_ja_chars": sum(
            r["ja_chars"] for r in rows if r["kind"] == "binary_noise"),
        "dev_placeholder_strings": sum(r["dev_strings"] for r in text_rows),
        "dev_placeholder_ja": sum(r["dev_ja"] for r in text_rows),
        "katakana_reading_strings": sum(r["reading_strings"] for r in text_rows),
        "katakana_reading_ja": sum(r["reading_ja"] for r in text_rows),
        "effective_translation_ja": sum(r["ja_chars"] for r in text_rows)
        - sum(r["dev_ja"] for r in text_rows) - sum(r["reading_ja"] for r in text_rows),
        "kinds": kinds,
    }
    meta = {
        "tool": "tools/detect_text.py",
        "generated": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "elapsed_sec": round(elapsed, 1),
        "extracted_dir": os.path.relpath(args.extracted, PROJECT),
        "params": {
            "margin": MARGIN, "max_depth": MAX_DEPTH,
            "max_stream_out": MAX_STREAM_OUT, "max_entry_out": MAX_ENTRY_OUT,
            "max_entry_streams": MAX_ENTRY_STREAMS,
        },
    }
    out_json = os.path.join(args.out, "text_inventory.json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump({"meta": meta, "summary": summary, "entries": rows},
                  f, ensure_ascii=False, indent=1)

    csv_cols = ["index", "kind", "ja_chars", "kana_kanji", "kana", "kanji", "punct", "ascii",
                "kana_ratio", "chars_total", "strings", "strings_all",
                "f0", "f1", "f2",
                "esc_other", "placeholders", "dev_strings", "dev_ja",
                "reading_strings", "reading_ja",
                "zlib_streams", "zlib_out_bytes",
                "lx_raw", "lx_nested", "size", "compressed", "sample1"]
    out_csv = os.path.join(args.out, "text_inventory.csv")
    with open(out_csv, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(csv_cols)
        for r in rows:
            if r["kind"] in ("non_text", "binary_noise"):
                continue
            w.writerow([r["index"], r["kind"], r["ja_chars"], r["kana_kanji"],
                        r["kana"], r["kanji"], r["punct"], r["ascii"], r["kana_ratio"],
                        r["chars_total"],
                        r["strings"], r["strings_all"], r["f0"], r["f1"],
                        r["f2"], r["esc_other"], r["placeholders"],
                        r["dev_strings"], r["dev_ja"],
                        r["reading_strings"], r["reading_ja"],
                        r["zlib_streams"], r["zlib_out_bytes"], r["lx_raw"],
                        r["lx_nested"], r["size"], r["compressed"],
                        (r["samples"][0]["text"].replace("\n", "\\n")
                         .replace("\r", "") if r["samples"] else "")])

    print(f"\nwrote {out_json}")
    print(f"wrote {out_csv}")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print("\ntop entries:")
    for r in rows[:25]:
        print(f"  #{r['index']:5d} kind={r['kind']:<17s} ja={r['ja_chars']:7d} "
              f"kana={r['kana']:6d} strings={r['strings']:5d} "
              f"zlib={r['zlib_streams']} size={r['size']:>9d}")
        if r["samples"]:
            print(f"        {r['samples'][0]['text'][:100]}")


if __name__ == "__main__":
    main()
