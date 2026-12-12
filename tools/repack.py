# -*- coding: utf-8 -*-
"""KTGL LINKDATA 条目回封装工具（PS3，大端分块 zlib）。

用途
----
把解压后的条目（data/extracted/NNNNN.bin 这类文件，或内存中的 bytes）重新封装成
LINKDATA.BIN 中存放的"分块 zlib"字节流，并验证能解压回完全相同的内容；同时统计
重压缩后的大小，用于判断"翻译后文本变长还能不能塞回原条目槽位"。

LINKDATA.IDX（大端，32 字节/条）
    u64 offset      —— 条目在 LINKDATA.BIN 中的偏移
    u64 inflated    —— 解压后大小
    u64 stored      —— 在 LINKDATA.BIN 中实际占用的字节数
    u64 compressed  —— 0 = 原样存放；1 = 分块 zlib

分块 zlib 条目（全部大端）
    u32 chunk_inflated_size          每块最大解压大小（0x10000/0x20000/0x80000）
    u32 chunk_count
    u32 total_inflated_size
    u32 stored_size[chunk_count]     每块存放长度（压缩块 = 4 + zlib 长度；原样块 = 块解压长度）
    ……头部与块表之后对齐到 0x80……
    每块：
        u32 zlib_len + zlib 流        （若该块"压缩后并不小于原样"，则整块原样存放）
        该块存放数据之后对齐到 0x80
    条目总 stored = 头部对齐 + 各块（含各自 0x80 对齐）之和。

压缩参数
--------
原游戏的 zlib 流并不能用标准 zlib 的任意 (level, memLevel, strategy) 精确复现（应为
厂商自带的 deflate 实现），因此本工具只保证"解压结果一致"，不追求"字节一致"。
实测用 level=9, memLevel=9 重压缩**未修改**的条目，平均比原 stored 还小约 0.04%，
最坏样本约 +1.1%，即重压缩本身几乎不占额外空间。

常用命令
--------
    # 抽样验证：读 BIN 中真实条目 -> 解压 -> 重压 -> 再解压 -> 逐字节比对 + 大小统计
    py -3 tools/repack.py --verify --sample 200

    # 全量验证（约 1~3 分钟，需读 6.6 GB BIN / 解压 10 GB）
    py -3 tools/repack.py --verify --all

    # 自检：各种长度/块大小的合成数据往返
    py -3 tools/repack.py --self-test

    # 查看某条目的重压结果（不写盘）
    py -3 tools/repack.py --entry 4

    # 把一个修改后的条目文件重新封装成 LINKDATA.BIN 内的存放字节
    py -3 tools/repack.py --entry 4 --new-file data/patch-test/entry4_mod.bin --out data/patch-test/entry4_stored.bin

    # 直接做"字数变长"的量化：原条目解压后追加 N 字节，看还能否放回原槽位
    py -3 tools/repack.py --entry 4 --grow-bytes 100

    # 文本条目可增长空间统计（条目列表来自 data/patch-test/text_entries.json，可 --max-index 限定）
    py -3 tools/repack.py --space-report --entries-json data/patch-test/text_entries.json
"""
import argparse
import hashlib
import json
import os
import random
import struct
import sys
import time
import zlib

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_IDX = os.path.join(PROJECT, "backup", "original", "LINKDATA.IDX")
DEFAULT_BIN = os.environ.get("LINKDATA_BIN", r"D:\PS3_GAME\USRDIR\LINKDATA.BIN")
ALIGN = 0x80
ENTRY_SIZE = 32
# 原条目里出现过的块大小（含 0x100000：早期大文件用 1 MiB 块）
KNOWN_CHUNK_SIZES = (0x10000, 0x20000, 0x40000, 0x80000, 0x100000)


# ----------------------------------------------------------------------------
# IDX / 条目读取
# ----------------------------------------------------------------------------
def align_up(n, a=ALIGN):
    return (n + a - 1) & ~(a - 1)


