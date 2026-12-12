# -*- coding: utf-8 -*-
"""把重建后的条目 payload 打回 ISO 副本，并做"挂载 + 直读 + 回滚"三重验证。

链路（全部复用已有工具，不重复实现压缩/UDF 逻辑）：

    data/extracted/NNNNN.bin（原始解压 payload）
        -> tools/rebuild.py 应用覆盖表（XL 表重建 + DataTable 重建 + 内层 zlib 重压缩）
        -> data/patch2/entryN_new.bin（新 payload）
-> tools/repack.py 重新分块 zlib（**优先保持原条目的存储形态**：原 raw 条目放得下就保持 raw，
   只有 raw 放不下时才改 compressed=1；原压缩条目保持压缩。RPCS3 实测：把 raw 的 #1 改成
   压缩会触发启动崩溃，详见 docs/09-crash-fix-raw-storage.md）
        -> manifest JSON（tools/iso_patch.py 的格式）
        -> tools/iso_patch.py 原位写入 ISO 副本的 LINKDATA.BIN + 改写 LINKDATA.IDX 记录
        -> 挂载校验（Mount-DiskImage：UDF/PS3VOLUME/文件大小/读回 SHA-256）
        -> ISO 直读校验（UDF extent -> 条目 stored -> 解压 -> 解析 -> 文本逐行比对）
        -> --undo 回滚校验（ISO SHA-256 必须回到原始值）-> 重新打补丁 -> 最终 SHA-256

安全约束
--------
* 原始 ISO 只读：本工具只以 "rb" 打开源 ISO（复制/哈希），所有写入都落在 ``--out-iso`` 副本；
* 每次写入前由 iso_patch 校验"旧内容 SHA-256"，防止叠加/错位写入；
* ``data/patch2/iso-state.json`` 记录副本当前状态（是否已打补丁 + journal），
  下次换覆盖表重跑时会先用 journal 回滚，再打新补丁（--recreate-iso 可强制重新复制）。

常用命令
--------
    # 合成覆盖表全链路（首次会复制 12.9 GB ISO 副本）
    py -3 tools/build_patch.py --entry 1 `
        --overrides data/patch2/overrides-synth.json

    # 真实译文覆盖表（主 agent 提供后）
    py -3 tools/build_patch.py --entry 1 `
        --overrides data/translation/patch_map_entry1_entry1.json

    # 只重打补丁、不重做挂载/回滚验证（快）
    py -3 tools/build_patch.py --entry 1 --overrides ... --skip-mount --skip-undo

产物（默认在 data/patch2/）
--------------------------
    entryN_new.bin / entryN_stored.bin / manifest-entryN.json
    patch-plan.json（iso_patch --dry-run 计划）/ journal-entryN.json（回滚日志）
    iso-state.json / verify-entryN.json（校验报告）/ mount-result.json
    game.zh-entry1.iso（补丁副本）

退出码：0=成功；2=前置校验失败；3=自检失败；4=验证失败；1=其它错误。
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import struct
import subprocess
import sys
import time

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(TOOLS_DIR)
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

import rebuild  # noqa: E402
import repack  # noqa: E402
import iso_patch  # noqa: E402

DEFAULT_SOURCE_ISO = os.path.join(
    PROJECT, "Shin Sangoku Musou - Eiketsuden (Japan)",
    "Shin Sangoku Musou - Eiketsuden (Japan).iso")
ORIG_IDX = os.path.join(PROJECT, "backup", "original", "LINKDATA.IDX")
DEFAULT_WORK_DIR = os.path.join(PROJECT, "data", "patch2")
DEFAULT_EXTRACTED = os.path.join(PROJECT, "data", "extracted")
ISO_NAME = "game.zh-entry1.iso"
BIN_PATH = "PS3_GAME/USRDIR/LINKDATA.BIN"
IDX_PATH = "PS3_GAME/USRDIR/LINKDATA.IDX"
OTHER_FILES = ["PS3_GAME/USRDIR/EBOOT.BIN", "PS3_GAME/PARAM.SFO", "PS3_DISC.SFB"]
IDX_ENTRY_SIZE = 32
HASH_CHUNK = 8 << 20


# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------
def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def hash_file(path, chunk=HASH_CHUNK, label=None):
    h = hashlib.sha256()
    total = 0
    t0 = time.time()
    with open(path, "rb") as f:
        while True:
            block = f.read(chunk)
            if not block:
                break
            h.update(block)
            total += len(block)
            if label and total % (2 << 30) < chunk:
                log(f"  哈希 {label}: {total / (1 << 30):.1f} GiB "
                    f"({time.time() - t0:.0f}s)")
    return h.hexdigest(), total


def copy_and_hash(src, dst, chunk=HASH_CHUNK):
    """复制文件并同时计算"源"的 SHA-256（一次读盘拿到副本 + 源哈希）。"""
    h = hashlib.sha256()
    total = 0
    t0 = time.time()
    with open(src, "rb") as fi, open(dst, "wb") as fo:
        while True:
            block = fi.read(chunk)
            if not block:
                break
            h.update(block)
            fo.write(block)
            total += len(block)
            if total % (2 << 30) < chunk:
                log(f"  复制 {total / (1 << 30):.1f} / "
                    f"{os.path.getsize(src) / (1 << 30):.1f} GiB ({time.time() - t0:.0f}s)")
        fo.flush()
        os.fsync(fo.fileno())
    if os.path.getsize(dst) != total:
        raise RuntimeError("复制后大小不一致")
    return h.hexdigest(), total


def read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    return path


def run_cmd(cmd, timeout=None):
    t0 = time.time()
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=timeout)
    return {
        "cmd": cmd,
        "returncode": p.returncode,
        "stdout": p.stdout[-8000:],
        "stderr": p.stderr[-8000:],
        "elapsed_s": round(time.time() - t0, 1),
    }


def iso_tool(*args):
    return [sys.executable, os.path.join(TOOLS_DIR, "iso_patch.py"), *args]


# ---------------------------------------------------------------------------
# IDX 记录工具
# ---------------------------------------------------------------------------
def idx_records(idx_bytes):
    return [dict(zip(("offset", "inflated", "stored", "compressed"),
                     struct.unpack_from(">QQQQ", idx_bytes, i * IDX_ENTRY_SIZE)))
            for i in range(len(idx_bytes) // IDX_ENTRY_SIZE)]


def compute_slot(records, entry_index, bin_size):
    """槽位 = 按 offset 排序后下一条目的 offset - 本条 offset；最后一条到 BIN 末尾。"""
    by_off = sorted(records, key=lambda r: r["offset"])
    target = records[entry_index]
    pos = next(i for i, r in enumerate(by_off) if r is target)
    end = by_off[pos + 1]["offset"] if pos + 1 < len(by_off) else bin_size
    return end - target["offset"], end


def diff_ranges(a, b):
    """连续不同字节区间 [[offset, length], ...]。"""
    if len(a) != len(b):
        raise ValueError("diff 长度不一致")
    out = []
    i = 0
    n = len(a)
    while i < n:
        if a[i] == b[i]:
            i += 1
            continue
        j = i
        while j < n and a[j] != b[j]:
            j += 1
        out.append([i, j - i])
        i = j
    return out


# ---------------------------------------------------------------------------
# 挂载校验（Windows Mount-DiskImage）
# ---------------------------------------------------------------------------
MOUNT_SCRIPT = r"""param(
    [Parameter(Mandatory = $true)][string]$Iso,
    [Parameter(Mandatory = $true)][string]$Jobs,
    [Parameter(Mandatory = $true)][string]$Out,
    [string]$ReadbackDir = ""
)
$ErrorActionPreference = 'Stop'
$isoFull = (Resolve-Path -LiteralPath $Iso).Path
$jobsObj = Get-Content -LiteralPath $Jobs -Raw -Encoding utf8 | ConvertFrom-Json

function Get-Sha256Hex([byte[]]$bytes) {
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        return ([System.BitConverter]::ToString($sha.ComputeHash($bytes)) -replace '-', '').ToLowerInvariant()
    }
    finally { $sha.Dispose() }
}

$result = [ordered]@{
    iso = $isoFull
    iso_size = (Get-Item -LiteralPath $isoFull).Length
    mounted = $false
    drive = $null
    volume = $null
    files = [ordered]@{}
    results = @()
    error = $null
}

