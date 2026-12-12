# -*- coding: utf-8 -*-
"""Build a curated export of the project artifacts (no game files) for GitHub.

Target: C:\\Users\\ranxi\\Documents\\deepseek-harness\\ps3trans-gh
"""
import os, shutil, sys

PROJ = r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans"
OUT = r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans-gh"

COPY_DIRS = [
    "docs",
    "tools",
    "data/translation",
    "data/font/vendor",
]
# individual files / dirs to include (relative to PROJ)
COPY_FILES = [
    "README.md",
    "data/font/charset.json",
    "data/font/charset_jisx0213.json",
    "data/font/coverage.json",
    "data/font/entry_tags.json",
    "data/font/fonts.json",
    "data/font/game_text_charset.json",
    "data/font/game_text_freq.json",
    "data/font/game_text_map.json",
    "data/font/game_text_map_extra.json",
    "data/font/jpn_font_charset.json",
    "data/font/manual_extra_map.json",
    "data/font/outside_chars_counts.json",
    "data/font/remap_eval.json",
    "data/font/report.json",
    "data/font/simplified_to_jis_map.json",
    "data/font/substitutes.json",
    "data/font/text_charset.json",
    "data/font/utf8tbl_hunt.json",
    "data/font/utf8tbl_hunt.log",
    "data/analysis/_verify631.json",
    "data/analysis/text_inventory_final.json",
    "data/analysis/text_inventory_small.json",
    "data/analysis/text_inventory.csv",
    "data/analysis/text_volume_quick.json",
    "data/analysis/zh_validation_barks.json",
    "data/analysis/zh_validation_battle.json",
    "data/analysis/zh_validation_entry1.json",
    "data/analysis/zh_validation_objective.json",
    "data/analysis/zh_validation_story1.json",
    "data/analysis/zh_validation_story2.json",
    "data/analysis/zh_validation_sysmsg.json",
    "data/analysis/zh_validation_tutorial.json",
    "data/analysis/cp932-tables/entry17336_rows.jsonl",
    "data/analysis/cp932-tables/entry17636_rows.jsonl",
    "data/analysis/cp932-tables/report.json",
    "data/analysis/cp932-tables/17336_message_rows.txt",
    "data/analysis/cp932-tables/17636_dialogue_rows.txt",
    "data/analysis/cp932-tables/text_occurrences.json",
    "data/patch2/verify-v4.json",
    "data/patch2/manifest-zh-v1.json",
    "data/patch2/iso-state.json",
]

SKIP_SUFFIX = (".pyc",)
SKIP_NAMES = {"__pycache__"}


def should_skip(name):
    return name in SKIP_NAMES or name.endswith(SKIP_SUFFIX)


def copy_tree(src, dst):
    for dp, dn, fn in os.walk(src):
        dn[:] = [d for d in dn if not should_skip(d)]
        rel = os.path.relpath(dp, src)
        target_dir = os.path.join(dst, rel) if rel != "." else dst
        os.makedirs(target_dir, exist_ok=True)
        for f in fn:
            if should_skip(f):
                continue
            shutil.copy2(os.path.join(dp, f), os.path.join(target_dir, f))


def main():
    if os.path.exists(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)
    for d in COPY_DIRS:
        src = os.path.join(PROJ, d.replace("/", os.sep))
        if os.path.isdir(src):
            copy_tree(src, os.path.join(OUT, d.replace("/", os.sep)))
        else:
            print("WARN missing dir:", d)
    for f in COPY_FILES:
        src = os.path.join(PROJ, f.replace("/", os.sep))
        if not os.path.isfile(src):
            print("WARN missing file:", f)
            continue
        dst = os.path.join(OUT, f.replace("/", os.sep))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
    # summary
    total = 0
    n = 0
    for dp, dn, fn in os.walk(OUT):
        for f in fn:
            total += os.path.getsize(os.path.join(dp, f))
            n += 1
    print(f"export files={n} total={total/1e6:.2f} MB -> {OUT}")


if __name__ == "__main__":
    main()
