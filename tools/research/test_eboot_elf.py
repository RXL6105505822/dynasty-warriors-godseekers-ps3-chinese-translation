# -*- coding: utf-8 -*-
"""Build a test ISO whose EBOOT.BIN is replaced by the decrypted ELF (padded to same size).
This tests whether RPCS3 accepts a decrypted ELF in EBOOT.BIN (needed for font-table patching).

Usage: py -3 tools/research/test_eboot_elf.py
"""
import os, sys, shutil, hashlib

PROJ = r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans"
sys.path.insert(0, os.path.join(PROJ, "tools"))
import iso_patch

SRC_ISO = os.path.join(PROJ, "data", "patch2", "game.zh-v4.iso")
TEST_ISO = os.path.join(PROJ, "data", "patch2", "test-eboot-elf.iso")
ELF = os.path.join(PROJ, "data", "rpcs3-debug", "decrypt", "EBOOT.elf")
SELF_SIZE = 11454176


def main():
    if not os.path.exists(SRC_ISO):
        raise SystemExit("missing v4 iso")
    if os.path.exists(TEST_ISO):
        print("test iso already exists, deleting:", TEST_ISO)
        os.remove(TEST_ISO)
    print("copying", SRC_ISO, "->", TEST_ISO)
    shutil.copyfile(SRC_ISO, TEST_ISO)
    print("copied, size", os.path.getsize(TEST_ISO))

    elf = open(ELF, "rb").read()
    print("elf size", len(elf))
    if len(elf) > SELF_SIZE:
        raise SystemExit("elf larger than SELF size")
    padded = elf + b"\x00" * (SELF_SIZE - len(elf))

    img = iso_patch.UdfImage(SRC_ISO)
    try:
        info = img.file_info("PS3_GAME/USRDIR/EBOOT.BIN")
    finally:
        img.close()
    print("EBOOT.BIN info_len", info["info_len"], "extents", [(hex(e["iso_offset"]), e["len"]) for e in info["extents"]])
    if info["info_len"] != SELF_SIZE:
        raise SystemExit(f"unexpected EBOOT size {info['info_len']} != {SELF_SIZE}")

    with open(TEST_ISO, "r+b") as f:
        for e in info["extents"]:
            f.seek(e["iso_offset"])
            print("write", hex(e["iso_offset"]), e["len"])
            f.write(padded[:e["len"]])
            padded = padded[e["len"]:]
        f.flush()
        os.fsync(f.fileno())
    print("patched EBOOT with padded ELF; written bytes =", SELF_SIZE - len(padded))

    # verify ELF magic at offset of first extent
    with open(TEST_ISO, "rb") as f:
        f.seek(info["extents"][0]["iso_offset"])
        head = f.read(8)
    print("EBOOT head now:", head.hex(), "(7f454c46 expected)")


if __name__ == "__main__":
    main()