def load_idx(idx_path=DEFAULT_IDX):
    """返回 [{index, offset, inflated, stored, compressed, raw}] 列表（raw 为 32 字节）。"""
    with open(idx_path, "rb") as f:
        data = f.read()
    if len(data) % ENTRY_SIZE:
        raise ValueError(f"IDX 长度 {len(data)} 不是 {ENTRY_SIZE} 的整数倍")
    out = []
    for i in range(len(data) // ENTRY_SIZE):
        raw = data[i * ENTRY_SIZE:(i + 1) * ENTRY_SIZE]
        off, inf, sto, comp = struct.unpack(">QQQQ", raw)
        out.append({
            "index": i, "offset": off, "inflated": inf,
            "stored": sto, "compressed": comp, "raw": raw,
        })
    return out


def idx_bytes(entries):
    """把条目列表（须含 raw 或四个字段）序列化回 IDX 字节。"""
    out = bytearray()
    for e in entries:
        if "raw" in e and e["raw"] is not None:
            raw = e["raw"]
        else:
            raw = struct.pack(">QQQQ", e["offset"], e["inflated"], e["stored"], e["compressed"])
        if len(raw) != ENTRY_SIZE:
            raise ValueError("entry raw size != 32")
        out += raw
    return bytes(out)


def read_stored(f, entry):
    """从已打开的 LINKDATA.BIN 文件对象中读出条目存放的原始字节。"""
    f.seek(entry["offset"])
    raw = f.read(entry["stored"])
    if len(raw) != entry["stored"]:
        raise ValueError(f"条目 #{entry['index']} 读取不足：{len(raw)} != {entry['stored']}")
    return raw


def read_stored_path(bin_path, entry):
    with open(bin_path, "rb") as f:
        return read_stored(f, entry)


# ----------------------------------------------------------------------------
# 解压
# ----------------------------------------------------------------------------
def parse_stored_header(raw):
    """解析分块 zlib 条目的头部，返回 dict；不做解压。"""
    if len(raw) < 12:
        raise ValueError("条目太短，不含 12 字节头部")
    chunk_size, nchunks, total = struct.unpack_from(">III", raw, 0)
    if nchunks == 0:
        raise ValueError("chunk_count == 0")
    hdr_len = 12 + 4 * nchunks
    if hdr_len > len(raw):
        raise ValueError(f"块表越界：{hdr_len} > {len(raw)}")
    stored_sizes = list(struct.unpack_from(">%dI" % nchunks, raw, 12))
    data_start = align_up(hdr_len)
    if data_start > len(raw):
        raise ValueError(f"数据起始越界：{data_start} > {len(raw)}")
    chunk_inflated = []
    for i in range(nchunks):
        chunk_inflated.append(min(chunk_size, total - i * chunk_size))
    if any(c < 0 for c in chunk_inflated):
        raise ValueError("块参数与 total 不一致")
    if sum(chunk_inflated) != total:
        raise ValueError("块解压大小之和 != total_inflated")
    return {
        "chunk_size": chunk_size,
        "chunk_count": nchunks,
        "total": total,
        "stored_sizes": stored_sizes,
        "data_start": data_start,
        "chunk_inflated": chunk_inflated,
    }


def inflate_stored(raw, expect=None, strict_layout=True):
    """把分块 zlib 条目（在 BIN 中的存放字节）解压成原始数据。"""
    h = parse_stored_header(raw)
    pos = h["data_start"]
    out = []
    for i, s in enumerate(h["stored_sizes"]):
        want = h["chunk_inflated"][i]
        blob = raw[pos:pos + s]
        if len(blob) != s:
            raise ValueError(f"第 {i} 块截断：{len(blob)} != {s}")
        if s == want:
            out.append(blob)  # 原样存放
        else:
            if s < 4:
                raise ValueError(f"第 {i} 块太短：{s}")
            clen = struct.unpack_from(">I", blob, 0)[0]
            if 4 + clen > s:
                raise ValueError(f"第 {i} 块 zlib_len 越界：{clen} > {s - 4}")
            out.append(zlib.decompress(blob[4:4 + clen]))
        pos = align_up(pos + s)
    data = b"".join(out)
    if expect is not None and len(data) != expect:
        raise ValueError(f"解压大小不符：{len(data)} != {expect}")
    if strict_layout and pos != len(raw):
        raise ValueError(f"条目布局异常：解析结束 {pos} != stored {len(raw)}")
    return data


def read_entry_data(f, entry):
    """从 BIN 文件对象读取条目并返回解压后的数据。"""
    raw = read_stored(f, entry)
    if entry["compressed"] == 0:
        return raw
    return inflate_stored(raw, entry["inflated"])


# ----------------------------------------------------------------------------
# 重压缩
# ----------------------------------------------------------------------------
def _compress_chunk(chunk, level, mem_level, strategy, prefer_raw=True):
    c = zlib.compressobj(level, zlib.DEFLATED, 15, mem_level, strategy)
    z = c.compress(chunk) + c.flush()
    if prefer_raw and len(z) >= len(chunk):
        return chunk, True
    return struct.pack(">I", len(z)) + z, False


def repack_chunked(data, chunk_size=None, level=9, mem_level=9,
                   strategy=zlib.Z_DEFAULT_STRATEGY, prefer_raw=True,
                   layout=None):
    """把 data 重压成"分块 zlib"存放字节。

    chunk_size : 每块解压大小；None 时按 layout['chunk_size'] 或 data 长度自动选择。
    layout     : 原条目的 parse_stored_header() 结果；提供时沿用其 chunk_size
                 （翻译文本变长时通常沿用原有块大小，最贴近原格式）。
    """
    if layout is not None and chunk_size is None:
        chunk_size = layout["chunk_size"]
    if chunk_size is None:
        if len(data) <= 0:
            chunk_size = 0x10000
        elif len(data) <= 0x80000:
            chunk_size = 0x80000
        else:
            chunk_size = 0x10000
    if chunk_size <= 0 or chunk_size > 0x1000000 or (chunk_size & (chunk_size - 1)):
        raise ValueError(f"chunk_size={chunk_size:#x} 不是 1..16MiB 的 2 的幂")
    nchunks = max(1, (len(data) + chunk_size - 1) // chunk_size)
    parts, stored_sizes = [], []
    for i in range(nchunks):
        chunk = data[i * chunk_size:(i + 1) * chunk_size]
        blob, is_raw = _compress_chunk(chunk, level, mem_level, strategy, prefer_raw)
        parts.append(blob)
        stored_sizes.append(len(blob))
    hdr_len = 12 + 4 * nchunks
    head = struct.pack(">III", chunk_size, nchunks, len(data))
    head += struct.pack(">%dI" % nchunks, *stored_sizes)
    out = bytearray(head)
    out += b"\x00" * (align_up(len(out)) - len(out))
    for blob in parts:
        out += blob
        out += b"\x00" * (align_up(len(out)) - len(out))
    return bytes(out)


def repack_entry_data(entry, data, layout=None, level=9, mem_level=9,
                      strategy=zlib.Z_DEFAULT_STRATEGY, keep_compression=True):
    """按 entry 的原始语义重封装，返回 {stored_bytes, inflated, stored, compressed}。

    keep_compression=True : 原 compressed=1 的保持分块 zlib；原 compressed=0 的保持原样。
    keep_compression=False: 一律用分块 zlib（原样条目可借此获得压缩收益，但会把
                            IDX 的 compressed 标志改成 1）。
    layout : 原条目 parse_stored_header() 结果（原 compressed=1 时提供，可沿用原块大小）。
    """
    if keep_compression and entry["compressed"] == 0:
        stored = bytes(data)
        return {"stored_bytes": stored, "inflated": len(stored),
                "stored": len(stored), "compressed": 0}
    stored = repack_chunked(data, level=level, mem_level=mem_level,
                            strategy=strategy, layout=layout)
    return {"stored_bytes": stored, "inflated": len(data),
            "stored": len(stored), "compressed": 1}


# ----------------------------------------------------------------------------
# 统计 / 验证
# ----------------------------------------------------------------------------
def _sha1(data):
    return hashlib.sha1(data).hexdigest()


def verify_entries(bin_path=DEFAULT_BIN, idx_path=DEFAULT_IDX, indices=None,
                   sample=None, all_entries=False, level=9, mem_level=9,
                   seed=42):
    entries = load_idx(idx_path)
    cand = [e for e in entries if e["inflated"] > 0 and e["compressed"] == 1]
    if indices:
        want = set(indices)
        known = {e["index"] for e in entries}
        missing = want - known
        if missing:
            raise SystemExit(f"条目不存在：{sorted(missing)}")
        cand = [e for e in entries if e["index"] in want and e["inflated"] > 0
                and e["compressed"] == 1]
        skipped = sorted(want - {e["index"] for e in cand})
        if skipped:
            print(f"跳过（空条目或原样存放，无需 zlib 往返验证）：{skipped}")
    elif all_entries:
        pass
    else:
        n = sample or 100
        random.seed(seed)
        cand = random.sample(cand, min(n, len(cand)))

    t0 = time.time()
    ok, fail = 0, []
    rows = []
    with open(bin_path, "rb") as f:
        for n, e in enumerate(cand):
            try:
                raw = read_stored(f, e)
                layout = parse_stored_header(raw)
                data = inflate_stored(raw, e["inflated"])
                rep = repack_chunked(data, layout=layout, level=level, mem_level=mem_level)
                data2 = inflate_stored(rep, e["inflated"])
                if data2 != data:
                    raise ValueError("往返后内容不一致")
                ok += 1
                rows.append({
                    "index": e["index"], "inflated": e["inflated"],
                    "orig_stored": e["stored"], "repack_stored": len(rep),
                    "delta": len(rep) - e["stored"],
                    "chunk_size": layout["chunk_size"],
                    "sha1": _sha1(data),
                })
            except Exception as ex:  # noqa: BLE001 - 汇报全部失败样本
                fail.append({"index": e["index"], "error": str(ex)})
            if (n + 1) % 200 == 0:
                print(f"  ... {n + 1}/{len(cand)}  {time.time() - t0:.0f}s", flush=True)

    deltas = [r["delta"] for r in rows]
    pcts = [100.0 * r["delta"] / r["orig_stored"] for r in rows]
    summary = {
        "bin": bin_path, "idx": idx_path,
        "tested": len(cand), "ok": ok, "failed": len(fail),
        "total_inflated_tested": sum(r["inflated"] for r in rows),
        "orig_stored_total": sum(r["orig_stored"] for r in rows),
        "repack_stored_total": sum(r["repack_stored"] for r in rows),
        "bytes_delta_total": sum(deltas) if deltas else 0,
        "delta_min": min(deltas) if deltas else 0,
        "delta_max": max(deltas) if deltas else 0,
        "delta_mean": (sum(deltas) / len(deltas)) if deltas else 0,
        "pct_mean": (sum(pcts) / len(pcts)) if pcts else 0,
        "pct_worst": max(pcts) if pcts else 0,
        "elapsed_s": round(time.time() - t0, 1),
        "failures": fail[:20],
        "level": level, "mem_level": mem_level,
        "note": "redo repack of unmodified entries; decompressed bytes are identical",
    }
    if rows:
        rows.sort(key=lambda r: -r["delta"])
        summary["worst_10_delta_entries"] = rows[:10]
        summary["entries"] = rows if len(rows) <= 300 else rows[:300]
    return summary


def space_report(bin_path, idx_path, entries_json, level=9, mem_level=9):
    """对文本条目列表统计：
    - 原条目是否压缩、原 stored 大小
    - 改为分块 zlib 后 stored 大小（若原为原样存放，这就是"可增长空间"）
    - 原样再重压后 stored 与"槽位上限"的对比
    - 可增长字节数（保持同一 offset、不侵占下一条目的前提）
    """
    entries = load_idx(idx_path)
    by_index = {e["index"]: e for e in entries}
    payload = json.load(open(entries_json, encoding="utf-8"))
    if isinstance(payload, dict):
        indices = payload.get("entries") or payload.get("indices") or []
        if indices and isinstance(indices[0], dict):
            indices = [x["index"] for x in indices]
    else:
        indices = [x["index"] if isinstance(x, dict) else x for x in payload]
    # 槽位上限 = 下一条目的 offset（按 offset 排序后的相邻条目）
    by_off = sorted(entries, key=lambda e: e["offset"])
    next_off = {}
    limit_of = {}
    for i, e in enumerate(by_off):
        if i + 1 < len(by_off):
            next_off[e["index"]] = by_off[i + 1]["offset"]
            limit_of[e["index"]] = by_off[i + 1]["offset"] - e["offset"]
        else:
            next_off[e["index"]] = None
            limit_of[e["index"]] = None

    rows = []
    with open(bin_path, "rb") as f:
        for idx in indices:
            e = by_index.get(idx)
            if e is None:
                rows.append({"index": idx, "error": "IDX 中不存在"})
                continue
            if e["inflated"] == 0:
                rows.append({"index": idx, "error": "空条目"})
                continue
            try:
                data = read_entry_data(f, e)
                layout = None
                if e["compressed"] == 1:
                    layout = parse_stored_header(read_stored(f, e))
                rep = repack_chunked(data, layout=layout, level=level, mem_level=mem_level)
                slot = limit_of.get(idx)
                if e["compressed"] == 1:
                    base = e["stored"] - len(rep)  # 重压本身可省下的空间（可为负）
                    capacity = base
                    mode = "chunked"
                else:
                    base = e["stored"]
                    capacity = base - len(rep)
                    mode = "raw->chunked"
                rows.append({
                    "index": idx,
                    "mode": mode,
                    "inflated": e["inflated"],
                    "orig_stored": e["stored"],
                    "slot_limit": slot,
                    "repack_stored": len(rep),
                    "headroom_bytes": capacity,
                    "headroom_pct": round(100.0 * capacity / e["inflated"], 2) if e["inflated"] else None,
                    "chunk_size": layout["chunk_size"] if layout else None,
                    "sha1": _sha1(data),
                })
            except Exception as ex:  # noqa: BLE001
                rows.append({"index": idx, "error": str(ex)})
    ok = [r for r in rows if "error" not in r]
    return {"entries": rows, "ok": len(ok), "errors": len(rows) - len(ok)}


# ----------------------------------------------------------------------------
# 自检
# ----------------------------------------------------------------------------
def self_test(seed=1234):
    rng = random.Random(seed)
    cases = []
    # 各种长度：0、块边界附近、跨多块
    lengths = [0, 1, 100, 0x10000 - 1, 0x10000, 0x10000 + 1, 0x80000,
               0x80001, 0x155555, 3 * 0x10000 + 12345]
    for ln in lengths:
        for kind in ("random", "text", "zero"):
            if kind == "random":
                data = bytes(rng.getrandbits(8) for _ in range(min(ln, 300000)))
                if ln > 300000:
                    data = data * (ln // len(data) + 1)
            elif kind == "text":
                sample = ("吾輩は猫である。名前はまだ無い。オンラインストレージ。"
                          "天下大势，分久必合，合久必分。\n").encode("utf-8")
                data = (sample * (ln // len(sample) + 1))[:ln]
            else:
                data = b"\x00" * ln
            cases.append(data)
        for cs in KNOWN_CHUNK_SIZES:
            cases.append(None)  # 占位，实际按长度选择
            break
    ok = 0
    for data in cases:
        if data is None:
            continue
        for cs in ((0x10000,) if len(data) > 0x80000 else KNOWN_CHUNK_SIZES):
            stored = repack_chunked(data, chunk_size=cs)
            back = inflate_stored(stored, len(data))
            assert back == data, (len(data), cs)
            ok += 1
    # 验证 layout 语义：随机数据 + 原 chunk_size 沿用
    for cs in KNOWN_CHUNK_SIZES:
        data = bytes(rng.getrandbits(8) for _ in range(cs + 12345))
        stored = repack_chunked(data, chunk_size=cs)
        h = parse_stored_header(stored)
        assert h["chunk_size"] == cs and h["data_start"] == align_up(12 + 4 * h["chunk_count"])
        assert inflate_stored(stored, len(data)) == data
        ok += 1
    return {"self_test_cases": ok, "ok": True}


# ----------------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------------
def _hexdump(data, limit=256):
    out = []
    for i in range(0, min(len(data), limit), 16):
        chunk = data[i:i + 16]
        out.append(f"{i:08x}  " + " ".join(f"{b:02X}" for b in chunk) +
                   "  " + "".join(chr(b) if 32 <= b < 127 else "." for b in chunk))
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="KTGL LINKDATA 条目分块 zlib 回封装/验证")
    ap.add_argument("--bin", default=DEFAULT_BIN, help="LINKDATA.BIN 路径")
    ap.add_argument("--idx", default=DEFAULT_IDX, help="LINKDATA.IDX 路径")
    ap.add_argument("--level", type=int, default=9, help="zlib 压缩级别 1-9（默认 9）")
    ap.add_argument("--mem-level", type=int, default=9, help="zlib memLevel 1-9（默认 9）")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--verify", action="store_true", help="抽样/全量往返验证")
    g.add_argument("--self-test", action="store_true", help="合成数据自检")
    g.add_argument("--entry", type=int, help="查看单个条目")
    g.add_argument("--space-report", action="store_true", help="文本条目可增长空间统计")
    ap.add_argument("--sample", type=int, default=100, help="--verify 抽样条数（默认 100）")
    ap.add_argument("--all", action="store_true", help="--verify 全量")
    ap.add_argument("--indices", default="", help="--verify 指定条目，如 1,4,21368")
    ap.add_argument("--new-file", help="--entry 模式下用该文件内容替换条目再重压")
    ap.add_argument("--out", help="输出文件（存放字节）")
    ap.add_argument("--dump", help="输出条目解压后的数据到文件")
    ap.add_argument("--grow-bytes", type=int, default=0,
                    help="--entry 模式下在解压数据末尾追加 N 字节（模拟文本变长）")
    ap.add_argument("--grow-text", default=None, help="--entry 模式下追加的文本（UTF-8）")
    ap.add_argument("--entries-json", default=os.path.join(PROJECT, "data", "patch-test", "text_entries.json"),
                    help="--space-report 用的条目列表 JSON")
    ap.add_argument("--json-out", help="统计/报告写入 JSON 文件")
    ap.add_argument("--force-chunked", action="store_true",
                    help="--entry 模式：原样存放的条目也改成分块 zlib（用于看压缩收益）")
    args = ap.parse_args(argv)

    global _BIN_OVERRIDE
    _BIN_OVERRIDE = args.bin

    if args.self_test:
        res = self_test()
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    entries = load_idx(args.idx)

    if args.verify:
        indices = [int(x) for x in args.indices.split(",") if x.strip()] if args.indices else None
        res = verify_entries(args.bin, args.idx, indices=indices, sample=args.sample,
                             all_entries=args.all, level=args.level, mem_level=args.mem_level)
        print(json.dumps({k: v for k, v in res.items() if k not in ("entries",)},
                         ensure_ascii=False, indent=2))
        if args.json_out:
            with open(args.json_out, "w", encoding="utf-8") as f:
                json.dump(res, f, ensure_ascii=False, indent=2)
            print("写入", args.json_out)
        return 0 if res["failed"] == 0 else 1

    if args.entry is not None:
        e = entries[args.entry]
        print(json.dumps({k: v for k, v in e.items() if k != "raw"}, ensure_ascii=False))
        with open(args.bin, "rb") as f:
            raw = read_stored(f, e)
        print(f"存放字节: {len(raw)}；前 32 字节:\n" + _hexdump(raw, 32))
        layout = None
        if e["compressed"] == 1:
            layout = parse_stored_header(raw)
            print("分块头:", {k: (hex(v) if isinstance(v, int) else v)
                            for k, v in layout.items() if k != "chunk_inflated"})
            print("块存放大小:", layout["stored_sizes"][:20],
                  "..." if layout["chunk_count"] > 20 else "")
            data = inflate_stored(raw, e["inflated"])
        else:
            data = raw
        print(f"解压后 {len(data)} 字节，sha1={_sha1(data)}")
        if args.dump:
            with open(args.dump, "wb") as f:
                f.write(data)
            print("解压数据写入", args.dump)

        new_data = data
        if args.new_file:
            new_data = open(args.new_file, "rb").read()
            print(f"替换内容: {args.new_file} -> {len(new_data)} 字节")
        if args.grow_bytes:
            new_data = new_data + b" " * args.grow_bytes
            print(f"追加 {args.grow_bytes} 字节")
        if args.grow_text:
            add = args.grow_text.encode("utf-8")
            new_data = new_data + add
            print(f"追加文本 {len(add)} 字节")
        layout_use = layout if not args.force_chunked else None
        try:
            rep = repack_chunked(new_data, layout=layout_use,
                                 level=args.level, mem_level=args.mem_level)
            back = inflate_stored(rep, len(new_data))
            assert back == new_data
            print(f"重压后 stored={len(rep)} 字节（原 stored={e['stored']}，"
                  f"槽位上限={'∞' if e['compressed'] == 0 else e['stored']}）")
            if e["compressed"] == 1:
                print(f"  vs 原条目 stored: {len(rep) - e['stored']:+d} 字节")
            else:
                print(f"  原为原样存放；改为分块 zlib 可省 {e['stored'] - len(rep):+d} 字节"
                      f"（IDX compressed 将改为 1）")
            if args.out:
                with open(args.out, "wb") as f:
                    f.write(rep)
                print("存放字节写入", args.out)
        except Exception as ex:  # noqa: BLE001
            print(f"重压失败: {ex}")
            return 1
        return 0

    if args.space_report:
        res = space_report(args.bin, args.idx, args.entries_json,
                           level=args.level, mem_level=args.mem_level)
        rows = [r for r in res["entries"] if "error" not in r]
        print(f"条目 {len(rows)}（失败 {res['errors']}）")
        hdr = f"{'idx':>6} {'mode':>11} {'inflated':>10} {'orig_stored':>11} {'repack':>10} {'headroom':>10} {'%':>7}"
        print(hdr)
        for r in rows:
            print(f"{r['index']:>6} {r['mode']:>11} {r['inflated']:>10} "
                  f"{r['orig_stored']:>11} {r['repack_stored']:>10} "
                  f"{r['headroom_bytes']:>10} {str(r['headroom_pct']):>7}")
        if args.json_out:
            with open(args.json_out, "w", encoding="utf-8") as f:
                json.dump(res, f, ensure_ascii=False, indent=2)
            print("写入", args.json_out)
        return 0

    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
