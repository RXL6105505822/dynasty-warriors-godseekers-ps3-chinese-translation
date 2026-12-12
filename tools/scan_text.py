# -*- coding: utf-8 -*-
"""Scan every LINKDATA entry for Japanese text (Shift-JIS, UTF-8, UTF-16) and report density."""
import struct, sys, json, re, os, time
sys.path.insert(0, r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans\work\scripts")
import ktgl

OUT = r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans\work\analysis"
os.makedirs(OUT, exist_ok=True)

SJIS_JA = re.compile(rb'(?:\x82[\x9f-\xf1]|\x83[\x40-\x96])')            # hiragana / katakana
SJIS_KANJI = re.compile(rb'(?:[\x88-\x98][\x40-\x7e\x80-\xfc]|[\x99-\x9f][\x40-\x7e\x80-\xfc]|\xe0[\x40-\x7e\x80-\xfc])')
UTF8_JA = re.compile(rb'(?:\xe3[\x81\x82][\x80-\xbf])')
UTF16BE_JA = re.compile(rb'\x30[\x42-\x93\xa1-\xf6]')
UTF16LE_JA = re.compile(rb'[\x42-\x93\xa1-\xf6]\x30')

def count(pattern, data):
    return sum(1 for _ in pattern.finditer(data))

def main():
    ents = ktgl.load_entries()
    rows = []
    t0 = time.time()
    total = 0
    with open(ktgl.BIN, "rb") as f:
        for ent in ents:
            if ent.inflated == 0:
                continue
            try:
                d = ktgl.read_entry(f, ent)
            except Exception as e:
                print("ERR", ent.index, e); continue
            total += len(d)
            n_sjis = count(SJIS_JA, d)
            n_kanji = count(SJIS_KANJI, d) if n_sjis else 0
            n_u8 = count(UTF8_JA, d)
            n_u16b = count(UTF16BE_JA, d)
            n_u16l = count(UTF16LE_JA, d)
            rows.append({
                "index": ent.index, "off": ent.offset, "inflated": ent.inflated,
                "compressed": ent.compressed,
                "sjis": n_sjis, "sjis_kanji": n_kanji,
                "utf8": n_u8, "u16be": n_u16b, "u16le": n_u16l,
            })
            if ent.index % 2000 == 0:
                print(f"progress {ent.index}/{len(ents)} {time.time()-t0:.0f}s", flush=True)
    print(f"scanned {len(rows)} entries, {total/1e9:.2f} GB, {time.time()-t0:.0f}s")
    with open(os.path.join(OUT, "scan_text.json"), "w", encoding="utf-8") as fo:
        json.dump(rows, fo)

    def top(key, n=30):
        print(f"\n=== top by {key} ===")
        for r in sorted(rows, key=lambda r: -r[key])[:n]:
            print(f"  #{r['index']:5d} inf={r['inflated']:#010x} comp={r['compressed']} sjis={r['sjis']} kanji={r['sjis_kanji']} u8={r['utf8']} u16be={r['u16be']} u16le={r['u16le']}")
    top("sjis")
    top("utf8")
    top("u16be")
    top("u16le")

if __name__ == "__main__":
    main()
