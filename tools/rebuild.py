# -*- coding: utf-8 -*-
"""文本回写：重建 XL(LX19) 文本表 + 递归重建 DataTable 容器 + 内层 chunked-zlib 重压缩。

用途
----
把「解压后的 LINKDATA 条目 payload」（如 data/extracted/00001.bin）中的日文文本替换成译文，
产出新的 payload（可直接交给 tools/iso_patch.py 的 manifest 打回 ISO）。

支持的数据结构（全部来自 docs/02-linkdata-format.md、docs/research/text-format-research.md）：

    payload
      = DataTable        u32 count; count*{u32 offset,u32 size}; 子项按 4 字节对齐
          = XL 表        "LX" 0x13 头(16B) + 列类型 + 行数组 + NUL 结尾字符串池
          = chunked-zlib u32 chunk_size/chunk_count/total + stored[] + 0x80 对齐的块
          = DataTable    （多层嵌套，如条目 #1 = DT -> DT -> 6 张 XL 表）
          = RAW          （其余二进制资源，原样保留）

覆盖表 JSON（真实译文覆盖表格式，由主 agent 提供）
-----------------------------------------------
    {
      "entry": 1,
      "overrides": [
        {"path": [0, 5], "row": 123, "field": 0, "text": "最终 UTF-8 文本（可含 ESC 控制字符）"},
        ...
      ]
    }

* ``path``  = tools/parse_text_container.py 里 Node.path（条目 #1 的 6 张表是 [0,0]..[0,5]；
             内层 chunked-zlib 里的表是 [0,"zlib"] 这种形式）。
* ``row``   = 该表 walk_rows() 的行号。
* ``field`` = 行内 cell 列索引（walk_rows 的 cells 下标），必须对应 StringPointer 列(0x00)。
              条目 #1 的 6 张表 opcodes=(0x00,)，所以恒为 0。
* 未出现在 overrides 里的行：字符串**逐字节保持原样**。
* ``text`` 可为空串（表示空文本）；不能包含 NUL（0x00 是字符串终止符）。
  也接受 ``text_b64``（base64 编码的 UTF-8 字节，便于承载不可见字节）。

回写规则（docs/research/text-format-research.md §10）
-----------------------------------------------------
1. XL 表：行数组原样复制（只改 StringPointer 列）；字符串池按"行序"重建，
   同一原始指针（共享字符串）在未覆盖行之间保持共享；块内 block_size 字段
   = 新块长 & 0xFFFF（>64 KiB 时 u16 截断，与游戏原行为一致）；
   version/types/sets/width/table_offset/data_offset 不变。
2. DataTable：子项 offset 从 align4(4+8*count) 起逐个 align4 排布，size = 子项新长度；
   容器总长 = align4(最后一个子项结束位置)——对 2,170 个原始容器验证 100% 成立。
3. 内层 chunked-zlib：解压 -> 重建内部 -> 按原 chunk_size（0x10000）重新分块压缩，
   u32 zlib_len + zlib 流；块与块之间 0x80 对齐。
4. 最外层 wrapper：条目 #1 的根就是一个 count=1 的 DataTable（{u32 1, u32 0x0C, u32 len}），
   由规则 2 自动重建。

自检（默认开启，失败则非 0 退出）
--------------------------------
* 新 payload 能重新被 parse_text_container.parse_payload 解析，节点树与原树同构；
* 被覆盖行文本 == 覆盖文本（逐字节）；未覆盖行文本与原文件逐字节一致；
* 非文本列、表头字段(type/version/sets/width/...)、非覆盖子表字节不变；
* 容器 offset 满足 align4 规则、容器长度 == align4(末尾)。

常用命令
--------
    # 生成合成覆盖表（确定性；含 token、长段落、空串等边界）
    py -3 tools/rebuild.py --entry 1 --gen-synthetic data/patch2/overrides-synth.json

    # 只做自检（不写输出）
    py -3 tools/rebuild.py --entry 1 --overrides data/patch2/overrides-synth.json --dry-run

    # 回写并输出新 payload + 报告
    py -3 tools/rebuild.py --entry 1 --overrides data/patch2/overrides-synth.json `
        --out data/patch2/entry1_new.bin --report data/patch2/rebuild-report.json

    # 内层 chunked-zlib 递归用例（DataTable -> zlib -> XL）
    py -3 tools/rebuild.py --entry 21268 --gen-synthetic data/patch2/overrides-synth-21268.json `
        --out data/patch2/test/entry21268_new.bin

退出码：0=成功；2=覆盖表校验失败；3=自检失败；1=其它错误。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import struct
import sys

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(TOOLS_DIR)
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

import parse_text_container as P  # noqa: E402
import repack  # noqa: E402

XL_MAGIC = b"LX"
DEFAULT_EXTRACTED = os.path.join(PROJECT, "data", "extracted")
DEFAULT_OUT_DIR = os.path.join(PROJECT, "data", "patch2")
ALIGN = 4
STRING_POINTER = 0x00
NULL_POINTER = 0xFFFFFFFF

# ESC 控制码 / printf 占位符（仅用于合成覆盖表与报告，不参与回写逻辑）
TOKEN_RE = re.compile(rb"\x1b[A-Za-z0-9]{1,2}|%[0-9]*[sd]")


class RebuildError(Exception):
    """回写/自检失败。"""


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------
def align_up(n, a=ALIGN):
    return (n + a - 1) & ~(a - 1)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha1_bytes(data):
    return hashlib.sha1(data).hexdigest()


def node_path_str(path):
    return "/".join(str(x) for x in path) if path else "(root)"


# ---------------------------------------------------------------------------
# 容器树（比 parse_payload 多带原始字节，便于重建）
# ---------------------------------------------------------------------------
class RNode:
    __slots__ = ("kind", "path", "raw", "children", "inflated", "table")

    def __init__(self, kind, path, raw=b"", children=None, inflated=None, table=None):
        self.kind = kind          # 'datatable' | 'xl' | 'zlib' | 'raw'
        self.path = tuple(path)
        self.raw = raw
        self.children = children or []
        self.inflated = inflated
        self.table = table

    def __repr__(self):
        return f"RNode({self.path}, {self.kind}, size={len(self.raw)})"


def collect_tree(buf, path=(), depth=0, max_depth=16):
    """把 payload 递归解析成 RNode 树（判定顺序与 parse_payload 一致：XL -> DataTable -> zlib）。"""
    if depth > max_depth:
        return RNode("raw", path, raw=bytes(buf))
    if len(buf) >= 16 and buf[:2] == XL_MAGIC:
        try:
            table = P.XLTable(bytes(buf))
        except P.ParseError:
            table = None
        if table is not None:
            return RNode("xl", path, raw=bytes(buf), table=table)
    pairs = P.parse_datatable(buf)
    if pairs is not None:
        node = RNode("datatable", path, raw=bytes(buf))
        node.children = [
            collect_tree(buf[off:off + size], path + (i,), depth + 1, max_depth)
            for i, (off, size) in enumerate(pairs)
        ]
        return node
    inflated = P.decompress_chunked_zlib(bytes(buf))
    if inflated is not None:
        node = RNode("zlib", path, raw=bytes(buf), inflated=inflated)
        node.children = [collect_tree(inflated, path + ("zlib",), depth + 1, max_depth)]
        return node
    return RNode("raw", path, raw=bytes(buf))


def walk_tree(node):
    yield node
    for child in node.children:
        yield from walk_tree(child)


def tree_index(root):
    return {node.path: node for node in walk_tree(root)}


# ---------------------------------------------------------------------------
# XL 表重建
# ---------------------------------------------------------------------------
def rebuild_xl(node, overrides):
    """重建一个 XL 表。

    overrides: {(row, col): bytes}，col 必须是 StringPointer 列。
    返回 (new_block_bytes, stats)。
    """
    table = node.table
    raw = node.raw
    base = table.data_offset
    row_bytes = table.sets * table.width
    row_array = bytearray(raw[base:base + row_bytes])
    # 每列在行内的字节偏移
    col_pos = []
    pos = 0
    for op in table.opcodes:
        col_pos.append(pos)
        pos += P.COLUMNS[op][1]

    pool = bytearray()
    ptr_map = {}          # 原始指针值 -> 新指针值（未覆盖行之间保持共享关系）
    text_cells = 0
    replaced = 0
    out_of_range = 0
    non_pool = 0
    for row in range(table.sets):
        row_base = row * table.width
        for col, op in enumerate(table.opcodes):
            if op != STRING_POINTER:
                continue
            text_cells += 1
            rel = row_base + col_pos[col]
            orig = struct.unpack_from(">I", raw, base + rel)[0]
            key = (row, col)
            if key in overrides:
                data = overrides[key]
                new_off = row_bytes + len(pool)      # 指针相对 data_offset，字符串区在行数组之后
                pool += data + b"\x00"
                replaced += 1
            elif orig == NULL_POINTER:
                new_off = NULL_POINTER
            elif orig in ptr_map:
                new_off = ptr_map[orig]
            else:
                start = base + orig
                if start >= len(raw) or orig < row_bytes:
                    # 越界指针 / 指向行数组的异常指针：保持原始数值不动（不重建字符串池）
                    new_off = orig
                    if start >= len(raw):
                        out_of_range += 1
                    else:
                        non_pool += 1
                else:
                    end = raw.find(b"\x00", start)
                    if end < 0:
                        end = len(raw)
                    text = raw[start:end]
                    new_off = row_bytes + len(pool)
                    pool += text + b"\x00"
                    ptr_map[orig] = new_off
            struct.pack_into(">I", row_array, rel, new_off)

    new_len = base + len(row_array) + len(pool)
    head = bytearray(raw[:base])
    struct.pack_into(">H", head, 4, new_len & 0xFFFF)   # block_size：>64KB 按 u16 截断
    block = bytes(head) + bytes(row_array) + bytes(pool)
    stats = {
        "path": list(node.path),
        "orig_size": len(raw),
        "new_size": len(block),
        "delta": len(block) - len(raw),
        "sets": table.sets,
        "width": table.width,
        "opcodes": list(table.opcodes),
        "text_cells": text_cells,
        "replaced": replaced,
        "orig_strings": len(ptr_map),
        "new_strings": replaced + len(ptr_map),
        "block_size_field": new_len & 0xFFFF,
        "out_of_range_ptrs": out_of_range,
        "non_pool_ptrs": non_pool,
    }
    return block, stats


# ---------------------------------------------------------------------------
# DataTable 重建
# ---------------------------------------------------------------------------
def build_datatable(children_bytes):
    """按 4 字节对齐规则重建 DataTable；容器总长 = align4(最后一个子项结束)。"""
    n = len(children_bytes)
    header_len = 4 + 8 * n
    pairs = []
    cur = header_len
    for blob in children_bytes:
        off = align_up(cur, ALIGN)
        pairs.append((off, len(blob)))
        cur = off + len(blob)
    total = align_up(cur, ALIGN)
    out = bytearray(total)                    # 预分配，对齐填充自动为 0x00
    struct.pack_into(">I", out, 0, n)
    for i, (off, size) in enumerate(pairs):
        struct.pack_into(">II", out, 4 + 8 * i, off, size)
        out[off:off + size] = children_bytes[i]
    return bytes(out)


# ---------------------------------------------------------------------------
# 内层 chunked-zlib 重建
# ---------------------------------------------------------------------------
def rebuild_zlib(node, inner_bytes, level=9, mem_level=9):
    """把新解压内容按原 chunk_size 重新分块压缩，并校验解压往返一致。"""
    chunk_size = None
    try:
        layout = repack.parse_stored_header(node.raw)
        chunk_size = layout["chunk_size"]
    except Exception:  # noqa: BLE001 - 布局异常时退回默认 0x10000
        chunk_size = None
    if chunk_size is None:
        chunk_size = 0x10000
    stored = repack.repack_chunked(inner_bytes, chunk_size=chunk_size,
                                   level=level, mem_level=mem_level)
    back = repack.inflate_stored(stored, len(inner_bytes))
    if back != inner_bytes:
        raise RebuildError(f"内层 chunked-zlib 往返不一致: {node_path_str(node.path)}")
    return stored


# ---------------------------------------------------------------------------
# 递归重建
# ---------------------------------------------------------------------------
def rebuild_node(node, affected, overrides_by_path, tables, level=9, mem_level=9):
    """返回该节点的全新字节；子树若不受覆盖影响则原样返回。"""
    if node.path not in affected:
        return node.raw
    if node.kind == "xl":
        block, stats = rebuild_xl(node, overrides_by_path[node.path])
        tables.append(stats)
        return block
    if node.kind == "datatable":
        children = [rebuild_node(c, affected, overrides_by_path, tables, level, mem_level)
                    for c in node.children]
        return build_datatable(children)
    if node.kind == "zlib":
        inner = rebuild_node(node.children[0], affected, overrides_by_path, tables,
                             level, mem_level)
        return rebuild_zlib(node, inner, level=level, mem_level=mem_level)
    raise RebuildError(
        f"覆盖表指向了不支持回写的节点类型 {node.kind}: {node_path_str(node.path)}")


def compute_affected(paths):
    """所有覆盖路径及其前缀（祖先容器都需要重建）。"""
    affected = set()
    for path in paths:
        for i in range(len(path) + 1):
            affected.add(path[:i])
    return affected


# ---------------------------------------------------------------------------
# 覆盖表读取 / 校验
# ---------------------------------------------------------------------------
def load_overrides_file(path):
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, list):
        return None, data, {}
    if not isinstance(data, dict):
        raise RebuildError(f"覆盖表格式错误（应为对象或数组）: {path}")
    overrides = data.get("overrides")
    if overrides is None:
        raise RebuildError(f"覆盖表缺少 overrides 字段: {path}")
    return data.get("entry"), overrides, data


def parse_override_text(item, index):
    if "text" in item:
        text = item["text"]
        if not isinstance(text, str):
            raise RebuildError(f"overrides[{index}].text 不是字符串")
        return text.encode("utf-8")
    if "text_b64" in item:
        import base64
        return base64.b64decode(item["text_b64"])
    raise RebuildError(f"overrides[{index}] 缺少 text/text_b64")


def validate_overrides(root, entries, entry=None, allow_entry_mismatch=False,
                       max_errors=40):
    """校验并分组覆盖项。返回 (by_path, errors)。by_path: {path: {(row,col): bytes}}"""
    index = tree_index(root)
    errors = []
    by_path = {}
    seen = set()
    for i, item in enumerate(entries):
        try:
            if not isinstance(item, dict):
                raise RebuildError("条目不是对象")
            raw_path = item.get("path")
            if not isinstance(raw_path, list):
                raise RebuildError("缺少 path 数组")
            path = tuple(raw_path)
            node = index.get(path)
            if node is None:
                raise RebuildError(f"path {list(path)} 不存在")
            if node.kind != "xl":
                raise RebuildError(f"path {list(path)} 是 {node.kind} 节点，不是 XL 表")
            if "row" not in item:
                raise RebuildError("缺少 row")
            row = int(item["row"])
            field = int(item.get("field", 0))
            table = node.table
            if not (0 <= row < table.sets):
                raise RebuildError(f"row {row} 越界（sets={table.sets}）")
            if not (0 <= field < len(table.opcodes)):
                raise RebuildError(f"field {field} 越界（列数={len(table.opcodes)}）")
            if table.opcodes[field] != STRING_POINTER:
                raise RebuildError(
                    f"field {field} 不是 StringPointer 列（opcode={table.opcodes[field]:#x}）")
            data = parse_override_text(item, i)
            if b"\x00" in data:
                raise RebuildError("文本包含 NUL(0x00)，字符串会被截断")
            key = (path, row, field)
            if key in seen:
                raise RebuildError(f"重复覆盖 path={list(path)} row={row} field={field}")
            seen.add(key)
            by_path.setdefault(path, {})[(row, field)] = data
        except RebuildError as ex:
            if len(errors) < max_errors:
                errors.append(f"overrides[{i}]: {ex}")
    if entry is not None and len(entries) and not allow_entry_mismatch:
        pass  # entry 校验在 apply_overrides 里做（需要覆盖表元数据）

    return by_path, errors


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def apply_overrides(payload, entries, entry=None, meta=None,
                    allow_entry_mismatch=False, level=9, mem_level=9):
    """对 payload 应用覆盖，返回 (new_payload, report)。校验失败抛 RebuildError。"""
    meta = meta or {}
    decl_entry = meta.get("entry")
    if entry is not None and decl_entry is not None and decl_entry != entry \
            and not allow_entry_mismatch:
        raise RebuildError(
            f"覆盖表声明 entry={decl_entry}，但目标条目是 entry={entry}"
            "（确需覆盖请加 --allow-entry-mismatch）")

    root = collect_tree(payload)
    by_path, errors = validate_overrides(root, entries, entry=entry,
                                         allow_entry_mismatch=allow_entry_mismatch)
    if errors:
        raise RebuildError("覆盖表校验失败：\n  " + "\n  ".join(errors))

    all_paths = set()
    for path in by_path:
        node = tree_index(root)[path]
        if node.kind != "xl":
            raise RebuildError(f"path {list(path)} 不是 XL 表")
        all_paths.add(path)
    affected = compute_affected(all_paths)

    tables = []
    new_payload = rebuild_node(root, affected, by_path, tables,
                               level=level, mem_level=mem_level)

    report = {
        "entry": entry,
        "overrides_file": meta.get("overrides_file"),
        "overrides_total": len(entries),
        "overrides_applied": sum(len(v) for v in by_path.values()),
        "tables_touched": [list(p) for p in sorted(by_path, key=lambda x: tuple(map(str, x)))],
        "tables": tables,
        "orig_size": len(payload),
        "new_size": len(new_payload),
        "delta": len(new_payload) - len(payload),
        "orig_sha256": sha256_bytes(payload),
        "new_sha256": sha256_bytes(new_payload),
    }

    checks = verify_rebuild(root, new_payload, by_path, report)
    report["checks"] = checks
    report["ok"] = all(v for k, v in checks.items() if k != "notes")
    return new_payload, report


def verify_rebuild(orig_root, new_payload, by_path, report):
    """独立自检：重新解析新 payload，逐项比对。"""
    checks = {}
    notes = []
    try:
        new_root = collect_tree(new_payload)
    except Exception as ex:  # noqa: BLE001
        raise RebuildError(f"新 payload 解析异常: {ex}")
    orig_index = tree_index(orig_root)
    new_index = tree_index(new_root)

    # 1) 节点树同构（路径 + 类型）
    checks["tree_same"] = set(orig_index) == set(new_index) and all(
        orig_index[p].kind == new_index[p].kind for p in orig_index)

    # 2) parse_payload 也能解析（游戏侧解析入口）
    try:
        parsed = list(P.parse_payload(new_payload, max_depth=16))
        parsed_orig = list(P.parse_payload(orig_root.raw, max_depth=16))
        checks["parse_payload_ok"] = bool(parsed) and len(parsed) == len(parsed_orig)
        report["stats"] = {"parse_payload_nodes": len(parsed),
                           "parse_payload_tables": sum(1 for n in parsed if n.kind == "xl")}
    except Exception as ex:  # noqa: BLE001
        checks["parse_payload_ok"] = False
        notes.append(f"parse_payload 异常: {ex}")

    # 3) XL 表：表头字段 / block_size / 文本逐字节
    override_ok = True
    untouched_ok = True
    header_ok = True
    nontext_ok = True
    unchanged_tables_ok = True
    touched = set(by_path)
    for path, onode in orig_index.items():
        if onode.kind != "xl":
            continue
        nnode = new_index.get(path)
        if nnode is None or nnode.kind != "xl":
            header_ok = False
            continue
        ot, nt = onode.table, nnode.table
        if (ot.version, ot.types, ot.sets, ot.width, ot.table_offset, ot.data_offset) != (
                nt.version, nt.types, nt.sets, nt.width, nt.table_offset, nt.data_offset):
            header_ok = False
        if nt.file_size != (len(nnode.raw) & 0xFFFF):
            header_ok = False
        if path not in touched:
            if nnode.raw != onode.raw:
                unchanged_tables_ok = False
        expected = by_path.get(path, {})
        for row in range(ot.sets):
            # 用行数组直接读，避免 walk_rows 的 O(n^2)
            o_cells = _row_cells(ot, onode.raw, row)
            n_cells = _row_cells(nt, nnode.raw, row)
            if len(o_cells) != len(n_cells):
                nontext_ok = False
                continue
            for col, op in enumerate(nt.opcodes):
                oval = n_cells[col][1]
                oval_orig = o_cells[col][1]
                if op == STRING_POINTER:
                    key = (row, col)
                    if key in expected:
                        if oval != expected[key]:
                            override_ok = False
                    else:
                        if oval != oval_orig:
                            untouched_ok = False
                else:
                    if oval != oval_orig:
                        nontext_ok = False
    checks["xl_header_ok"] = header_ok
    checks["text_overrides_ok"] = override_ok
    checks["text_untouched_ok"] = untouched_ok
    checks["nontext_cells_ok"] = nontext_ok
    checks["untouched_tables_identical"] = unchanged_tables_ok

    # 4) 容器结构：offset 对齐规则 / 长度 = align4(末尾)
    checks["container_ok"] = _check_containers(new_root)

    # 5) 条目 #1 形态的 wrapper 校验（根为 count=1 的 DataTable，首个子项 offset=0x0C）
    checks["wrapper_ok"] = True
    if new_root.kind == "datatable":
        n = struct.unpack_from(">I", new_root.raw, 0)[0]
        if n == 1:
            off, size = struct.unpack_from(">II", new_root.raw, 4)
            checks["wrapper_ok"] = (off == 0x0C and size == len(new_root.raw) - 0x0C)
            if not checks["wrapper_ok"]:
                notes.append(f"wrapper 异常: off={off:#x} size={size} len={len(new_root.raw)}")
        elif n <= 3:
            notes.append(f"根 DataTable 有 {n} 个子项（非 #1 的 1 子项形态）")

    # 6) 覆盖项全部落地
    checks["overrides_consumed"] = report["overrides_applied"] == report["overrides_total"]

    # 7) 内层 zlib 包装可解压且长度一致
    zlib_ok = True
    for path, nnode in new_index.items():
        if nnode.kind == "zlib":
            inner = P.decompress_chunked_zlib(nnode.raw)
            if inner is None or len(inner) != len(nnode.inflated):
                zlib_ok = False
            elif inner != nnode.inflated:
                zlib_ok = False
    checks["zlib_wrapper_ok"] = zlib_ok

    checks["notes"] = notes
    return checks


def _row_cells(table, raw, row):
    """返回该行各列的 (opcode, value)；StringPointer 列的 value 是 '字符串原始字节' 或 None。"""
    base = table.data_offset
    pos = base + row * table.width
    out = []
    off = 0
    for op in table.opcodes:
        if op == STRING_POINTER:
            value = struct.unpack_from(">I", raw, pos + off)[0]
            off += 4
            if value == NULL_POINTER:
                out.append((op, None))
                continue
            start = base + value
            if start >= len(raw):
                out.append((op, None))
                continue
            end = raw.find(b"\x00", start)
            if end < 0:
                end = len(raw)
            out.append((op, raw[start:end]))
        elif op == 0xFF:
            out.append((op, None))
        else:
            fmt = P.FMT[op]
            size = P.COLUMNS[op][1]
            out.append((op, struct.unpack_from(fmt, raw, pos + off)[0]))
            off += size
    return out


def _check_containers(root):
    """校验重建后所有 DataTable 的 offset 对齐规则与容器长度约定。"""
    ok = True
    for node in walk_tree(root):
        if node.kind != "datatable":
            continue
        pairs = P.parse_datatable(node.raw)
        if pairs is None:
            return False
        cur = 4 + 8 * len(pairs)
        for off, size in pairs:
            if off != align_up(cur, ALIGN):
                ok = False
            cur = off + size
        if len(node.raw) != align_up(cur, ALIGN):
            ok = False
    return ok


# ---------------------------------------------------------------------------
# 独立文本校验（供 build_patch.py 从 ISO 直读校验时复用）
# ---------------------------------------------------------------------------
def verify_text(payload_orig, payload_new, expected_by_path, max_examples=20):
    """对比原 payload 与新 payload 的所有 XL 文本表。

    expected_by_path: {path: {(row, col): bytes}}（覆盖项）
    返回 {"overrides_ok","untouched_ok","tables_checked","cells_checked","mismatches":[...]}
    """
    orig_root = collect_tree(payload_orig)
    new_root = collect_tree(payload_new)
    oi = tree_index(orig_root)
    ni = tree_index(new_root)
    overrides_ok = True
    untouched_ok = True
    tables = 0
    cells = 0
    mismatches = []
    for path, onode in oi.items():
        if onode.kind != "xl":
            continue
        nnode = ni.get(path)
        if nnode is None or nnode.kind != "xl":
            mismatches.append({"path": list(path), "error": "XL 表在新 payload 中缺失或类型变了"})
            overrides_ok = untouched_ok = False
            continue
        tables += 1
        ot, nt = onode.table, nnode.table
        if (ot.sets, ot.width, ot.opcodes) != (nt.sets, nt.width, nt.opcodes):
            mismatches.append({"path": list(path), "error": "表头/sets/width/opcodes 不一致"})
            overrides_ok = untouched_ok = False
            continue
        expected = expected_by_path.get(path, {})
        for row in range(ot.sets):
            oc = _row_cells(ot, onode.raw, row)
            nc = _row_cells(nt, nnode.raw, row)
            for col, op in enumerate(nt.opcodes):
                if op != STRING_POINTER:
                    if oc[col][1] != nc[col][1]:
                        mismatches.append({"path": list(path), "row": row, "col": col,
                                           "error": "非文本列不一致"})
                        untouched_ok = False
                    continue
                cells += 1
                key = (row, col)
                a, b = oc[col][1], nc[col][1]
                if key in expected:
                    if b != expected[key]:
                        overrides_ok = False
                        if len(mismatches) < max_examples:
                            mismatches.append({
                                "path": list(path), "row": row, "col": col,
                                "kind": "override", "expected": repr(expected[key]),
                                "actual": repr(b)})
                elif a != b:
                    untouched_ok = False
                    if len(mismatches) < max_examples:
                        mismatches.append({
                            "path": list(path), "row": row, "col": col,
                            "kind": "untouched",
                            "expected": repr(a)[:120], "actual": repr(b)[:120]})
    return {"overrides_ok": overrides_ok, "untouched_ok": untouched_ok,
            "tables_checked": tables, "cells_checked": cells,
            "mismatches": mismatches}


# ---------------------------------------------------------------------------
# 合成覆盖表（用于打通链路 / 自测；真实译文由主 agent 提供）
# ---------------------------------------------------------------------------
def gen_synthetic_overrides(payload, entry=None, target=18):
    """生成确定性的合成覆盖表（含 token、长段落、多行、空串等边界情况）。"""
    root = collect_tree(payload)
    xls = [n for n in walk_tree(root) if n.kind == "xl"]
    if not xls:
        raise RebuildError("payload 中没有 XL 文本表，无法生成合成覆盖")

    used = set()
    picked = []

    def text_col(table):
        for i, op in enumerate(table.opcodes):
            if op == STRING_POINTER:
                return i
        raise RebuildError(f"表 {table.sets} 行没有 StringPointer 列")

    def rows(node):
        col = text_col(node.table)
        out = []
        for row in range(node.table.sets):
            cells = _row_cells(node.table, node.raw, row)
            value = cells[col][1]
            if value:
                out.append((row, col, value))
        return out

    def take(node, pred=None, limit=1):
        added = []
        for row, col, value in rows(node):
            if len(added) >= limit:
                break
            if (node.path, row, col) in used:
                continue
            if pred is not None and not pred(value):
                continue
            added.append((node.path, row, col, value))
            used.add((node.path, row, col))
        return added

    # 1) 前 3 张表各 2 条简单文本 + 后 3 张表各 1 条
    labels = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    li = 0
    for node in xls[:3]:
        for path, row, col, _v in take(node, limit=2):
            picked.append({"path": list(path), "row": row, "field": col,
                           "text": f"测试文本{labels[li % 26]}", "kind": "simple"})
            li += 1
    for node in xls[3:6]:
        for path, row, col, _v in take(node, limit=1):
            picked.append({"path": list(path), "row": row, "field": col,
                           "text": f"测试文本{labels[li % 26]}", "kind": "simple"})
            li += 1

    # 2) 含 %s/%d 占位符的行：保留占位符
    def has_printf(v):
        return TOKEN_RE.search(v) is not None and b"%" in v

    for node in xls:
        for path, row, col, value in take(node, has_printf, limit=2):
            toks = [t for t in TOKEN_RE.findall(value) if t.startswith(b"%")]
            text = "测试" + toks[0].decode("latin-1") + "效果文本"
            picked.append({"path": list(path), "row": row, "field": col,
                           "text": text, "kind": "printf_token"})

    # 3) 含 ESC 颜色控制码的行：保留成对 [C1]/[R]
    def has_color(v):
        return b"\x1bC" in v or b"\x1bR" in v

    for node in xls:
        for path, row, col, value in take(node, has_color, limit=2):
            prefix = b"\x1bC1" if b"\x1bC" in value else b""
            suffix = b"\x1bR" if b"\x1bR" in value else b""
            text = (prefix + "测试彩色文本".encode("utf-8") + suffix).decode("utf-8")
            picked.append({"path": list(path), "row": row, "field": col,
                           "text": text, "kind": "esc_color"})
            break_marker = True  # noqa: F841

    # 4) 含换行的行：多行替换（0x0A 保持在 text 里）
    for node in xls:
        found = take(node, lambda v: b"\n" in v, limit=1)
        if found:
            path, row, col, _v = found[0]
            picked.append({"path": list(path), "row": row, "field": col,
                           "text": "测试第一行\n测试第二行\n测试第三行", "kind": "multiline"})
            break

    # 5) 长段落（约 300+ 字节，含换行与标点）
    long_text = ("测试长段落：天地玄黄，宇宙洪荒。日月盈昃，辰宿列张。" * 4
                 + "\n第二行：这一段用于验证字符串池变长后偏移/容器长度/重压缩是否仍然正确。"
                 + "\n第三行：数字 12345、英文 ABC、标点符号【】、％占位符 %s。")
    for node in reversed(xls):
        found = take(node, limit=1)
        if found:
            path, row, col, _v = found[0]
            picked.append({"path": list(path), "row": row, "field": col,
                           "text": long_text, "kind": "long_paragraph"})
            break

    # 6) 空串（验证"文本变短"路径）
    for node in reversed(xls):
        found = take(node, limit=1)
        if found:
            path, row, col, _v = found[0]
            picked.append({"path": list(path), "row": row, "field": col,
                           "text": "", "kind": "empty"})
            break

    # 7) 补足到 target 条（用不同表的简单文本）
    extra = 0
    for node in xls:
        if len(picked) >= target:
            break
        for path, row, col, _v in take(node, limit=1):
            picked.append({"path": list(path), "row": row, "field": col,
                           "text": f"测试文本{labels[li % 26]}补充", "kind": "simple"})
            li += 1
            extra += 1
            if len(picked) >= target:
                break

    # 记录原文/新文的 token 对照，便于文档与验证
    orig_index = tree_index(root)
    for item in picked:
        node = orig_index[tuple(item["path"])]
        cells = _row_cells(node.table, node.raw, item["row"])
        orig_bytes = cells[item["field"]][1] or b""
        new_bytes = item["text"].encode("utf-8")
        item["_orig_utf8"] = orig_bytes.decode("utf-8", "replace")
        item["_orig_tokens"] = [t.hex() for t in TOKEN_RE.findall(orig_bytes)]
        item["_new_tokens"] = [t.hex() for t in TOKEN_RE.findall(new_bytes)]
        item["_orig_len"] = len(orig_bytes)
        item["_new_len"] = len(new_bytes)

    out = {
        "entry": entry,
        "meta": {
            "synthetic": True,
            "tool": "tools/rebuild.py --gen-synthetic",
            "note": "合成测试覆盖表（非真实译文）；token 来自原文并保留在译文中",
            "picked": picked,
        },
        "overrides": [{"path": p["path"], "row": p["row"], "field": p["field"],
                       "text": p["text"]} for p in picked],
    }
    return out


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def resolve_payload(args):
    if args.payload:
        return os.path.abspath(args.payload), args.entry
    if args.entry is None:
        raise RebuildError("需要 --entry 或 --payload")
    path = os.path.join(args.extracted_dir, f"{args.entry:05d}.bin")
    if not os.path.isfile(path):
        raise RebuildError(f"找不到条目文件: {path}")
    return path, args.entry


def print_report(report, verbose=True):
    print(f"payload: {report['orig_size']} -> {report['new_size']} 字节 "
          f"({report['delta']:+d})")
    print(f"覆盖项: {report['overrides_applied']}/{report['overrides_total']} 条，"
          f"涉及 {len(report['tables'])} 张 XL 表")
    for t in report["tables"]:
        print(f"  table {node_path_str(tuple(t['path']))}: {t['orig_size']} -> "
              f"{t['new_size']} ({t['delta']:+d})  sets={t['sets']} "
              f"替换={t['replaced']}/{t['text_cells']}")
    checks = report["checks"]
    bad = [k for k, v in checks.items() if k != "notes" and v is not True]
    print("自检: " + ("全部通过" if not bad else f"失败项 {bad}"))
    for note in checks.get("notes") or []:
        print(f"  note: {note}")
    return not bad


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="XL 文本表回写 + DataTable 容器重建 + 内层 chunked-zlib 重压缩")
    ap.add_argument("--entry", type=int, help="LINKDATA 条目号（如 1）")
    ap.add_argument("--payload", help="直接指定解压后的条目 payload 文件")
    ap.add_argument("--extracted-dir", default=DEFAULT_EXTRACTED,
                    help=f"data/extracted 目录（默认 {DEFAULT_EXTRACTED}）")
    ap.add_argument("--overrides", help="覆盖表 JSON（真实译文或合成测试）")
    ap.add_argument("--out", help="输出新 payload 文件")
    ap.add_argument("--report", help="输出自检/统计 JSON 报告")
    ap.add_argument("--dry-run", action="store_true", help="只回写+自检，不写输出文件")
    ap.add_argument("--gen-synthetic", metavar="FILE",
                    help="生成合成覆盖表 JSON（确定性；用于自测）")
    ap.add_argument("--synth-count", type=int, default=18, help="合成覆盖条数（默认 18）")
    ap.add_argument("--allow-entry-mismatch", action="store_true",
                    help="允许覆盖表的 entry 与目标条目不一致")
    ap.add_argument("--level", type=int, default=9, help="内层 zlib 压缩级别（默认 9）")
    ap.add_argument("--mem-level", type=int, default=9, help="zlib memLevel（默认 9）")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    try:
        payload_path, entry = resolve_payload(args)
        with open(payload_path, "rb") as f:
            payload = f.read()
        print(f"条目: {os.path.basename(payload_path)}  {len(payload)} 字节  "
              f"sha1={sha1_bytes(payload)}")

        generated = None
        if args.gen_synthetic:
            generated = gen_synthetic_overrides(payload, entry=entry,
                                                target=args.synth_count)
            os.makedirs(os.path.dirname(os.path.abspath(args.gen_synthetic)), exist_ok=True)
            with open(args.gen_synthetic, "w", encoding="utf-8") as f:
                json.dump(generated, f, ensure_ascii=False, indent=1)
            print(f"合成覆盖表写入 {args.gen_synthetic}（{len(generated['overrides'])} 条）")
            for item in generated["overrides"]:
                path = node_path_str(tuple(item["path"]))
                print(f"  {path} r{item['row']} f{item['field']}: "
                      f"{item['text']!r}")

        if args.overrides:
            decl_entry, entries, meta = load_overrides_file(args.overrides)
            meta = dict(meta or {})
            meta["overrides_file"] = os.path.abspath(args.overrides)
            if decl_entry is not None:
                meta["entry"] = decl_entry
            print(f"覆盖表: {args.overrides}（{len(entries)} 条）")
        elif generated is not None:
            entries = generated["overrides"]
            meta = {"entry": entry, "overrides_file": args.gen_synthetic,
                    "synthetic": True}
        else:
            raise RebuildError("需要 --overrides 或 --gen-synthetic 之一")

        new_payload, report = apply_overrides(
            payload, entries, entry=entry, meta=meta,
            allow_entry_mismatch=args.allow_entry_mismatch,
            level=args.level, mem_level=args.mem_level)
        report["payload_in"] = os.path.abspath(payload_path)
        report["payload_out"] = os.path.abspath(args.out) if args.out else None
        ok = report["ok"]
        if not args.quiet:
            ok = print_report(report)
        report["ok"] = ok

        if args.out and not args.dry_run:
            os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
            with open(args.out, "wb") as f:
                f.write(new_payload)
            print(f"新 payload 写入 {args.out}（{len(new_payload)} 字节）")
            # 读回校验
            with open(args.out, "rb") as f:
                back = f.read()
            report["checks"]["file_roundtrip_ok"] = back == new_payload
            if back != new_payload:
                print("错误：写盘回读不一致", file=sys.stderr)
                return 3
        if args.report:
            os.makedirs(os.path.dirname(os.path.abspath(args.report)), exist_ok=True)
            with open(args.report, "w", encoding="utf-8") as f:
                json.dump(report, f, ensure_ascii=False, indent=1)
            print(f"报告写入 {args.report}")
        return 0 if report["ok"] else 3
    except RebuildError as ex:
        print(f"错误: {ex}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
