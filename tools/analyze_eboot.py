# -*- coding: utf-8 -*-
"""Analyze EBOOT.BIN: confirm decrypted ELF, extract useful strings (ASCII, Shift-JIS)."""
import re, struct, sys, os

EBOOT = r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans\backup\original\EBOOT.BIN"
OUT = r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans\data\analysis"
os.makedirs(OUT, exist_ok=True)

def main():
    d = open(EBOOT, "rb").read()
    print("size:", len(d))
    print("first 64 bytes:", d[:64].hex())
    print("magic:", d[:4])
    if d[:4] == b"\x7fELF":
        ei_class, ei_data = d[4], d[5]
        e_type, e_machine, e_version = struct.unpack_from(">HHI", d, 16)
        print(f"ELF class={ei_class} data={ei_data} type={e_type:#x} machine={e_machine:#x} version={e_version:#x}")
        # header layout for PPU (32-bit BE): e_entry at 24, e_phoff 28, e_shoff 32
        if ei_class == 1:
            e_entry, e_phoff, e_shoff = struct.unpack_from(">III", d, 24)
            print(f"entry={e_entry:#x} phoff={e_phoff:#x} shoff={e_shoff:#x}")
    # ascii strings
    strings = [(m.start(), m.group().decode("latin1")) for m in re.finditer(rb"[\x20-\x7e]{6,}", d)]
    print("ascii strings:", len(strings))
    # shift-jis strings
    sjis = []
    for m in re.finditer(rb"(?:[\x81-\x9f\xe0-\xef][\x40-\x7e\x80-\xfc]|[\x20-\x7e]){6,}", d):
        try:
            s = m.group().decode("cp932")
        except UnicodeDecodeError:
            continue
        if any("\u3040" <= ch <= "\u30ff" or "\u4e00" <= ch <= "\u9fff" for ch in s):
            sjis.append((m.start(), s))
    print("sjis strings:", len(sjis))
    with open(os.path.join(OUT, "eboot_strings.txt"), "w", encoding="utf-8") as f:
        f.write("=== ASCII strings ===\n")
        for off, s in strings:
            f.write(f"{off:#08x}  {s}\n")
        f.write("\n=== Shift-JIS strings ===\n")
        for off, s in sjis:
            f.write(f"{off:#08x}  {s}\n")
    # keyword search in ascii
    for kw in ("font", "Font", "FONT", "message", "Message", "text", "Text", "TEXT", "KTSL", "G1T", "cellFont", "shift-jis", "ShiftJIS", "sjis", "SJIS", "utf8", "UTF-8", "msg"):
        hits = [off for off, s in strings if kw in s]
        if hits:
            print(f"keyword {kw!r}: {len(hits)}")

if __name__ == "__main__":
    main()