try {
    $existing = Get-DiskImage -ImagePath $isoFull -ErrorAction SilentlyContinue
    if ($existing -and $existing.Attached) { Dismount-DiskImage -ImagePath $isoFull -ErrorAction SilentlyContinue | Out-Null }
    $disk = Mount-DiskImage -ImagePath $isoFull -PassThru
    $drive = $null
    for ($i = 0; $i -lt 80; $i++) {
        Start-Sleep -Milliseconds 500
        $vol = Get-DiskImage -ImagePath $isoFull -ErrorAction SilentlyContinue | Get-Volume -ErrorAction SilentlyContinue
        if ($vol -and $vol.DriveLetter) { $drive = "$($vol.DriveLetter):"; break }
    }
    if (-not $drive) { throw "挂载后未分配盘符" }
    $vol = Get-Volume -DriveLetter $drive.Substring(0, 1)
    $result.mounted = $true
    $result.drive = $drive
    $result.volume = [ordered]@{
        drive_letter = $vol.DriveLetter
        file_system_label = $vol.FileSystemLabel
        file_system = $vol.FileSystem
        size = $vol.Size
        size_remaining = $vol.SizeRemaining
        health_status = "$($vol.HealthStatus)"
    }
    foreach ($p in @('PS3_GAME\USRDIR\LINKDATA.BIN', 'PS3_GAME\USRDIR\LINKDATA.IDX',
                     'PS3_GAME\USRDIR\EBOOT.BIN', 'PS3_GAME\PARAM.SFO', 'PS3_DISC.SFB')) {
        $full = Join-Path $drive $p
        if (Test-Path -LiteralPath $full) {
            $fi = Get-Item -LiteralPath $full
            $result.files[($p -replace '\\', '/')] = [ordered]@{ size = $fi.Length }
        } else {
            $result.files[($p -replace '\\', '/')] = $null
        }
    }
    $result.root_entries = @(Get-ChildItem -LiteralPath $drive | Select-Object -ExpandProperty Name)
    foreach ($job in $jobsObj.jobs) {
        $full = Join-Path $drive $job.file
        $fi = Get-Item -LiteralPath $full
        $fs = [System.IO.File]::Open($full, 'Open', 'Read', 'ReadWrite')
        try {
            $offset = [int64]$job.offset
            $length = [int64]$job.length
            $buf = New-Object byte[] $length
            $fs.Seek($offset, 'Begin') | Out-Null
            $read = 0
            while ($read -lt $length) {
                $n = $fs.Read($buf, $read, [int]$length - $read)
                if ($n -le 0) { throw "读取不足: $($job.name)" }
                $read += $n
            }
            $result.results += [ordered]@{
                name = $job.name
                file = $job.file
                offset = $offset
                length = $length
                file_size = $fi.Length
                sha256 = (Get-Sha256Hex $buf)
            }
            if ($ReadbackDir) {
                New-Item -ItemType Directory -Force -Path $ReadbackDir | Out-Null
                [System.IO.File]::WriteAllBytes((Join-Path $ReadbackDir "$($job.name).bin"), $buf)
            }
        }
        finally { $fs.Dispose() }
    }
}
catch {
    $result.error = $_.Exception.Message
}
finally {
    try { Dismount-DiskImage -ImagePath $isoFull -ErrorAction SilentlyContinue | Out-Null } catch {}
}
$jsonText = $result | ConvertTo-Json -Depth 6
[System.IO.File]::WriteAllText($Out, $jsonText, (New-Object System.Text.UTF8Encoding($false)))
Write-Output $jsonText
"""


# ---------------------------------------------------------------------------
# ISO 副本状态管理
# ---------------------------------------------------------------------------
def load_iso_state(state_path):
    return read_json(state_path, None)


def save_iso_state(state_path, state):
    state["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
    write_json(state_path, state)


def ensure_target_iso(args, source_iso, target_iso, state_path, journal_path):
    """确保 target_iso 是"干净的原始 ISO 副本"。

    - 不存在 / --recreate-iso：从源 ISO 复制（顺便算源 SHA-256）；
    - 存在且处于已打补丁状态：先用 journal --undo 回滚并校验哈希；
    - 其它异常状态：重新复制。
    返回 (source_sha256, source_size, recreated: bool)。
    """
    state = load_iso_state(state_path)
    exists = os.path.isfile(target_iso)
    source_size = os.path.getsize(source_iso)

    need_recreate = args.recreate_iso or not exists
    if exists and not need_recreate:
        if not state or state.get("source_iso") != os.path.abspath(source_iso) \
                or state.get("source_size") != source_size \
                or not state.get("source_sha256"):
            log("ISO 副本缺少状态记录，无法确认是否干净 -> 重新复制")
            need_recreate = True
        elif state.get("patched"):
            log("ISO 副本目前是已打补丁状态 -> 先用 journal 回滚")
            journal = state.get("journal") or journal_path
            if not journal or not os.path.isfile(journal):
                log("找不到 journal，改为重新复制")
                need_recreate = True
            else:
                res = run_cmd(iso_tool("--undo", "--iso", target_iso, "--journal", journal))
                if res["returncode"] != 0:
                    log(f"回滚失败（{res['returncode']}），改为重新复制\n{res['stderr']}")
                    need_recreate = True
                else:
                    cur_sha, _ = hash_file(target_iso, label="回滚后副本")
                    if cur_sha != state["source_sha256"]:
                        log("回滚后副本哈希 != 原始 ISO -> 重新复制")
                        need_recreate = True
                    else:
                        state["patched"] = False
                        state["current_sha256"] = cur_sha
                        save_iso_state(state_path, state)
                        log("回滚校验通过：ISO 副本已回到原始状态")

    if need_recreate:
        if exists:
            log(f"删除旧副本 {target_iso}")
            os.remove(target_iso)
        log(f"从原始 ISO 复制副本 -> {target_iso}")
        src_sha, src_size = copy_and_hash(source_iso, target_iso)
        state = {
            "iso": os.path.abspath(target_iso),
            "source_iso": os.path.abspath(source_iso),
            "source_sha256": src_sha,
            "source_size": src_size,
            "patched": False,
            "journal": None,
            "current_sha256": src_sha,
            "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        save_iso_state(state_path, state)
        log(f"副本创建完成 sha256={src_sha}")
        return src_sha, src_size, True

    return state["source_sha256"], state["source_size"], False


# ---------------------------------------------------------------------------
# 各验证步骤
# ---------------------------------------------------------------------------
def verify_idx(orig_idx_bytes, patched_idx_bytes, entry_index, expected_record):
    """确认 IDX 只有目标条目记录变化，且新记录内容符合预期。"""
    ranges = diff_ranges(orig_idx_bytes, patched_idx_bytes)
    lo = entry_index * IDX_ENTRY_SIZE
    hi = lo + IDX_ENTRY_SIZE
    only_entry = all(lo <= off and off + ln <= hi for off, ln in ranges)
    records = idx_records(patched_idx_bytes)
    rec = records[entry_index]
    orig_rec = idx_records(orig_idx_bytes)[entry_index]
    rec_ok = all(rec[k] == expected_record[k] for k in
                 ("offset", "inflated", "stored", "compressed"))
    others_ok = (orig_idx_bytes[:lo] == patched_idx_bytes[:lo]
                 and orig_idx_bytes[hi:] == patched_idx_bytes[hi:])
    return {
        "ok": only_entry and rec_ok and others_ok,
        "diff_ranges": ranges,
        "only_target_record_changed": only_entry,
        "other_records_identical": others_ok,
        "record_matches_expected": rec_ok,
        "old_record": orig_rec,
        "new_record": rec,
        "expected_record": expected_record,
        "n_records": len(records),
    }


def verify_mount(target_iso, jobs, expected, work_dir):
    """挂载 ISO 副本，检查卷/文件大小并读回 SHA-256。返回 (result, ok, notes)。"""
    script_path = os.path.join(work_dir, "verify_mount.ps1")
    with open(script_path, "w", encoding="utf-8-sig") as f:
        f.write(MOUNT_SCRIPT)
    jobs_path = os.path.join(work_dir, "mount-jobs.json")
    write_json(jobs_path, {"jobs": jobs})
    out_path = os.path.join(work_dir, "mount-result.json")
    readback_dir = os.path.join(work_dir, "readback")
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
           "-File", script_path, "-Iso", target_iso, "-Jobs", jobs_path,
           "-Out", out_path, "-ReadbackDir", readback_dir]
    log("挂载 ISO 副本校验（Mount-DiskImage）...")
    res = run_cmd(cmd)
    result = read_json(out_path, {}) or {}
    notes = []
    checks = {
        "script_ok": res["returncode"] == 0 and not result.get("error"),
        "mounted": bool(result.get("mounted")),
        "volume_label": (result.get("volume") or {}).get("file_system_label"),
        "volume_fs": (result.get("volume") or {}).get("file_system"),
    }
    checks["volume_ok"] = (checks["volume_label"] == "PS3VOLUME"
                           and checks["volume_fs"] == "UDF")
    files = result.get("files") or {}
    sizes_ok = True
    for path, want in expected.get("file_sizes", {}).items():
        got = (files.get(path) or {}).get("size")
        if got != want:
            sizes_ok = False
            notes.append(f"挂载读取 {path} 大小 {got} != 期望 {want}")
    checks["sizes_ok"] = sizes_ok
    hashes_ok = True
    for job in jobs:
        sha = None
        for r in result.get("results") or []:
            if r.get("name") == job["name"]:
                sha = r.get("sha256")
                break
        want = expected["hashes"].get(job["name"])
        if sha != want:
            hashes_ok = False
            notes.append(f"挂载读回 {job['name']} sha256 {sha} != 期望 {want}")
    checks["hashes_ok"] = hashes_ok
    checks["ok"] = (checks["script_ok"] and checks["mounted"] and checks["volume_ok"]
                    and checks["sizes_ok"] and checks["hashes_ok"])
    if not checks["script_ok"]:
        notes.append("挂载脚本输出: " + (res["stdout"][-800:] or res["stderr"][-800:]))
    return {"checks": checks, "result": result, "notes": notes,
            "script": script_path, "jobs": jobs, "cmd": res}, checks["ok"], notes


def verify_iso_readback(target_iso, entry_index, orig_payload, expected_by_path,
                        local_stored, new_payload, orig_idx_bytes):
    """不经过挂载，直接用 UDF 解析从 ISO 副本里读条目 stored 字节并验证。"""
    log("从 ISO 副本直读条目 stored 字节校验...")
    img, bin_info, idx_info = iso_patch.load_udf(target_iso)
    try:
        patched_idx = iso_patch.read_iso_file_full(img, idx_info)
        rec = idx_records(patched_idx)[entry_index]
        stored = iso_patch.read_iso_file(img, bin_info, rec["offset"], rec["stored"])
        bin_size = bin_info["info_len"]
        idx_size = idx_info["info_len"]
    finally:
        img.close()

    out = {
        "bin_size": bin_size,
        "idx_size": idx_size,
        "idx_sha256": sha256_bytes(patched_idx),
        "stored_len": len(stored),
        "stored_sha256": sha256_bytes(stored),
        "local_stored_len": len(local_stored),
        "local_stored_sha256": sha256_bytes(local_stored),
    }
    out["stored_matches_local"] = (stored == local_stored)
    inflated = repack.inflate_stored(stored, rec["inflated"])
    out["inflate_ok"] = inflated == new_payload
    out["inflated_len"] = len(inflated)
    out["inflated_sha256"] = sha256_bytes(inflated)
    out["text"] = rebuild.verify_text(orig_payload, inflated, expected_by_path)
    out["idx"] = verify_idx(orig_idx_bytes, patched_idx, entry_index,
                            {"offset": rec["offset"], "inflated": len(new_payload),
                             "stored": len(local_stored), "compressed": 1})
    out["ok"] = (out["stored_matches_local"] and out["inflate_ok"]
                 and out["text"]["overrides_ok"] and out["text"]["untouched_ok"]
                 and out["idx"]["ok"])
    return out


# ---------------------------------------------------------------------------
# 多条目批量模式（真实译文：条目 #1 + 23 个剧情条目，一次写入）
# ---------------------------------------------------------------------------
def expand_overrides_args(patterns):
    """--overrides 支持多个文件 / 通配符 / 目录。"""
    out = []
    for pat in patterns:
        if os.path.isdir(pat):
            out.extend(sorted(glob.glob(os.path.join(pat, "patch_map_*.json"))))
        elif any(ch in pat for ch in "*?["):
            out.extend(sorted(glob.glob(pat)))
        else:
            out.append(pat)
    seen = set()
    uniq = []
    for p in out:
        ap = os.path.abspath(p)
        if ap not in seen:
            seen.add(ap)
            uniq.append(ap)
    return uniq


def expected_idx_bytes(orig_idx_bytes, expected_records):
    """原始 IDX + 若干条目的新记录 = 期望的补丁后 IDX。"""
    buf = bytearray(orig_idx_bytes)
    for index, rec in expected_records.items():
        buf[index * IDX_ENTRY_SIZE:(index + 1) * IDX_ENTRY_SIZE] = struct.pack(
            ">QQQQ", rec["offset"], rec["inflated"], rec["stored"], rec["compressed"])
    return bytes(buf)


def verify_idx_multi(orig_idx_bytes, patched_idx_bytes, expected_records):
    """多条目 IDX 校验：期望值逐字节相等 + 差异区间必须都落在目标条目记录内。"""
    exp = expected_idx_bytes(orig_idx_bytes, expected_records)
    ranges = diff_ranges(orig_idx_bytes, patched_idx_bytes)
    allowed = [(i * IDX_ENTRY_SIZE, IDX_ENTRY_SIZE) for i in expected_records]
    outside = []
    for off, ln in ranges:
        if not any(a <= off and off + ln <= a + alen for a, alen in allowed):
            outside.append([off, ln])
    records = idx_records(patched_idx_bytes)
    rec_ok = {}
    for index, want in expected_records.items():
        got = records[index]
        rec_ok[index] = all(got[k] == want[k] for k in
                            ("offset", "inflated", "stored", "compressed"))
    return {
        "ok": patched_idx_bytes == exp and not outside and all(rec_ok.values()),
        "expected_idx_equal": patched_idx_bytes == exp,
        "diff_ranges": ranges,
        "n_diff_ranges": len(ranges),
        "out_of_allowed": outside,
        "records_match": rec_ok,
        "n_changed_records": len(expected_records),
    }


def verify_iso_readback_multi(target_iso, prepared, orig_idx_bytes):
    """从 ISO 副本直读每个修改条目：stored 字节 -> 解压 -> 文本逐行比对。"""
    log(f"从 ISO 副本直读 {len(prepared)} 个条目校验...")
    img, bin_info, idx_info = iso_patch.load_udf(target_iso)
    try:
        patched_idx = iso_patch.read_iso_file_full(img, idx_info)
        bin_size = bin_info["info_len"]
        idx_size = idx_info["info_len"]
        records = idx_records(patched_idx)
        per = []
        for item in prepared:
            index = item["entry"]
            rec = records[index]
            stored = iso_patch.read_iso_file(img, bin_info, rec["offset"], rec["stored"])
            if rec["compressed"] == 0:
                inflated = stored
            else:
                inflated = repack.inflate_stored(stored, rec["inflated"])
            text = rebuild.verify_text(item["payload"], inflated, item["by_path"])
            row = {
                "entry": index,
                "overrides": item["overrides_total"],
                "stored_len": len(stored),
                "stored_sha256": sha256_bytes(stored),
                "stored_matches_local": stored == item["stored_bytes"],
                "inflate_ok": inflated == item["new_payload"],
                "inflated_len": len(inflated),
                "text": text,
            }
            row["ok"] = (row["stored_matches_local"] and row["inflate_ok"]
                         and text["overrides_ok"] and text["untouched_ok"])
            per.append(row)
    finally:
        img.close()
    expected_records = {item["entry"]: item["expected_rec"] for item in prepared}
    idx_check = verify_idx_multi(orig_idx_bytes, patched_idx, expected_records)
    out = {
        "bin_size": bin_size,
        "idx_size": idx_size,
        "idx_sha256": sha256_bytes(patched_idx),
        "entries": per,
        "idx": idx_check,
        "n_ok": sum(1 for r in per if r["ok"]),
        "n_total": len(per),
    }
    out["ok"] = out["n_ok"] == out["n_total"] and idx_check["ok"]
    return out


def free_space_bytes(path):
    import shutil
    return shutil.disk_usage(os.path.dirname(os.path.abspath(path)) or ".").free


def delete_if_exists(path, why=""):
    if path and os.path.isfile(path):
        size = os.path.getsize(path)
        os.remove(path)
        log(f"删除 {path}（{size / (1 << 30):.1f} GiB）{why}")
        return size
    return 0


def run_batch(args, overrides_files):
    """多条目一次性打补丁 + 验证（真实译文最终镜像）。"""
    t_start = time.time()
    work = os.path.abspath(args.work_dir)
    zh_dir = os.path.join(work, "zh")
    os.makedirs(zh_dir, exist_ok=True)
    source_iso = os.path.abspath(args.source_iso)
    target_iso = os.path.abspath(args.out_iso or os.path.join(work, "game.zh-v1.iso"))
    state_path = os.path.join(work, "iso-state.json")
    journal_path = os.path.join(work, "journal-zh-v1.json")
    plan_path = os.path.join(work, "patch-plan-zh-v1.json")
    manifest_path = os.path.join(work, "manifest-zh-v1.json")
    report_path = os.path.abspath(args.report or os.path.join(work, "verify-zh-v1.json"))

    if not os.path.isfile(source_iso):
        raise SystemExit(f"原始 ISO 不存在: {source_iso}")
    log(f"批量模式：{len(overrides_files)} 个覆盖表 -> {target_iso}")

    orig_idx_bytes = open(ORIG_IDX, "rb").read()
    records = idx_records(orig_idx_bytes)

    # 源 ISO 元数据（只读）
    log("读取原始 ISO 的 UDF 元数据（只读）...")
    img = iso_patch.UdfImage(source_iso)
    try:
        bin_info = img.file_info(BIN_PATH)
        idx_info = img.file_info(IDX_PATH)
        src_bin_size = bin_info["info_len"]
        src_idx_size = idx_info["info_len"]
        src_idx = iso_patch.read_iso_file_full(img, idx_info)
        other_sizes = {}
        for p in OTHER_FILES:
            try:
                other_sizes[p] = img.file_info(p)["info_len"]
            except Exception:  # noqa: BLE001
                other_sizes[p] = None
        iso_meta = {
            "volume_id": img.volume_id,
            "logical_volume_id": img.logical_volume_id,
            "iso_size": img.size,
            "bin_size": src_bin_size,
            "idx_size": src_idx_size,
            "other_sizes": other_sizes,
        }
    finally:
        img.close()
    if src_idx != orig_idx_bytes:
        raise SystemExit("ISO 内 LINKDATA.IDX 与 backup 不一致，拒绝继续")

    report = {
        "task": "《真三国无双：英杰传》PS3 汉化 v1 补丁（entry#1 + 23 剧情条目）",
        "mode": "batch",
        "started": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source_iso_meta": iso_meta,
        "orig_idx_sha256": sha256_bytes(orig_idx_bytes),
    }

    # ---- 1. 逐条目 rebuild + 重压缩 + 槽位检查 ----
    prepared = []
    failures = []
    for mp in overrides_files:
        d = read_json(mp, {}) or {}
        entry = d.get("entry")
        if entry is None:
            failures.append({"file": mp, "error": "覆盖表缺少 entry 字段"})
            continue
        entry = int(entry)
        label = f"#{entry}"
        try:
            payload_path = os.path.join(DEFAULT_EXTRACTED, f"{entry:05d}.bin")
            if not os.path.isfile(payload_path):
                raise RuntimeError(f"缺少 {payload_path}")
            payload = open(payload_path, "rb").read()
            decl, entries, meta = rebuild.load_overrides_file(mp)
            meta = dict(meta or {})
            meta["overrides_file"] = mp
            if decl is not None:
                meta["entry"] = decl
            new_payload, rep = rebuild.apply_overrides(
                payload, entries, entry=entry, meta=meta,
                level=args.level, mem_level=args.mem_level)
            if not rep["ok"]:
                raise RuntimeError(f"rebuild 自检失败: {rep['checks']}")
            new_payload_path = os.path.join(zh_dir, f"{entry:05d}_new.bin")
            with open(new_payload_path, "wb") as f:
                f.write(new_payload)
            rep_out = dict(rep)
            rep_out["entry"] = entry
            rep_out["overrides_file"] = mp
            rep_out["payload_in"] = payload_path
            rep_out["payload_out"] = new_payload_path
            write_json(os.path.join(zh_dir, f"rebuild-report-{entry:05d}.json"), rep_out)
            # 存储形态选择：**优先保持原条目的存储形态**。
            # 原因：RPCS3 实测发现把原本 raw(compressed=0) 的条目 #1 改成 chunked-zlib 后，
            # 游戏在启动早期会崩溃（PPU 栈溢出）。原始游戏里 raw 条目是 raw、压缩条目是压缩，
            # 为最大兼容性，原 raw 条目在放得下的情况下继续 raw；只有 raw 放不下时才改 zlib。
            slot_bytes, slot_end = compute_slot(records, entry, src_bin_size)
            if records[entry]["compressed"] == 0 and len(new_payload) <= slot_bytes:
                stored_bytes = bytes(new_payload)
                compressed_flag = 0
                chunk_size = None
                layout = None
            else:
                stored_bytes = repack.repack_entry_data(
                    {"compressed": records[entry]["compressed"]}, new_payload,
                    layout=None, keep_compression=False,
                    level=args.level, mem_level=args.mem_level)["stored_bytes"]
                compressed_flag = 1
                layout = repack.parse_stored_header(stored_bytes)
                chunk_size = layout["chunk_size"]
                if repack.inflate_stored(stored_bytes, len(new_payload)) != new_payload:
                    raise RuntimeError("重压缩往返不一致")
            stored_path = os.path.join(zh_dir, f"{entry:05d}_stored.bin")
            with open(stored_path, "wb") as f:
                f.write(stored_bytes)
            # manifest 的 keep_compression 语义：True=保留原 compressed 语义（原样条目仍原样写）；
            # False=强制分块 zlib。我们要"原样存储"时必须让 iso_patch 走 raw 分支。
            if compressed_flag == 0 and records[entry]["compressed"] == 1:
                raise RuntimeError(
                    "该条目原为 compressed=1 但被选择原样存储；iso_patch manifest 无法表达"
                    "（keep_compression=True 会重新压缩），需另行处理")
            manifest_keep_compression = (compressed_flag == 0 and records[entry]["compressed"] == 0)
            by_path = {}
            for item in entries:
                path = tuple(item["path"])
                field = int(item.get("field", 0))
                text = item.get("text")
                data = text.encode("utf-8") if text is not None else None
                if data is None and "text_b64" in item:
                    import base64
                    data = base64.b64decode(item["text_b64"])
                by_path.setdefault(path, {})[(int(item["row"]), field)] = data
            item = {
                "entry": entry,
                "overrides_file": mp,
                "overrides_total": len(entries),
                "payload_path": payload_path,
                "payload": payload,
                "new_payload": new_payload,
                "new_payload_path": new_payload_path,
                "stored_bytes": stored_bytes,
                "stored_path": stored_path,
                "by_path": by_path,
                "slot_bytes": slot_bytes,
                "slot_end": slot_end,
                "headroom": slot_bytes - len(stored_bytes),
                "fits": len(stored_bytes) <= slot_bytes,
                "chunk_size": chunk_size,
                "compressed_flag": compressed_flag,
                "manifest_keep_compression": manifest_keep_compression,
                "compressed_orig": records[entry]["compressed"],
                "inflated_orig": records[entry]["inflated"],
                "stored_orig": records[entry]["stored"],
                "expected_rec": {"offset": records[entry]["offset"],
                                 "inflated": len(new_payload),
                                 "stored": len(stored_bytes),
                                 "compressed": compressed_flag},
                "rebuild_checks": rep["checks"],
                "rebuild_tables": rep["tables"],
            }
            prepared.append(item)
            log(f"{label:>7} 覆盖 {len(entries):5d} 行 | payload {item['inflated_orig']:>7}->"
                f"{len(new_payload):>7} | stored {item['stored_orig']:>7}->"
                f"{len(stored_bytes):>7} | 槽位 {slot_bytes:>7} | 余量 {item['headroom']:+7d}"
                f" | compressed={compressed_flag} | fits={item['fits']}")
        except Exception as ex:  # noqa: BLE001 - 逐条目汇报，不中断其它条目
            log(f"{label:>7} 失败: {ex}")
            failures.append({"entry": entry, "file": mp, "error": str(ex)})

    report["entries"] = [{
        "entry": it["entry"],
        "overrides": it["overrides_total"],
        "overrides_file": it["overrides_file"],
        "inflated_orig": it["inflated_orig"],
        "inflated_new": len(it["new_payload"]),
        "stored_orig": it["stored_orig"],
        "stored_new": len(it["stored_bytes"]),
        "slot_bytes": it["slot_bytes"],
        "headroom_bytes": it["headroom"],
        "fits": it["fits"],
        "chunk_size": it["chunk_size"],
        "compressed_new": it["compressed_flag"],
        "compressed_orig": it["compressed_orig"],
        "rebuild_ok": True,
        "rebuild_checks": it["rebuild_checks"],
        "rebuild_tables": [{"path": t["path"], "orig_size": t["orig_size"],
                            "new_size": t["new_size"], "replaced": t["replaced"],
                            "text_cells": t["text_cells"]} for t in it["rebuild_tables"]],
        "new_payload_sha256": sha256_bytes(it["new_payload"]),
        "stored_sha256": sha256_bytes(it["stored_bytes"]),
    } for it in prepared]
    report["failures"] = failures
    not_fit = [it["entry"] for it in prepared if not it["fits"]]
    if failures or not_fit:
        report["ok"] = False
        report["all_ok"] = False
        report["error_summary"] = {"failures": failures, "not_fit": not_fit}
        write_json(report_path, report)
        raise SystemExit(f"预检失败：失败条目 {[f.get('entry') for f in failures]}，"
                         f"放不下条目 {not_fit}（详见 {report_path}）")
    log(f"预检通过：{len(prepared)} 个条目全部重建成功且放得下 "
        f"（总 stored {sum(len(i['stored_bytes']) for i in prepared)} 字节）")
    # 注意：tools/iso_patch.py 的 build_plan 在新 stored > 旧 stored 时只读取了旧 stored
    # 长度的 old_data，随后在 apply 阶段按新长度校验会失配（该工具的原位补丁原型限制）。
    # 当前策略（分块 zlib / 原样取较小者）下真实译文 v1 不触发；这里提前拦截并明确报错。
    grow_old = [it["entry"] for it in prepared if len(it["stored_bytes"]) > it["stored_orig"]]
    report["stored_grows_over_orig"] = grow_old
    if grow_old:
        write_json(report_path, report)
        raise SystemExit(
            f"以下条目的新 stored 大于旧 stored，iso_patch 原位写入会校验失配: {grow_old}"
            "（需要改用追加到 BIN 尾部/重建 BIN 等方案，见 docs/07-rebuild-plan.md §限制）")

    # ---- 2. manifest ----
    manifest_entries = [{
        "index": it["entry"],
        "file": os.path.relpath(it["new_payload_path"], work).replace("\\", "/"),
        "keep_compression": it["manifest_keep_compression"],
        "strategy": "auto",
    } for it in prepared]
    write_json(manifest_path, {"entries": manifest_entries})
    report["manifest"] = manifest_path

    # ---- 3. 准备干净的 ISO 副本（空间不足时清理旧镜像） ----
    need = os.path.getsize(source_iso)
    for old in (os.path.join(work, "game.zh-entry1.iso"),
                os.path.join(PROJECT, "data", "patch-test", "game-patched.iso")):
        if old and os.path.abspath(old) != target_iso and os.path.isfile(old) \
                and free_space_bytes(work) < need + (2 << 30):
            delete_if_exists(old, why="（腾出空间）")
    if free_space_bytes(work) < need + (1 << 30):
        raise SystemExit("磁盘空间不足（副本需要 %.1f GiB）" % (need / (1 << 30)))
    if os.path.isfile(target_iso) and args.recreate_iso:
        delete_if_exists(target_iso, why="（--recreate-iso）")
    source_sha, source_size, recreated = ensure_target_iso(
        args, source_iso, target_iso, state_path, journal_path)
    state = load_iso_state(state_path)
    report["iso"] = {
        "source": source_iso, "source_sha256": source_sha, "source_size": source_size,
        "target": target_iso, "recreated": recreated,
    }
    if os.path.getsize(target_iso) != source_size:
        raise SystemExit("ISO 副本大小与原始不一致")
    img = iso_patch.UdfImage(target_iso)
    try:
        t_idx = iso_patch.read_iso_file_full(img, img.file_info(IDX_PATH))
    finally:
        img.close()
    if t_idx != orig_idx_bytes:
        raise SystemExit("ISO 副本 IDX 不是原始内容，拒绝打补丁")

    # ---- 4. dry-run ----
    log("iso_patch --dry-run 生成多条目补丁计划...")
    res = run_cmd(iso_tool("--dry-run", "--iso", target_iso,
                           "--manifest", manifest_path, "--out", plan_path))
    report["dry_run"] = res
    if res["returncode"] != 0:
        raise SystemExit(f"dry-run 失败:\n{res['stderr']}")
    plan = read_json(plan_path, {}) or {}
    plan_by_index = {e["index"]: e for e in plan.get("entries", [])}
    plan_bad = []
    for it in prepared:
        pe = plan_by_index.get(it["entry"], {})
        new_rec = pe.get("new") or {}
        want = it["expected_rec"]
        if (not pe.get("fits") or pe.get("placement") != "inplace"
                or {k: new_rec.get(k) for k in want} != want):
            plan_bad.append({"entry": it["entry"], "plan_entry": pe})
    report["plan"] = {
        "summary": plan.get("summary"),
        "n_entries": len(plan_by_index),
        "bad": plan_bad,
        "plan_file": plan_path,
    }
    if plan.get("summary", {}).get("n_not_fit", 1) != 0 or plan_bad:
        raise SystemExit(f"补丁计划不符合预期: {json.dumps(report['plan'], ensure_ascii=False)}")
    log(f"计划通过：{plan['summary']['n_writes']} 段写入，"
        f"{plan['summary']['total_write_bytes']} 字节")

    # ---- 5. apply ----
    log("iso_patch --apply 写入 ISO 副本...")
    res = run_cmd(iso_tool("--apply", "--iso", target_iso, "--manifest", manifest_path,
                           "--journal", journal_path, "--out", plan_path))
    report["apply"] = res
    if res["returncode"] != 0:
        raise SystemExit(f"apply 失败:\n{res['stderr']}\n{res['stdout']}")
    journal = read_json(journal_path, {}) or {}
    report["journal"] = {
        "path": journal_path,
        "n_ranges": len(journal.get("ranges", [])),
        "bytes": sum(r["length"] for r in journal.get("ranges", [])),
        "kinds": sorted({r["kind"] for r in journal.get("ranges", [])}),
    }
    patched_sha, patched_size = hash_file(target_iso, label="已打补丁副本")
    state.update({"patched": True, "journal": journal_path,
                  "current_sha256": patched_sha, "manifest": manifest_path})
    save_iso_state(state_path, state)
    report["iso"].update({"target_sha256": patched_sha, "target_size": patched_size})
    log(f"apply 完成：{report['journal']['n_ranges']} 段 / "
        f"{report['journal']['bytes']} 字节；补丁副本 sha256={patched_sha}")

    all_ok = True
    failures_now = []

    def fail(name):
        nonlocal all_ok
        all_ok = False
        failures_now.append(name)

    # ---- 6. 挂载校验 ----
    expected_records = {it["entry"]: it["expected_rec"] for it in prepared}
    expected_idx = expected_idx_bytes(orig_idx_bytes, expected_records)
    report["expected_patched_idx"] = {
        "idx_sha256": sha256_bytes(expected_idx),
        "records": {str(k): v for k, v in expected_records.items()},
    }
    if args.skip_mount:
        report["mount"] = {"skipped": True}
        log("跳过挂载校验（--skip-mount）")
    else:
        mount_jobs = [{"name": f"entry{it['entry']}_stored", "file": BIN_PATH,
                       "offset": it["expected_rec"]["offset"],
                       "length": len(it["stored_bytes"])} for it in prepared]
        mount_jobs.append({"name": "idx_full", "file": IDX_PATH, "offset": 0,
                           "length": src_idx_size})
        mount_expected = {
            "file_sizes": {BIN_PATH: src_bin_size, IDX_PATH: src_idx_size,
                           **{p: v for p, v in (other_sizes or {}).items() if v is not None}},
            "hashes": {f"entry{it['entry']}_stored": sha256_bytes(it["stored_bytes"])
                       for it in prepared},
        }
        mount_expected["hashes"]["idx_full"] = sha256_bytes(expected_idx)
        mount_info, mount_ok, mount_notes = verify_mount(
            target_iso, mount_jobs, mount_expected, zh_dir)
        mount_info["ok"] = mount_ok
        mount_info["notes"] = mount_notes
        report["mount"] = mount_info
        if mount_ok:
            log("挂载校验通过：UDF/PS3VOLUME、BIN/IDX 大小不变、读回 SHA-256 一致")
        else:
            log(f"挂载校验失败: {mount_notes}")
            fail("mount")

    # ---- 7. ISO 直读校验 ----
    readback = verify_iso_readback_multi(target_iso, prepared, orig_idx_bytes)
    report["readback"] = readback
    if readback["ok"]:
        log(f"ISO 直读校验通过：{readback['n_ok']}/{readback['n_total']} 条目文本逐行一致；"
            f"IDX 仅 {readback['idx']['n_changed_records']} 条记录变化")
    else:
        log("ISO 直读校验失败")
        fail("readback")

    # ---- 8. 回滚校验 + 重新打补丁 ----
    if args.skip_undo:
        report["undo"] = {"skipped": True}
        log("跳过回滚校验（--skip-undo）")
    else:
        log("iso_patch --undo 回滚校验...")
        res_undo = run_cmd(iso_tool("--undo", "--iso", target_iso,
                                    "--journal", journal_path))
        report["undo"] = {"ok": False, "cmd": res_undo}
        if res_undo["returncode"] != 0:
            log(f"回滚失败: {res_undo['stderr']}")
            fail("undo")
        else:
            undone_sha, _ = hash_file(target_iso, label="回滚后副本")
            undo_ok = undone_sha == source_sha
            report["undo"].update({"sha256": undone_sha, "equals_source": undo_ok,
                                   "source_sha256": source_sha})
            if not undo_ok:
                log("回滚校验失败：副本哈希未回到原始 ISO")
                fail("undo_sha")
            else:
                log("回滚校验通过：副本 SHA-256 == 原始 ISO")
                state.update({"patched": False, "current_sha256": undone_sha})
                save_iso_state(state_path, state)
                log("重新打补丁（最终副本）...")
                res2 = run_cmd(iso_tool("--apply", "--iso", target_iso,
                                        "--manifest", manifest_path,
                                        "--journal", journal_path, "--out", plan_path))
                if res2["returncode"] != 0:
                    log(f"重新 apply 失败: {res2['stderr']}")
                    fail("reapply")
                else:
                    final_sha, final_size = hash_file(target_iso, label="最终副本")
                    report["iso"].update({"final_sha256": final_sha,
                                          "final_size": final_size,
                                          "reapply_deterministic": final_sha == patched_sha})
                    report["undo"].update({"ok": True, "reapply_sha256": final_sha})
                    state.update({"patched": True, "journal": journal_path,
                                  "current_sha256": final_sha})
                    save_iso_state(state_path, state)
                    if final_sha == patched_sha:
                        log(f"重新打补丁完成，SHA-256 与首次一致：{final_sha}")
                    else:
                        log("警告：重新打补丁后 SHA-256 与首次不同")
                        fail("reapply_sha")

    # ---- 9. 汇总 ----
    report["finished"] = time.strftime("%Y-%m-%d %H:%M:%S")
    report["elapsed_s"] = round(time.time() - t_start, 1)
    report["failures_now"] = failures_now
    report["all_ok"] = (all_ok and readback.get("ok", False)
                        and report.get("mount", {}).get("ok", True)
                        and report.get("undo", {}).get("ok", True))
    report["ok"] = report["all_ok"]
    report["totals"] = {
        "entries": len(prepared),
        "overrides": sum(it["overrides_total"] for it in prepared),
        "inflated_orig": sum(it["inflated_orig"] for it in prepared),
        "inflated_new": sum(len(it["new_payload"]) for it in prepared),
        "stored_orig": sum(it["stored_orig"] for it in prepared),
        "stored_new": sum(len(it["stored_bytes"]) for it in prepared),
        "min_headroom": min(it["headroom"] for it in prepared),
    }
    report["reproduce"] = [
        "py -3 tools/build_patch.py --overrides \"data/translation/patch_map_*.json\"",
        f"powershell -NoProfile -ExecutionPolicy Bypass -File {work}/zh/verify_mount.ps1 "
        f"-Iso {target_iso} -Jobs {work}/zh/mount-jobs.json -Out {work}/zh/mount-result.json",
        f"py -3 tools/iso_patch.py --undo --iso {target_iso} --journal {journal_path}",
    ]
    write_json(report_path, report)
    log("=" * 78)
    log(f"条目数 {len(prepared)}，覆盖行 {report['totals']['overrides']}；"
        f"payload {report['totals']['inflated_orig']} -> {report['totals']['inflated_new']}；"
        f"stored {report['totals']['stored_orig']} -> {report['totals']['stored_new']}")
    log(f"补丁镜像: {target_iso}")
    log(f"  sha256 = {report['iso'].get('final_sha256') or report['iso'].get('target_sha256')}")
    log(f"  size   = {report['iso'].get('final_size') or report['iso'].get('target_size')}")
    log(f"校验报告: {report_path}")
    log(f"总体: {'通过' if report['all_ok'] else '失败: ' + ', '.join(failures_now)}")
    log(f"耗时 {report['elapsed_s']} 秒")
    return 0 if report["all_ok"] else 4


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(
        description="重建条目 payload -> 重压缩 -> 打补丁进 ISO 副本 -> 挂载/直读/回滚验证")
    ap.add_argument("--entry", type=int, default=1, help="LINKDATA 条目号（默认 1；批量模式忽略）")
    ap.add_argument("--overrides", required=True, nargs="+",
                    help="覆盖表 JSON：一个文件=单条目模式；多个文件/通配符/目录=批量模式")
    ap.add_argument("--payload", help="原始解压 payload（默认 data/extracted/NNNNN.bin）")
    ap.add_argument("--source-iso", default=DEFAULT_SOURCE_ISO, help="原始只读 ISO")
    ap.add_argument("--out-iso", help="补丁副本路径（默认 data/patch2/game.zh-entry1.iso）")
    ap.add_argument("--work-dir", default=DEFAULT_WORK_DIR, help="中间产物目录")
    ap.add_argument("--report", help="校验报告路径（默认 <work>/verify-entryN.json）")
    ap.add_argument("--recreate-iso", action="store_true", help="强制重新复制 ISO 副本")
    ap.add_argument("--skip-mount", action="store_true", help="跳过挂载校验")
    ap.add_argument("--skip-undo", action="store_true", help="跳过回滚校验")
    ap.add_argument("--level", type=int, default=9, help="zlib 压缩级别（默认 9）")
    ap.add_argument("--mem-level", type=int, default=9, help="zlib memLevel（默认 9）")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    overrides_files = expand_overrides_args(args.overrides)
    if not overrides_files:
        raise SystemExit("--overrides 没有匹配到任何文件")
    if len(overrides_files) > 1:
        return run_batch(args, overrides_files)
    args.overrides = overrides_files[0]

    t_start = time.time()
    entry = args.entry
    work = os.path.abspath(args.work_dir)
    os.makedirs(work, exist_ok=True)
    source_iso = os.path.abspath(args.source_iso)
    target_iso = os.path.abspath(args.out_iso or os.path.join(work, ISO_NAME))
    state_path = os.path.join(work, "iso-state.json")
    journal_path = os.path.join(work, f"journal-entry{entry}.json")
    plan_path = os.path.join(work, "patch-plan.json")
    report_path = os.path.abspath(args.report or os.path.join(work, f"verify-entry{entry}.json"))
    payload_in = os.path.abspath(args.payload or
                                 os.path.join(DEFAULT_EXTRACTED, f"{entry:05d}.bin"))
    overrides_path = os.path.abspath(args.overrides)
    new_payload_path = os.path.join(work, f"entry{entry}_new.bin")
    stored_path = os.path.join(work, f"entry{entry}_stored.bin")
    manifest_path = os.path.join(work, f"manifest-entry{entry}.json")

    report = {
        "task": f"LINKDATA 条目 #{entry} 文本回写 + ISO 补丁验证",
        "started": time.strftime("%Y-%m-%d %H:%M:%S"),
        "entry": entry,
        "paths": {
            "source_iso": source_iso,
            "target_iso": target_iso,
            "payload_in": payload_in,
            "overrides": overrides_path,
            "work_dir": work,
        },
    }

    # ---- 0. 输入存在性 ----
    for p in (source_iso, payload_in, overrides_path):
        if not os.path.isfile(p):
            raise SystemExit(f"输入文件不存在: {p}")
    for p in (ORIG_IDX,):
        if not os.path.isfile(p):
            raise SystemExit(f"缺少原始 IDX: {p}")

    orig_idx_bytes = open(ORIG_IDX, "rb").read()
    records = idx_records(orig_idx_bytes)
    if entry >= len(records):
        raise SystemExit(f"条目下标越界: {entry}")
    orig_rec = records[entry]
    report["orig_entry"] = orig_rec
    report["orig_idx_sha256"] = sha256_bytes(orig_idx_bytes)

    # ---- 1. 从原始 ISO 读元数据（只读） ----
    log("读取原始 ISO 的 UDF 元数据（只读）...")
    img = iso_patch.UdfImage(source_iso)
    try:
        bin_info = img.file_info(BIN_PATH)
        idx_info = img.file_info(IDX_PATH)
        src_bin_size = bin_info["info_len"]
        src_idx_size = idx_info["info_len"]
        src_idx_bytes = iso_patch.read_iso_file_full(img, idx_info)
        other_sizes = {}
        for p in OTHER_FILES:
            try:
                other_sizes[p] = img.file_info(p)["info_len"]
            except Exception as ex:  # noqa: BLE001
                other_sizes[p] = None
                log(f"  警告: 读不到 {p} 的 UDF 记录: {ex}")
        iso_meta = {
            "volume_id": img.volume_id,
            "logical_volume_id": img.logical_volume_id,
            "iso_size": img.size,
            "bin_size": src_bin_size,
            "bin_extents": len(bin_info["extents"]),
            "idx_size": src_idx_size,
            "other_sizes": other_sizes,
        }
    finally:
        img.close()
    report["source_iso_meta"] = iso_meta
    if src_idx_bytes != orig_idx_bytes:
        raise SystemExit("ISO 内的 LINKDATA.IDX 与 backup/original/LINKDATA.IDX 不一致，拒绝继续")
    slot_bytes, slot_end = compute_slot(records, entry, src_bin_size)
    report["slot"] = {"offset": orig_rec["offset"], "slot_bytes": slot_bytes,
                      "slot_end": slot_end, "bin_size": src_bin_size}
    log(f"条目 #{entry}: offset={orig_rec['offset']} inflated={orig_rec['inflated']} "
        f"stored={orig_rec['stored']} compressed={orig_rec['compressed']} "
        f"槽位={slot_bytes} 字节")

    # ---- 2. 回写文本 -> 新 payload ----
    log(f"回写文本: {os.path.basename(payload_in)} + {os.path.basename(overrides_path)}")
    payload = open(payload_in, "rb").read()
    decl_entry, entries, meta = rebuild.load_overrides_file(overrides_path)
    meta = dict(meta or {})
    meta["overrides_file"] = overrides_path
    if decl_entry is not None:
        meta["entry"] = decl_entry
    new_payload, rebuild_report = rebuild.apply_overrides(
        payload, entries, entry=entry, meta=meta, level=args.level, mem_level=args.mem_level)
    rebuild_report["payload_in"] = payload_in
    rebuild_report["payload_out"] = new_payload_path
    with open(new_payload_path, "wb") as f:
        f.write(new_payload)
    write_json(os.path.join(work, f"rebuild-report-entry{entry}.json"), rebuild_report)
    report["rebuild"] = {
        "synthetic": bool(meta.get("synthetic") or (meta.get("meta") or {}).get("synthetic")),
        "overrides_total": len(entries),
        "orig_payload_size": len(payload),
        "new_payload_size": len(new_payload),
        "delta": len(new_payload) - len(payload),
        "payload_sha256": sha256_bytes(new_payload),
        "checks": rebuild_report["checks"],
        "tables": rebuild_report["tables"],
        "report_file": os.path.join(work, f"rebuild-report-entry{entry}.json"),
    }
    if not rebuild_report["ok"]:
        raise SystemExit("rebuild 自检失败，终止")
    log(f"新 payload: {len(payload)} -> {len(new_payload)} 字节 "
        f"({len(new_payload) - len(payload):+d})，自检通过")

    # ---- 3. 重新压缩为 LINKDATA 条目存储格式 ----
    log("重新分块 zlib 压缩（keep_compression=false，raw 条目改 compressed=1）...")
    rep = repack.repack_entry_data({"compressed": orig_rec["compressed"]}, new_payload,
                                   layout=None, keep_compression=False,
                                   level=args.level, mem_level=args.mem_level)
    stored_bytes = rep["stored_bytes"]
    layout = repack.parse_stored_header(stored_bytes)
    back = repack.inflate_stored(stored_bytes, len(new_payload))
    if back != new_payload:
        raise SystemExit("重压缩往返不一致")
    with open(stored_path, "wb") as f:
        f.write(stored_bytes)
    report["repack"] = {
        "chunk_size": layout["chunk_size"],
        "chunk_count": layout["chunk_count"],
        "inflated": len(new_payload),
        "stored_orig": orig_rec["stored"],
        "stored_new": len(stored_bytes),
        "slot_bytes": slot_bytes,
        "fits": len(stored_bytes) <= slot_bytes,
        "headroom_bytes": slot_bytes - len(stored_bytes),
        "stored_sha256": sha256_bytes(stored_bytes),
        "compressed_flag": 1,
    }
    log(f"压缩后 stored={len(stored_bytes)}（原 {orig_rec['stored']}，槽位 {slot_bytes}，"
        f"余量 {slot_bytes - len(stored_bytes)}）")
    if len(stored_bytes) > slot_bytes:
        raise SystemExit("新 stored 超过原槽位，无法原位打补丁（需换方案，见 docs/07）")

    # ---- 4. manifest ----
    write_json(manifest_path, {"entries": [{
        "index": entry,
        "file": os.path.basename(new_payload_path),
        "keep_compression": False,
        "strategy": "auto",
    }]})
    report["manifest"] = manifest_path

    # ---- 5. 准备 ISO 副本 ----
    source_sha, source_size, recreated = ensure_target_iso(
        args, source_iso, target_iso, state_path, journal_path)
    state = load_iso_state(state_path)
    report["iso"] = {
        "source": source_iso,
        "source_sha256": source_sha,
        "source_size": source_size,
        "target": target_iso,
        "recreated": recreated,
    }
    if os.path.getsize(target_iso) != source_size:
        raise SystemExit("ISO 副本大小与原始 ISO 不一致")

    # 副本应当是干净的原始 ISO（IDX 与 backup 一致）
    img = iso_patch.UdfImage(target_iso)
    try:
        t_idx = iso_patch.read_iso_file_full(img, img.file_info(IDX_PATH))
    finally:
        img.close()
    if t_idx != orig_idx_bytes:
        raise SystemExit("ISO 副本的 LINKDATA.IDX 不是原始内容（清理失败），拒绝打补丁")

    # ---- 6. dry-run 生成计划并校验 ----
    log("iso_patch --dry-run 生成补丁计划...")
    res = run_cmd(iso_tool("--dry-run", "--iso", target_iso,
                           "--manifest", manifest_path, "--out", plan_path))
    log(res["stdout"].strip() if not args.quiet else "  (dry-run 输出略)")
    report["dry_run"] = res
    if res["returncode"] != 0:
        raise SystemExit(f"dry-run 失败（{res['returncode']}）:\n{res['stderr']}")
    plan = read_json(plan_path, {}) or {}
    plan_entry = (plan.get("entries") or [{}])[0]
    new_rec = plan_entry.get("new") or {}
    expected_rec = {"offset": orig_rec["offset"], "inflated": len(new_payload),
                    "stored": len(stored_bytes), "compressed": 1}
    plan_ok = (plan.get("summary", {}).get("n_not_fit", 1) == 0
               and plan_entry.get("fits") is True
               and plan_entry.get("placement") == "inplace"
               and {k: new_rec.get(k) for k in expected_rec} == expected_rec)
    report["plan"] = {
        "ok": plan_ok,
        "summary": plan.get("summary"),
        "placement": plan_entry.get("placement"),
        "new_record": new_rec,
        "expected_record": expected_rec,
        "plan_file": plan_path,
    }
    if not plan_ok:
        raise SystemExit(f"补丁计划不符合预期: {json.dumps(report['plan'], ensure_ascii=False)}")
    log(f"计划通过：{plan['summary']['n_writes']} 段写入，"
        f"{plan['summary']['total_write_bytes']} 字节")

    # ---- 7. apply ----
    log("iso_patch --apply 写入 ISO 副本...")
    res = run_cmd(iso_tool("--apply", "--iso", target_iso, "--manifest", manifest_path,
                           "--journal", journal_path, "--out", plan_path))
    report["apply"] = res
    if res["returncode"] != 0:
        raise SystemExit(f"apply 失败（{res['returncode']}）:\n{res['stderr']}\n{res['stdout']}")
    journal = read_json(journal_path, {}) or {}
    journal_bytes = sum(r["length"] for r in journal.get("ranges", []))
    report["journal"] = {
        "path": journal_path,
        "n_ranges": len(journal.get("ranges", [])),
        "bytes": journal_bytes,
        "kinds": sorted({r["kind"] for r in journal.get("ranges", [])}),
    }
    log(f"apply 完成：{len(journal.get('ranges', []))} 段 / {journal_bytes} 字节")
    patched_sha, patched_size = hash_file(target_iso, label="已打补丁副本")
    state.update({"patched": True, "journal": journal_path,
                  "current_sha256": patched_sha,
                  "manifest": manifest_path,
                  "overrides": overrides_path})
    save_iso_state(state_path, state)
    report["iso"].update({"target_sha256": patched_sha, "target_size": patched_size})

    all_ok = True
    failures = []

    def note_fail(name):
        nonlocal all_ok
        all_ok = False
        failures.append(name)

    # ---- 8. 挂载校验 ----
    mount_jobs = [
        {"name": "entry_stored_new", "file": BIN_PATH,
         "offset": orig_rec["offset"], "length": len(stored_bytes)},
        {"name": "idx_entry_record", "file": IDX_PATH,
         "offset": entry * IDX_ENTRY_SIZE, "length": IDX_ENTRY_SIZE},
        {"name": "idx_full", "file": IDX_PATH, "offset": 0, "length": src_idx_size},
    ]
    mount_expected = {
        "file_sizes": {BIN_PATH: src_bin_size, IDX_PATH: src_idx_size,
                       **{p: v for p, v in (iso_meta["other_sizes"] or {}).items()
                          if v is not None}},
        "hashes": {"entry_stored_new": sha256_bytes(stored_bytes)},
    }
    # 期望的补丁后 IDX = 原始 IDX + 新记录
    expected_idx = bytearray(orig_idx_bytes)
    expected_idx[entry * 32:(entry + 1) * 32] = struct.pack(
        ">QQQQ", expected_rec["offset"], expected_rec["inflated"],
        expected_rec["stored"], expected_rec["compressed"])
    expected_idx = bytes(expected_idx)
    mount_expected["hashes"]["idx_entry_record"] = sha256_bytes(
        expected_idx[entry * 32:(entry + 1) * 32])
    mount_expected["hashes"]["idx_full"] = sha256_bytes(expected_idx)
    report["mount_expected"] = mount_expected
    report["expected_patched_idx"] = {
        "record": expected_rec,
        "idx_sha256": sha256_bytes(expected_idx),
        "idx_entry_record_sha256": sha256_bytes(expected_idx[entry * 32:(entry + 1) * 32]),
    }
    if args.skip_mount:
        log("跳过挂载校验（--skip-mount）")
        report["mount"] = {"skipped": True}
    else:
        mount_info, mount_ok, mount_notes = verify_mount(
            target_iso, mount_jobs, mount_expected, work)
        report["mount"] = mount_info
        report["mount"]["ok"] = mount_ok
        report["mount"]["notes"] = mount_notes
        if mount_ok:
            log("挂载校验通过：UDF/PS3VOLUME、BIN/IDX 大小不变、读回 SHA-256 一致")
        else:
            log(f"挂载校验失败: {mount_notes}")
            note_fail("mount")

    # ---- 9. ISO 直读校验 ----
    # 用覆盖表构造 expected_by_path（verify_text 需要）
    by_path = {}
    for item in entries:
        path = tuple(item["path"])
        field = int(item.get("field", 0))
        text = item.get("text")
        data = text.encode("utf-8") if text is not None else None
        if data is None and "text_b64" in item:
            import base64
            data = base64.b64decode(item["text_b64"])
        by_path.setdefault(path, {})[(int(item["row"]), field)] = data
    readback = verify_iso_readback(target_iso, entry, payload, by_path, stored_bytes,
                                   new_payload, orig_idx_bytes)
    report["readback"] = readback
    if readback["ok"]:
        log(f"ISO 直读校验通过：stored {len(stored_bytes)} 字节解压后逐行比对一致；"
            f"IDX 仅条目 #{entry} 记录变化")
    else:
        log("ISO 直读校验失败")
        note_fail("readback")

    # ---- 10. 回滚校验 + 重新打补丁 ----
    if args.skip_undo:
        log("跳过回滚校验（--skip-undo）")
        report["undo"] = {"skipped": True}
    else:
        log("iso_patch --undo 回滚校验...")
        res_undo = run_cmd(iso_tool("--undo", "--iso", target_iso, "--journal", journal_path))
        report["undo"] = {"cmd": res_undo, "ok": False}
        if res_undo["returncode"] != 0:
            log(f"回滚失败: {res_undo['stderr']}")
            note_fail("undo")
        else:
            undone_sha, _ = hash_file(target_iso, label="回滚后副本")
            undo_ok = (undone_sha == source_sha)
            report["undo"].update({"ok": undo_ok, "sha256": undone_sha,
                                   "equals_source": undo_ok,
                                   "source_sha256": source_sha})
            state.update({"patched": False, "current_sha256": undone_sha})
            save_iso_state(state_path, state)
            if undo_ok:
                log("回滚校验通过：副本 SHA-256 == 原始 ISO")
                log("重新打补丁（最终副本）...")
                res = run_cmd(iso_tool("--apply", "--iso", target_iso,
                                       "--manifest", manifest_path,
                                       "--journal", journal_path, "--out", plan_path))
                if res["returncode"] != 0:
                    log(f"重新 apply 失败: {res['stderr']}")
                    note_fail("reapply")
                else:
                    final_sha, final_size = hash_file(target_iso, label="最终副本")
                    report["iso"].update({"final_sha256": final_sha,
                                          "final_size": final_size,
                                          "reapply_deterministic": final_sha == patched_sha})
                    report["undo"]["reapply_sha256"] = final_sha
                    state.update({"patched": True, "journal": journal_path,
                                  "current_sha256": final_sha})
                    save_iso_state(state_path, state)
                    if final_sha == patched_sha:
                        log(f"重新打补丁完成，SHA-256 与首次一致：{final_sha}")
                    else:
                        log("警告：重新打补丁后 SHA-256 与首次不同")
                        note_fail("reapply_sha")
            else:
                log("回滚校验失败：副本哈希未回到原始 ISO")
                note_fail("undo_sha")

    # ---- 11. 汇总 ----
    report["finished"] = time.strftime("%Y-%m-%d %H:%M:%S")
    report["elapsed_s"] = round(time.time() - t_start, 1)
    report["failures"] = failures
    report["all_ok"] = all_ok and report["readback"].get("ok", False) \
        and report.get("mount", {}).get("ok", True) and report.get("undo", {}).get("ok", True)
    report["reproduce"] = [
        f"py -3 tools/rebuild.py --entry {entry} --overrides {overrides_path} "
        f"--out {new_payload_path} --report {work}/rebuild-report-entry{entry}.json",
        f"py -3 tools/build_patch.py --entry {entry} --overrides {overrides_path}",
        f"powershell -NoProfile -ExecutionPolicy Bypass -File {work}/verify_mount.ps1 "
        f"-Iso {target_iso} -Jobs {work}/mount-jobs.json -Out {work}/mount-result.json",
        f"py -3 tools/iso_patch.py --undo --iso {target_iso} --journal {journal_path}",
    ]
    write_json(report_path, report)
    log("=" * 78)
    log(f"重建: payload {len(payload)} -> {len(new_payload)} 字节；"
        f"stored {orig_rec['stored']} -> {len(stored_bytes)} 字节 "
        f"（槽位 {slot_bytes}，余量 {slot_bytes - len(stored_bytes)}）")
    log(f"补丁 ISO: {target_iso}")
    log(f"  sha256 = {report['iso'].get('final_sha256') or report['iso'].get('target_sha256')}")
    log(f"  size   = {report['iso'].get('final_size') or report['iso'].get('target_size')}")
    log(f"校验报告: {report_path}")
    log(f"总体: {'通过' if report['all_ok'] else '失败: ' + ', '.join(failures)}")
    log(f"耗时 {report['elapsed_s']} 秒")
    return 0 if report["all_ok"] else 4


if __name__ == "__main__":
    sys.exit(main())
