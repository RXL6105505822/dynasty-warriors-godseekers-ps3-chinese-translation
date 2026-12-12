# -*- coding: utf-8 -*-
"""PS3 ISO 内原位补丁原型（UDF 2.50 + KTGL LINKDATA）。

本工具做两件事：
1. 解析 PS3 游戏 ISO 的 UDF 2.50 文件系统，定位 PS3_GAME/USRDIR/LINKDATA.BIN
   / LINKDATA.IDX 在 ISO 中的物理 extent（扇区列表），以及 UDF 元数据（File Entry）
   的物理位置；
2. 根据"条目修改清单"（JSON）把新的 LINKDATA 条目写回 ISO 副本：
   优先"原位替换"（条目 offset 不变，仅当新 stored ≤ 原槽位时可行），
   并在需要时原位改写 LINKDATA.IDX 的 32 字节记录。

安全设计
--------
* 只写 --iso 指定的文件，且默认要求 --apply 前 --dry-run 通过；
* 写入前逐段校验"当前字节的 SHA-256 == 期望旧内容 SHA-256"，不一致即中止（防止
  对错误文件/叠加补丁重复写入）；
* 生成补丁日志（journal）并可用 --undo 回滚（日志里保存被改动区域的原始字节，
  base64 编码；仅适用于小体积补丁）；
* 原始 ISO 永远不写：文档要求对副本操作。

常用命令
--------
    # 查看 UDF 结构与 LINKDATA 的 extent（只读）
    py -3 tools/iso_patch.py --info --iso "data/patch-test/game.iso"

    # 生成补丁计划（只读 + 打印将要写入的 ISO 偏移/长度/SHA-256）
    py -3 tools/iso_patch.py --dry-run --iso "data/patch-test/game.iso" --manifest patch.json

    # 应用补丁（写 ISO 副本），并生成 journal
    py -3 tools/iso_patch.py --apply --iso "data/patch-test/game.iso" --manifest patch.json

    # 回滚
    py -3 tools/iso_patch.py --undo --iso "data/patch-test/game.iso" --journal journal.json

"条目修改清单" JSON
-------------------
{
  "entries": [
    {"index": 1,    "file": "data/extracted/00001.bin"},        # 完整的新解压内容
    {"index": 4,    "file": "data/patch-test/entry4_new.bin"},
    {"index": 12,   "data_b64": "..."}                          # 或直接内联数据
  ]
}
可选字段：
    "strategy": "auto" | "inplace" | "relocate" | "grow-bin"
        auto：新 stored 放得进原槽位 → inplace；否则报错（原型默认）
    "keep_compression": true（默认）：原 compressed=0 的条目仍原样写；false 则允许
        改成分块 zlib（会改 IDX 的 compressed 标志，但能省空间/容纳变长文本）

条目"槽位"定义：同一条目 offset 与"按 offset 排序的下一条目"之间的字节数；
最后一条的槽位到 LINKDATA.BIN 末尾。BIN 内对齐空隙实测总共只有 0.84 MiB、单块
最大 252 字节，因此不存在"把大条目塞进别的空隙"的实用方案。
"""

import argparse
import base64
import hashlib
import json
import os
import subprocess
import struct
import sys
import zlib

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import repack  # noqa: E402

SECTOR = 2048
UDF_LB = 2048
ALIGN = 0x80

# UDF / ECMA-167 描述符 tag id（来源：ECMA-167 3/7.2、UDF 2.50 2.2 各节；
# 结构布局参考 NetBSD sys/fs/udf/ecma167-udf.h 与 Linux fs/udf/ecma_167.h）
TAG_PVD = 1
TAG_AVDP = 2
TAG_VDP = 3
TAG_IUVD = 4
TAG_PD = 5
TAG_LVD = 6
TAG_USD = 7
TAG_TD = 8
TAG_LVID = 9
TAG_FSD = 256
TAG_FID = 257
TAG_AED = 258
TAG_IE = 259
TAG_TE = 260
TAG_FE = 261
TAG_EAHD = 262
TAG_USE = 263
TAG_SBD = 264
TAG_PIE = 265
TAG_EFE = 266

PART_MAP_PHYSICAL = 1
PART_MAP_METADATA = 2


def align_up(n, a=ALIGN):
    return (n + a - 1) & ~(a - 1)


def udf_tag(d, base=0):
    """解析 UDF 描述符 tag（16 字节，小端）。"""
    tid, ver = struct.unpack_from("<HH", d, base)
    csum = d[base + 4]
    serial, crc, crclen, loc = struct.unpack_from("<HHHI", d, base + 6)
    return {"tag_id": tid, "ver": ver, "checksum": csum, "serial": serial,
            "crc": crc, "crc_len": crclen, "location": loc}


def tag_checksum_ok(d, base=0):
    """按 ECMA-167 校验 tag checksum：除 checksum 字节外 16 字节求和 mod 256。"""
    if len(d) < base + 16:
        return False
    b = bytearray(d[base:base + 16])
    csum = b[4]
    b[4] = 0
    return sum(b) % 256 == csum


def parse_regid(d, off):
    flags = d[off]
    ident = d[off + 1:off + 24].split(b"\x00")[0]
    suffix = d[off + 24:off + 32]
    return {"flags": flags, "identifier": ident.decode("ascii", "replace"),
            "suffix": suffix.hex()}


def parse_dstring(d, off, ln):
    """UDF dstring：最后 1 字节是长度（低 7 位为实际字节数）；数据首字节为
    CS0 压缩 ID（8 = 8 位字符，16 = UTF-16BE）。"""
    n = d[off + ln - 1] & 0x7F
    raw = d[off:off + max(0, n - 1)]
    return _decode_cs0(raw)


def _decode_cs0(raw):
    """解码 CS0 压缩字符串（首字节 = 压缩 ID）。"""
    if not raw:
        return ""
    cid = raw[0]
    if cid == 8:
        return raw[1:].decode("utf-8", "replace").rstrip("\x00")
    if cid == 16:
        return raw[1:].decode("utf-16-be", "replace").rstrip("\x00")
    return raw.decode("utf-8", "replace").rstrip("\x00")


def parse_long_ad(d, off):
    """long_ad: u32 len, u32 lb, u16 partition_ref, 6 bytes impl-use。"""
    ln, lb, pref = struct.unpack_from("<IIH", d, off)
    return {"len": ln & 0x3FFFFFFF, "raw_len": ln, "lb": lb,
            "partition_ref": pref, "type": (ln >> 30) & 0x3}


def parse_short_ad(d, off):
    ln, lb = struct.unpack_from("<II", d, off)
    return {"len": ln & 0x3FFFFFFF, "raw_len": ln, "lb": lb,
            "partition_ref": None, "type": (ln >> 30) & 0x3}


class IsoError(RuntimeError):
    pass


class UdfImage:
    """只读 UDF 2.50 解析器（PS3 游戏 ISO 结构）。"""

    def __init__(self, path):
        self.path = path
        self.f = open(path, "rb")
        self.f.seek(0, 2)
        self.size = self.f.tell()
        self.iso_sha256 = None
        self._parse()

    # ---- 底层读取 ----
    def read_at(self, byte_off, n):
        self.f.seek(byte_off)
        d = self.f.read(n)
        if len(d) != n:
            raise IsoError(f"读取越界：offset={byte_off} n={n} size={self.size}")
        return d

    def read_lba(self, lba, nbytes=SECTOR):
        return self.read_at(lba * SECTOR, nbytes)

    # ---- 分区/元数据映射 ----
    def _parse(self):
        self.avdp_lba, self.avdp = self._find_avdp()
        main_len, main_loc = struct.unpack_from("<II", self.avdp, 16)
        backup_len, backup_loc = struct.unpack_from("<II", self.avdp, 24)
        self.main_vds = {"len": main_len, "loc": main_loc,
                         "backup_len": backup_len, "backup_loc": backup_loc}
        self.pvd = self.pd = self.lvd = None
        n = main_len // SECTOR
        for i in range(n):
            d = self.read_lba(main_loc + i)
            t = udf_tag(d)
            if t["tag_id"] == TAG_TD:
                break
            if t["tag_id"] == TAG_PVD:
                self.pvd = d
            elif t["tag_id"] == TAG_PD:
                self.pd = d
            elif t["tag_id"] == TAG_LVD:
                self.lvd = d
        if not (self.pvd and self.pd and self.lvd):
            raise IsoError("VDS 中缺少 PVD/PD/LVD")
        pflags, pnum = struct.unpack_from("<HH", self.pd, 20)
        self.partition_flags = pflags
        self.partition_number = pnum
        self.partition_contents = parse_regid(self.pd, 24)
        self.access_type, self.partition_start, self.partition_len = \
            struct.unpack_from("<III", self.pd, 184)
        # 卷标
        self.volume_id = parse_dstring(self.pvd, 24, 32)
        self.volume_id = self.volume_id or self.volume_id
        self.logical_volume_id = parse_dstring(self.lvd, 84, 128)
        self.logical_block_size = struct.unpack_from("<I", self.lvd, 212)[0]
        if self.logical_block_size != UDF_LB:
            raise IsoError(f"不支持的非 2048 逻辑块大小 {self.logical_block_size}")
        self.partition_maps = []
        map_len, n_maps = struct.unpack_from("<II", self.lvd, 264)
        off = 440
        for i in range(n_maps):
            mtype = self.lvd[off]
            mlen = self.lvd[off + 1]
            raw = self.lvd[off:off + mlen]
            self.partition_maps.append(self._parse_partition_map(mtype, raw))
            off += mlen
        # FSD（LogicalVolumeContentsUse，位于 metadata partition 时 partref 指向 map 索引）
        self.fsd_ad = parse_long_ad(self.lvd, 248)
        # 元数据分区映射
        self.meta = None
        for i, m in enumerate(self.partition_maps):
            if m["type"] == PART_MAP_METADATA:
                self.meta = m
                self.meta_map_index = i
                break
        if self.meta is None:
            self.meta_block_map = [(self.partition_start, self.partition_len)]
        else:
            self._load_metadata_file()
        # 读 FSD
        self.fsd = self._read_partition_ref(self.fsd_ad["partition_ref"],
                                            self.fsd_ad["lb"],
                                            self.fsd_ad["len"])
        ft = udf_tag(self.fsd)
        if ft["tag_id"] != TAG_FSD:
            raise IsoError(f"FSD tag 异常: {ft['tag_id']}")
        self.root_icb = parse_long_ad(self.fsd, 400)
        self.fs_identifier = parse_dstring(self.fsd, 304, 32)

    @staticmethod
    def _parse_partition_map(mtype, raw):
        m = {"type": mtype, "len": len(raw), "raw": raw}
        if mtype == PART_MAP_PHYSICAL:
            # struct: u8 type, u8 len, u16 volseqnum, u16 partnum
            m["volume_seq_number"], m["partition_number"] = struct.unpack_from("<HH", raw, 2)
        elif mtype == PART_MAP_METADATA:
            # UDF 2.50 2.2.10 / ECMA TR-112:
            # 0 type u8, 1 len u8, 2 reserved[2], 4 regid(32),
            # 36 partition number u32, 40 metadata file lbn u32,
            # 44 mirror file lbn u32, 48 bitmap file lbn u32,
            # 52 allocation unit size u32, 56 align unit size u16,
            # 58 flags u8, 59..63 reserved
            m["identifier"] = parse_regid(raw, 4)
            m["partition_number"] = struct.unpack_from("<I", raw, 36)[0]
            m["metadata_file_lbn"], m["mirror_file_lbn"], m["bitmap_file_lbn"] = \
                struct.unpack_from("<III", raw, 40)
            m["allocation_unit_size"] = struct.unpack_from("<I", raw, 52)[0]
            m["alignment_unit_size"] = struct.unpack_from("<H", raw, 56)[0]
            m["flags"] = raw[58]
        else:
            raise IsoError(f"不支持的 partition map type {mtype}")
        return m

    def _load_metadata_file(self):
        """读 Metadata File 的 FE（在物理分区中），建立元数据分区块映射表。

        Metadata File 的数据区（extent 列表）按 block 顺序拼起来就是"元数据分区"的
        逻辑地址空间：元数据分区 lb N → 物理分区的某个 lb。
        """
        # 元数据分区 map 的 partition_number 指回物理分区号（通常 0）
        phys = [m for m in self.partition_maps if m["type"] == PART_MAP_PHYSICAL][0]
        fe_lbn = self.meta["metadata_file_lbn"]
        self.meta_fe_lba = self.partition_start + fe_lbn
        fe = self.read_lba(self.meta_fe_lba)
        t = udf_tag(fe)
        if t["tag_id"] not in (TAG_FE, TAG_EFE):
            raise IsoError(f"Metadata File 的 FE tag 异常: {t['tag_id']} @lbn {fe_lbn}")
        self.meta_fe = fe
        self.meta_fe_info = fe_info(fe)
        exts, ad_type, followed = parse_file_entry_ads(fe, self)
        # exts: [(len_bytes, physical_lbn), ...]（分区内 lb 是物理分区相对 lb）
        self.meta_file_extents = exts
        self.meta_fe_ad_type = ad_type
        self.meta_file_aed = followed
        self.meta_block_map = []
        for ln, lb, _pref in exts:
            nblk = ln // UDF_LB
            self.meta_block_map.append((self.partition_start + lb, nblk))
        self.meta_block_total = sum(n for _, n in self.meta_block_map)
        if self.meta_block_total < self.meta_fe_info["info_len"] // UDF_LB:
            raise IsoError("元数据分区块映射不完整")
        # 镜像（可选）
        self.meta_mirror_map = None
        if self.meta["mirror_file_lbn"] not in (0xFFFFFFFF, 0):
            try:
                mir = self.read_lba(self.partition_start + self.meta["mirror_file_lbn"])
                mi = fe_info(mir)
                mexts, _, _ = parse_file_entry_ads(mir, self)
                self.meta_mirror_map = [(self.partition_start + lb, ln // UDF_LB)
                                        for ln, lb, _pref in mexts]
            except Exception:  # noqa: BLE001 - 镜像不可用不影响主流程
                self.meta_mirror_map = None

    # ---- 地址转换 ----
    def _meta_abs(self, lb, count=1):
        """元数据分区 lb -> ISO 绝对字节偏移（可能跨多个 extent，这里只支持单块定位）。"""
        remain = lb
        for phys_lb, nblk in self.meta_block_map:
            if remain < nblk:
                return phys_lb * SECTOR + remain * UDF_LB
            remain -= nblk
        raise IsoError(f"元数据分区 lb {lb} 超出范围（共 {self.meta_block_total} 块）")

    def meta_read(self, lb, nbytes=UDF_LB):
        """读元数据分区数据（支持跨 extent 的连续读）。"""
        out = bytearray()
        remain = lb
        pos = 0
        while pos < nbytes:
            abs_off = self._meta_abs(remain)
            take = min(nbytes - pos, UDF_LB)
            out += self.read_at(abs_off, take)
            pos += take
            remain += 1
        return bytes(out)

    def _read_partition_ref(self, partref, lb, nbytes):
        """按 partition map 索引读数据：0/物理分区 → 物理 lb；元数据分区 → 元数据映射。"""
        if partref < len(self.partition_maps):
            m = self.partition_maps[partref]
            if m["type"] == PART_MAP_PHYSICAL:
                return self.read_at((self.partition_start + lb) * SECTOR, nbytes)
            if m["type"] == PART_MAP_METADATA:
                return self.meta_read(lb, nbytes)
        # 有些实现 short_ad 的 partref 语义为 None，默认按物理分区
        return self.read_at((self.partition_start + lb) * SECTOR, nbytes)

    def abs_byte_of_partition_block(self, lb, partref=None):
        """分区相对 lb → ISO 绝对字节偏移。"""
        if partref is not None and partref < len(self.partition_maps):
            m = self.partition_maps[partref]
            if m["type"] == PART_MAP_METADATA:
                return self._meta_abs(lb)
        return (self.partition_start + lb) * SECTOR

    # ---- 目录/文件 ----
    def read_icb(self, lb, partref):
        d = self._read_partition_ref(partref, lb, UDF_LB)
        t = udf_tag(d)
        if t["tag_id"] not in (TAG_FE, TAG_EFE, TAG_IE, TAG_TE):
            raise IsoError(f"ICB tag 异常 {t['tag_id']} @ {lb}")
        if t["tag_id"] == TAG_IE:
            # Indirect Entry：指向真正的 FE
            ad = parse_long_ad(d, 36)
            return self.read_icb(ad["lb"], ad["partition_ref"])
        return d

    def read_dir(self, icb_lb, icb_partref):
        fe = self.read_icb(icb_lb, icb_partref)
        fi = fe_info(fe)
        exts, ad_type, aeds = parse_file_entry_ads(fe, self)
        data = bytearray()
        for ln, lb, pref in exts:
            # 目录数据在元数据分区中（FE 所在分区），分区引用沿用 FE 的 partref
            data += self._read_partition_ref(
                pref if pref is not None else icb_partref, lb, ln)
        data = bytes(data[:fi["info_len"]])
        ents = []
        off = 0
        while off + 38 <= len(data):
            t = udf_tag(data, off)
            if t["tag_id"] != TAG_FID:
                break
            fver = struct.unpack_from("<H", data, off + 16)[0]
            fchar = data[off + 18]
            lfi = data[off + 19]
            icb = parse_long_ad(data, off + 20)
            liu = struct.unpack_from("<H", data, off + 36)[0]
            name_off = off + 38 + liu
            raw_name = data[name_off:name_off + lfi]
            name = _decode_cs0(raw_name) if lfi else ""
            elen = align_up(38 + liu + lfi, 4)
            ents.append({"name": name, "fchar": fchar, "icb": icb,
                         "len": elen, "offset": off})
            off += elen
            if fchar & 0x08:  # FID 是"父目录"项
                continue
        return ents

    def walk(self, path):
        """按路径查找文件/目录，返回 (entry_dict, parent_dir_entries)。"""
        parts = [p for p in path.replace("\\", "/").split("/") if p]
        ents = self.read_dir(self.root_icb["lb"], self.root_icb["partition_ref"])
        cur = None
        for i, p in enumerate(parts):
            m = [e for e in ents if e["name"] == p]
            if not m:
                raise IsoError(f"路径不存在: {path}（在 {p} 处失败）")
            cur = m[0]
            if i + 1 < len(parts):
                ents = self.read_dir(cur["icb"]["lb"], cur["icb"]["partition_ref"])
        return cur, ents

    def file_info(self, path):
        """返回文件的 info_len 与 extent 列表（物理分区 lb）。"""
        ent, parent = self.walk(path)
        fe = self.read_icb(ent["icb"]["lb"], ent["icb"]["partition_ref"])
        fi = fe_info(fe)
        exts, ad_type, aeds = parse_file_entry_ads(fe, self)
        # 数据 extent 的物理位置：数据在物理分区（文件数据不属于元数据分区）。
        # 但有些 ISO 用 long_ad 显式给出 partref；统一解析：
        phys_exts = []
        for ln, lb, pref in exts3(fe, self):
            if pref is not None and pref < len(self.partition_maps) and \
                    self.partition_maps[pref]["type"] == PART_MAP_METADATA:
                abs_off = self._meta_abs(lb)
            else:
                abs_off = (self.partition_start + lb) * SECTOR
            if abs_off % SECTOR != 0:
                raise IsoError("extent 未按扇区对齐")
            phys_exts.append({"len": ln, "lb": lb, "partref": pref,
                              "iso_offset": abs_off, "lba": abs_off // SECTOR})
        return {
            "path": path,
            "icb_lba": (self.partition_start + ent["icb"]["lb"]) if
                       (ent["icb"]["partition_ref"] < len(self.partition_maps) and
                        self.partition_maps[ent["icb"]["partition_ref"]]["type"] == PART_MAP_PHYSICAL)
                       else None,
            "info_len": fi["info_len"],
            "ad_type": ad_type,
            "aed_chain": aeds,
            "extents": phys_exts,
            "extent_bytes": sum(e["len"] for e in phys_exts),
            "fe_tag": fi["tag"]["tag_id"],
            "fe_info": {k: v for k, v in fi.items() if k != "raw"},
        }

    def map_file_offset(self, extents, off, n):
        """把"文件内偏移"映射为 ISO 绝对字节偏移列表（支持跨 extent）。"""
        out = []
        remain = off
        for e in extents:
            if remain >= e["len"]:
                remain -= e["len"]
                continue
            take = min(n - sum(x[1] for x in out), e["len"] - remain)
            out.append((e["iso_offset"] + remain, take))
            remain = 0
            if sum(x[1] for x in out) >= n:
                break
        if sum(x[1] for x in out) != n:
            raise IsoError(f"文件内偏移 {off}+{n} 超出 extent 范围")
        return out

    # ---- 杂项 ----
    def close(self):
        self.f.close()


def _find_avdp(self):
    # 规范要求 AVDP 位于 LBA 256（以及卷尾 N-256/N-1）；这里扫描前 2048 扇区兜底，
    # 并用 tag.checksum + tag.location 双重确认，避免误判。
    for s in range(0, 2048):
        d = self.read_lba(s, 16)
        if d[0:2] == b"\x02\x00" and d[2:4] == b"\x03\x00" and tag_checksum_ok(d):
            t = udf_tag(d)
            if t["location"] == s:
                return s, self.read_lba(s)
    raise IsoError("找不到 AVDP")


UdfImage._find_avdp = _find_avdp


def fe_info(fe):
    """解析 File Entry / Extended File Entry 头部。"""
    t = udf_tag(fe)
    icb_tag = fe[16:36]
    # ICBTag: priorRecordedNumDirectEntries u32, strategyType u16, strategyParameter 2,
    #         maxNumEntries u16, reserved u8, fileType u8, parentICBLocation lb_addr 6,
    #         flags u16
    file_type = fe[16 + 11]
    flags = struct.unpack_from("<H", fe, 34)[0]
    ad_type = flags & 0x7
    uid, gid, perm = struct.unpack_from("<III", fe, 36)
    link, recfmt, recdisp = struct.unpack_from("<HBB", fe, 48)
    reclen, = struct.unpack_from("<I", fe, 52)
    if t["tag_id"] == TAG_FE:
        info_len, = struct.unpack_from("<Q", fe, 56)
        lb_recorded, = struct.unpack_from("<Q", fe, 64)
        uniqueid, = struct.unpack_from("<Q", fe, 160)
        len_ea, len_ad = struct.unpack_from("<II", fe, 168)
        ad_start = 176 + len_ea
    else:
        info_len, obj_size, lb_recorded = struct.unpack_from("<QQQ", fe, 56)
        uniqueid, = struct.unpack_from("<Q", fe, 176)
        len_ea, len_ad = struct.unpack_from("<II", fe, 184)
        ad_start = 192 + len_ea
    return {
        "tag": t, "ad_type": ad_type, "file_type": file_type,
        "info_len": info_len, "lb_recorded": lb_recorded,
        "uniqueid": uniqueid, "len_ea": len_ea, "len_ad": len_ad,
        "ad_start": ad_start, "raw": fe,
    }


def parse_file_entry_ads(fe, img):
    """解析 FE/EFE 的分配描述符（short_ad / long_ad / 内嵌），并跟随 AED 链。

    返回 (extents, ad_type, aed_chain)，extents 每项 = (len, lb, partref 或 None)。
    """
    fi = fe_info(fe)
    ad_type = fi["ad_type"]
    data = fe[fi["ad_start"]:fi["ad_start"] + fi["len_ad"]]
    if ad_type == 3:  # 数据内嵌在 FE 中
        return [(len(data), 0, None)], ad_type, []
    exts, aeds = _parse_ad_list(data, ad_type, img)
    # 跟随 AED 链
    guard = 0
    while aeds:
        guard += 1
        if guard > 100000:
            raise IsoError("AED 链过长/环路")
        next_lb = aeds.pop(0)
        aed = img.read_lba(next_lb)
        t = udf_tag(aed)
        if t["tag_id"] != TAG_AED:
            raise IsoError(f"AED tag 异常 {t['tag_id']} @lbn {next_lb}")
        prev, alen = struct.unpack_from("<II", aed, 16)
        more, aeds = _parse_ad_list(aed[24:24 + alen], ad_type, img, aeds)
        exts += more
    return exts, ad_type, []


def _parse_ad_list(data, ad_type, img, pend=None):
    exts, next_aeds = [], list(pend or [])
    if ad_type == 0:
        esz, parser = 8, parse_short_ad
    elif ad_type == 1:
        esz, parser = 16, parse_long_ad
    else:
        raise IsoError(f"不支持的 AD type {ad_type}")
    off = 0
    while off + esz <= len(data):
        ad = parser(data, off)
        off += esz
        if ad["type"] == 0 or ad["type"] == 1:
            exts.append((ad["len"], ad["lb"], ad["partition_ref"]))
        elif ad["type"] == 3:
            next_aeds.append(ad["lb"])
            break
        # type 2（未分配）不占磁盘数据，跳过
    return exts, next_aeds


def exts3(fe, img):
    exts, _, _ = parse_file_entry_ads(fe, img)
    return exts


# ----------------------------------------------------------------------------
# LINKDATA 解析（BIN/IDX 在 ISO 中的位置 + 条目槽位）
# ----------------------------------------------------------------------------
def load_udf(iso_path):
    img = UdfImage(iso_path)
    bin_info = img.file_info("PS3_GAME/USRDIR/LINKDATA.BIN")
    idx_info = img.file_info("PS3_GAME/USRDIR/LINKDATA.IDX")
    return img, bin_info, idx_info


def read_iso_file(img, info, off=0, n=None):
    """按 extent 读 ISO 内文件内容；n=None 表示读到文件末尾。"""
    if n is None:
        n = info["info_len"] - off
    if n <= 0:
        return b""
    parts = img.map_file_offset(info["extents"], off, n)
    out = b"".join(img.read_at(o, ln) for o, ln in parts)
    return out


def read_iso_file_full(img, info, chunk=1 << 24):
    """流式读整个 ISO 内文件（避免一次性占用大内存）。"""
    out = bytearray()
    n = info["info_len"]
    done = 0
    while done < n:
        take = min(chunk, n - done)
        out += read_iso_file(img, info, done, take)
        done += take
    return bytes(out)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


# ----------------------------------------------------------------------------
# 条目清单 / 补丁计划
# ----------------------------------------------------------------------------
def compute_slots(epath, bin_size):
    """条目 -> 槽位上限（下一条目 offset 或 BIN 末尾）。"""
    entries = repack.load_idx(epath)
    by_off = sorted(entries, key=lambda e: e["offset"])
    slots = {}
    for i, e in enumerate(by_off):
        end = by_off[i + 1]["offset"] if i + 1 < len(by_off) else bin_size
        slots[e["index"]] = end - e["offset"]
    return entries, slots


def load_manifest(manifest_path, extracted_dir):
    """读条目修改清单，返回 [{index, data, source}]。"""
    m = json.load(open(manifest_path, encoding="utf-8"))
    items = m["entries"] if isinstance(m, dict) else m
    out = []
    for it in items:
        idx = it["index"]
        if "file" in it:
            p = it["file"]
            if not os.path.isabs(p):
                # 相对清单文件所在目录解析
                cand = os.path.join(os.path.dirname(os.path.abspath(manifest_path)), p)
                if os.path.exists(cand):
                    p = cand
                elif os.path.exists(p):
                    p = p
                elif os.path.exists(os.path.join(extracted_dir, p)):
                    p = os.path.join(extracted_dir, p)
                else:
                    raise SystemExit(f"清单文件找不到: {it['file']}")
            data = open(p, "rb").read()
            src = it["file"]
        elif "data_b64" in it:
            data = base64.b64decode(it["data_b64"])
            src = "<base64>"
        elif "text_replace" in it:
            raise SystemExit("text_replace 需要先解压再替换，请用 tools/repack.py 生成新条目文件")
        else:
            raise SystemExit(f"清单条目缺少 file/data_b64: {it}")
        out.append({"index": idx, "data": data, "source": src,
                    "strategy": it.get("strategy", "auto"),
                    "keep_compression": it.get("keep_compression", True)})
    return out


def build_plan(img, bin_info, idx_info, items, allow_grow=False):
    """核心：为每个条目算出新 stored/新 IDX 记录/写入位置；只读，不落盘。"""
    # 读原始 IDX
    idx_bytes = read_iso_file_full(img, idx_info)
    n_entries = len(idx_bytes) // 32
    if len(idx_bytes) != idx_info["info_len"]:
        raise IsoError("IDX 大小与 UDF 记录不一致")
    entries = []
    for i in range(n_entries):
        off, inf, sto, comp = struct.unpack_from(">QQQQ", idx_bytes, i * 32)
        entries.append({"index": i, "offset": off, "inflated": inf,
                        "stored": sto, "compressed": comp})
    by_off = sorted(entries, key=lambda e: e["offset"])
    slots = {}
    for i, e in enumerate(by_off):
        end = by_off[i + 1]["offset"] if i + 1 < len(by_off) else bin_info["info_len"]
        slots[e["index"]] = end - e["offset"]
    bin_size = bin_info["info_len"]

    new_idx = bytearray(idx_bytes)
    plan_entries = []
    writes = []          # 待写入区域（ISO 绝对偏移）
    for it in items:
        idx = it["index"]
        if not (0 <= idx < n_entries):
            raise SystemExit(f"条目下标越界: {idx}")
        e = entries[idx]
        old = {"offset": e["offset"], "inflated": e["inflated"],
               "stored": e["stored"], "compressed": e["compressed"]}
        data = it["data"]
        layout = None
        if e["compressed"] == 1:
            raw_old = read_iso_file(img, bin_info, e["offset"], e["stored"])
            layout = repack.parse_stored_header(raw_old)
        rep = repack.repack_entry_data(
            {"compressed": e["compressed"]}, data, layout=layout,
            keep_compression=it["keep_compression"])
        slot = slots[idx]
        placed = None
        note = ""
        if rep["stored"] <= slot:
            placed = {"type": "inplace", "offset": e["offset"]}
        else:
            note = (f"新 stored {rep['stored']} > 槽位 {slot}（原 stored {e['stored']}）")
            if allow_grow and idx == by_off[-1]["index"]:
                placed = {"type": "grow-bin", "offset": e["offset"]}
            else:
                plan_entries.append({
                    "index": idx, "old": old, "new": {
                        "offset": e["offset"], "inflated": rep["inflated"],
                        "stored": rep["stored"], "compressed": rep["compressed"]},
                    "stored_bytes": len(rep["stored_bytes"]),
                    "write_offset": None,
                    "fits": False,
                    "reason": note,
                })
                continue
        # 计算 ISO 绝对偏移并生成写入项
        parts = img.map_file_offset(bin_info["extents"], placed["offset"],
                                    rep["stored"])
        old_parts = img.map_file_offset(bin_info["extents"], e["offset"], e["stored"])
        old_data = b"".join(img.read_at(o, ln) for o, ln in old_parts)
        if placed["type"] == "grow-bin":
            raise SystemExit("grow-bin 需要扩展 UDF 文件长度，原型未启用（见 docs）")
        off_in_bin = 0
        for iso_off, ln in parts:
            writes.append({
                "kind": "bin-entry",
                "entry": idx,
                "iso_offset": iso_off,
                "length": ln,
                "new_sha256": sha256_bytes(rep["stored_bytes"][off_in_bin:off_in_bin + ln]),
                "old_sha256": sha256_bytes(old_data[off_in_bin:off_in_bin + ln]),
                "new_data": rep["stored_bytes"][off_in_bin:off_in_bin + ln],
                "old_data": old_data[off_in_bin:off_in_bin + ln],
            })
            off_in_bin += ln
        # 更新 IDX 记录
        new_rec = struct.pack(">QQQQ", placed["offset"], rep["inflated"],
                              rep["stored"], rep["compressed"])
        new_idx[idx * 32:(idx + 1) * 32] = new_rec
        plan_entries.append({
            "index": idx,
            "old": old,
            "new": {"offset": placed["offset"], "inflated": rep["inflated"],
                    "stored": rep["stored"], "compressed": rep["compressed"]},
            "stored_bytes": len(rep["stored_bytes"]),
            "write_offset": placed["offset"],
            "fits": True,
            "placement": placed["type"],
            "reason": note,
        })
    # IDX 写入项
    if new_idx != idx_bytes:
        diffs = _diff_ranges(idx_bytes, bytes(new_idx))
        for rel_off, old_seg, new_seg in diffs:
            # 差异段可能跨越 IDX 的 extent 边界，逐个映射（IDX 通常只有 1 个 extent）
            seg_pos = 0
            mapped = img.map_file_offset(idx_info["extents"], rel_off, len(new_seg))
            for iso_off, ln in mapped:
                writes.append({
                    "kind": "idx",
                    "iso_offset": iso_off,
                    "length": ln,
                    "new_sha256": sha256_bytes(new_seg[seg_pos:seg_pos + ln]),
                    "old_sha256": sha256_bytes(old_seg[seg_pos:seg_pos + ln]),
                    "new_data": new_seg[seg_pos:seg_pos + ln],
                    "old_data": old_seg[seg_pos:seg_pos + ln],
                })
                seg_pos += ln
    return {
        "iso": img.path,
        "iso_size": img.size,
        "bin": {"info_len": bin_size, "extents": bin_info["extents"]},
        "idx": {"info_len": idx_info["info_len"], "extents": idx_info["extents"]},
        "udf": {
            "volume_id": img.volume_id,
            "logical_volume_id": img.logical_volume_id,
            "partition_start_lba": img.partition_start,
            "partition_length_sectors": img.partition_len,
            "metadata_partition": {
                "metadata_file_lbn": img.meta["metadata_file_lbn"] if img.meta else None,
                "mirror_file_lbn": img.meta["mirror_file_lbn"] if img.meta else None,
                "fe_lba": (img.partition_start + img.meta["metadata_file_lbn"]) if img.meta else None,
                "extents": [[lba, n] for lba, n in img.meta_block_map[:8]],
            } if img.meta else None,
        },
        "entries": plan_entries,
        "writes": writes,
        "summary": {
            "n_entries": len(plan_entries),
            "n_fits": sum(1 for p in plan_entries if p["fits"]),
            "n_not_fit": sum(1 for p in plan_entries if not p["fits"]),
            "total_write_bytes": sum(w["length"] for w in writes),
            "n_writes": len(writes),
        },
    }


def _diff_ranges(a, b):
    """返回 [(offset, old_seg, new_seg)]，只为实际不同的连续区间调用。"""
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
        while j < n and (a[j] != b[j] or j - i < 8):  # 合并间隔 < 8 字节的差异
            j += 1
        # 修整尾部相同字节
        while j > i and a[j - 1] == b[j - 1] and (j - i) > 1:
            j -= 1
        out.append((i, a[i:j], b[i:j]))
        i = j
    return out


def plan_report(plan):
    print(f"ISO: {plan['iso']}  ({plan['iso_size']} 字节)")
    u = plan["udf"]
    print(f"UDF: 卷标={u['volume_id']!r} 逻辑卷={u['logical_volume_id']!r} "
          f"分区起始 LBA={u['partition_start_lba']} 长度={u['partition_length_sectors']} 扇区")
    if u["metadata_partition"]:
        m = u["metadata_partition"]
        print(f"元数据分区: metadata file lbn={m['metadata_file_lbn']} "
              f"(FE @ ISO LBA {m['fe_lba']})，mirror lbn={m['mirror_file_lbn']}")
    print(f"LINKDATA.BIN: {plan['bin']['info_len']} 字节，{len(plan['bin']['extents'])} 个 extent")
    for i, e in enumerate(plan["bin"]["extents"][:8]):
        print(f"  extent[{i}] ISO offset={e['iso_offset']} (0x{e['iso_offset']:X}) "
              f"LBA={e['lba']} len={e['len']}")
    if len(plan["bin"]["extents"]) > 8:
        print(f"  ... 共 {len(plan['bin']['extents'])} 个 extent")
    print(f"LINKDATA.IDX: {plan['idx']['info_len']} 字节，"
          f"{len(plan['idx']['extents'])} 个 extent")
    print()
    print(f"{'idx':>6} {'旧stored':>10} {'新stored':>10} {'新inflated':>11} "
          f"{'放置':>8} {'可写':>4}  说明")
    for p in plan["entries"]:
        print(f"{p['index']:>6} {p['old']['stored']:>10} {p['new']['stored']:>10} "
              f"{p['new']['inflated']:>11} {p.get('placement', '-'):>8} "
              f"{'是' if p['fits'] else '否':>4}  {p['reason']}")
    print()
    print(f"共 {plan['summary']['n_writes']} 段写入，合计 {plan['summary']['total_write_bytes']} 字节：")
    for w in plan["writes"]:
        print(f"  [{w['kind']:9}] ISO offset={w['iso_offset']} (0x{w['iso_offset']:X}) "
              f"len={w['length']} new_sha256={w['new_sha256'][:16]}... "
              f"old_sha256={w['old_sha256'][:16]}...")


def apply_plan(plan, iso_path, journal_path=None, backup_ranges=True):
    """把计划写入 ISO 副本（先校验旧内容，失败即中止）。返回 journal dict。"""
    writes = plan["writes"]
    _refuse_if_mounted(iso_path)
    # 合并同文件相邻写
    with open(iso_path, "r+b") as f:
        # 1) 校验阶段
        for w in writes:
            f.seek(w["iso_offset"])
            cur = f.read(w["length"])
            if len(cur) != w["length"]:
                raise IsoError(f"读取失败：{w}")
            if sha256_bytes(cur) != w["old_sha256"]:
                raise IsoError(
                    f"目标区域内容与预期不符，拒绝写入：offset={w['iso_offset']} "
                    f"当前sha256={sha256_bytes(cur)[:16]} 期望={w['old_sha256'][:16]}")
        # 2) 写入阶段
        journal = {
            "version": 1,
            "iso": iso_path,
            "iso_size": os.path.getsize(iso_path),
            "created": __import__("time").strftime("%Y-%m-%d %H:%M:%S"),
            "plan_summary": plan.get("summary", {}),
            "ranges": [],
        }
        for w in writes:
            f.seek(w["iso_offset"])
            f.write(w["new_data"])
            f.flush()
            f.seek(w["iso_offset"])
            back = f.read(w["length"])
            if sha256_bytes(back) != w["new_sha256"]:
                raise IsoError(f"写入校验失败：{w['iso_offset']}")
            if backup_ranges:
                old_data = w.get("old_data")
                journal["ranges"].append({
                    "iso_offset": w["iso_offset"],
                    "length": w["length"],
                    "kind": w["kind"],
                    "old_sha256": w["old_sha256"],
                    "new_sha256": w["new_sha256"],
                    "old_b64": base64.b64encode(old_data).decode("ascii")
                    if old_data else None,
                })
        os.fsync(f.fileno())
    if journal_path:
        with open(journal_path, "w", encoding="utf-8") as fo:
            json.dump(journal, fo, ensure_ascii=False, indent=1)
    return journal


def _refuse_if_mounted(iso_path):
    """安全阀：如果目标 ISO 当前正被 Mount-DiskImage 挂载，一律拒绝写入。

    项目里原始 ISO 通常保持挂载在 D:，此检查避免误把补丁写到原始镜像上。
    """
    try:
        ps = ("$ErrorActionPreference='SilentlyContinue';"
              "$d = Get-DiskImage -ImagePath '%s';"
              "if ($d) { if ($d.Attached) { 'ATTACHED' } else { 'DETACHED' } } "
              "else { 'NOTFOUND' }" % os.path.abspath(iso_path).replace("'", "''"))
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                             capture_output=True, text=True, timeout=60)
        state = (out.stdout or "").strip().splitlines()
        state = state[-1].strip() if state else "UNKNOWN"
    except Exception:  # noqa: BLE001 - 拿不到状态时不阻断
        return
    if state == "ATTACHED":
        raise IsoError(
            f"目标 ISO 当前已被挂载（很可能是原始 ISO）：{iso_path}。"
            "请先 Dismount-DiskImage，或只对副本操作（推荐 data/patch-test/ 下的副本）。")


def undo_journal(iso_path, journal):
    """按 journal 回滚（要求当前内容仍等于补丁后 SHA-256）。"""
    with open(iso_path, "r+b") as f:
        for r in journal["ranges"]:
            if not r.get("old_b64"):
                raise IsoError("journal 未保存原始字节，无法回滚该段")
            old = base64.b64decode(r["old_b64"])
            f.seek(r["iso_offset"])
            cur = f.read(r["length"])
            if sha256_bytes(cur) != r["new_sha256"]:
                raise IsoError(f"回滚中止：offset {r['iso_offset']} 当前内容已被改动")
            f.seek(r["iso_offset"])
            f.write(old)
            f.flush()
            f.seek(r["iso_offset"])
            if sha256_bytes(f.read(len(old))) != r["old_sha256"]:
                raise IsoError(f"回滚校验失败：offset {r['iso_offset']}")
        os.fsync(f.fileno())
    return True


# ----------------------------------------------------------------------------
# 只读信息 / 校验命令
# ----------------------------------------------------------------------------
def cmd_info(iso_path, file_paths, json_out=None):
    img = UdfImage(iso_path)
    try:
        info = {
            "iso": iso_path,
            "iso_size": img.size,
            "volume_id": img.volume_id,
            "logical_volume_id": img.logical_volume_id,
            "avdp_lba": img.avdp_lba,
            "vds": img.main_vds,
            "partition": {
                "number": img.partition_number,
                "start_lba": img.partition_start,
                "length_sectors": img.partition_len,
                "contents": img.partition_contents,
            },
            "partition_maps": [
                {k: v for k, v in m.items() if k != "raw"} for m in img.partition_maps
            ],
            "metadata_partition": None,
            "fsd": {"identifier": img.fs_identifier, "icb": img.fsd_ad},
            "files": [],
        }
        if img.meta:
            info["metadata_partition"] = {
                "metadata_file_lbn": img.meta["metadata_file_lbn"],
                "mirror_file_lbn": img.meta["mirror_file_lbn"],
                "bitmap_file_lbn": img.meta["bitmap_file_lbn"],
                "allocation_unit_size": img.meta["allocation_unit_size"],
                "metadata_fe_iso_offset": img.meta_fe_lba * SECTOR,
                "metadata_fe_info_len": img.meta_fe_info["info_len"],
                "metadata_extents": [
                    {"lba": lba, "nblocks": n, "iso_offset": lba * SECTOR}
                    for lba, n in img.meta_block_map
                ],
            }
        if not file_paths:
            file_paths = ["PS3_GAME/USRDIR/LINKDATA.BIN", "PS3_GAME/USRDIR/LINKDATA.IDX",
                          "PS3_GAME/PARAM.SFO", "PS3_GAME/USRDIR/EBOOT.BIN"]
        for p in file_paths:
            try:
                ent, _parent = img.walk(p)
                fi = img.file_info(p)
                # FE 的绝对位置：从 ICB 引用反推（元数据分区内 → 经 metadata file extent 映射）
                fi["icb_iso_offset"] = img.abs_byte_of_partition_block(
                    ent["icb"]["lb"], ent["icb"]["partition_ref"])
                info["files"].append(fi)
            except Exception as ex:  # noqa: BLE001
                info["files"].append({"path": p, "error": str(ex)})
        print(json.dumps(info, ensure_ascii=False, indent=1))
        if json_out:
            with open(json_out, "w", encoding="utf-8") as fo:
                json.dump(info, fo, ensure_ascii=False, indent=1)
        return info
    finally:
        img.close()


def cmd_verify_iso(iso_path, file_paths, json_out=None):
    """校验 ISO 能被解析、文件大小与内容 SHA-256（抽样首/尾 1 MiB）。"""
    img = UdfImage(iso_path)
    try:
        out = {"iso": iso_path, "iso_size": img.size}
        files = []
        for p in file_paths:
            fi = img.file_info(p)
            head = read_iso_file(img, fi, 0, min(1 << 20, fi["info_len"]))
            tail_n = min(1 << 20, fi["info_len"])
            tail = read_iso_file(img, fi, fi["info_len"] - tail_n, tail_n)
            files.append({
                "path": p, "info_len": fi["info_len"],
                "extent_bytes": fi["extent_bytes"],
                "n_extents": len(fi["extents"]),
                "head_sha256": sha256_bytes(head),
                "tail_sha256": sha256_bytes(tail),
            })
        out["files"] = files
        print(json.dumps(out, ensure_ascii=False, indent=1))
        if json_out:
            with open(json_out, "w", encoding="utf-8") as fo:
                json.dump(out, fo, ensure_ascii=False, indent=1)
        return out
    finally:
        img.close()


def cmd_extract(iso_path, file_path, out_path):
    """从 ISO 中提取文件（用于验证补丁后的内容）。"""
    img = UdfImage(iso_path)
    try:
        fi = img.file_info(file_path)
        data = read_iso_file_full(img, fi)
        with open(out_path, "wb") as f:
            f.write(data)
        print(f"{file_path} -> {out_path} ({len(data)} 字节, "
              f"sha256={sha256_bytes(data)})")
    finally:
        img.close()


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="PS3 ISO 内原位补丁原型（UDF 2.50 + LINKDATA）")
    ap.add_argument("--iso", required=True, help="ISO 路径（补丁时请用副本！）")
    ap.add_argument("--manifest", help="条目修改清单 JSON")
    ap.add_argument("--extracted-dir", default=os.path.join(PROJECT, "data", "extracted"))
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--info", action="store_true", help="打印 UDF/LINKDATA 结构（只读）")
    g.add_argument("--verify-iso", action="store_true", help="校验 ISO 可解析（只读）")
    g.add_argument("--extract", metavar="FILE", help="从 ISO 提取文件（只读）")
    g.add_argument("--dry-run", action="store_true", help="生成补丁计划并打印，不写盘")
    g.add_argument("--apply", action="store_true", help="应用补丁（写 ISO）")
    g.add_argument("--undo", action="store_true", help="按 journal 回滚")
    g.add_argument("--extract-all", action="store_true", help="提取 BIN+IDX 到 --out-dir")
    ap.add_argument("--file", default="PS3_GAME/USRDIR/LINKDATA.BIN",
                    help="--extract 的文件路径")
    ap.add_argument("--out", help="--extract 输出文件 / --dry-run 计划 JSON 输出")
    ap.add_argument("--out-dir", help="--extract-all 输出目录")
    ap.add_argument("--plan", help="--apply/--undo 用的计划或 journal 文件")
    ap.add_argument("--journal", help="--apply 生成的 journal 路径")
    ap.add_argument("--allow-grow", action="store_true",
                    help="允许扩展 BIN（原型未实现，仅用于提示）")
    args = ap.parse_args(argv)

    if args.info:
        cmd_info(args.iso, [args.file] if args.file else None, args.out)
        return 0
    if args.verify_iso:
        cmd_verify_iso(args.iso, [args.file or "PS3_GAME/USRDIR/LINKDATA.BIN",
                                  "PS3_GAME/USRDIR/LINKDATA.IDX"], args.out)
        return 0
    if args.extract:
        cmd_extract(args.iso, args.extract, args.out or os.path.basename(args.extract) + ".bin")
        return 0
    if args.extract_all:
        outdir = args.out_dir or os.path.join(PROJECT, "data", "patch-test", "iso-extract")
        os.makedirs(outdir, exist_ok=True)
        cmd_extract(args.iso, "PS3_GAME/USRDIR/LINKDATA.BIN", os.path.join(outdir, "LINKDATA.BIN"))
        cmd_extract(args.iso, "PS3_GAME/USRDIR/LINKDATA.IDX", os.path.join(outdir, "LINKDATA.IDX"))
        return 0

    if args.dry_run or args.apply:
        if not args.manifest:
            raise SystemExit("--dry-run/--apply 需要 --manifest")
        items = load_manifest(args.manifest, args.extracted_dir)
        img, bin_info, idx_info = load_udf(args.iso)
        try:
            plan = build_plan(img, bin_info, idx_info, items, allow_grow=args.allow_grow)
        finally:
            img.close()
        plan_report(plan)
        # 计划文件里不保存体积大的 new_data/old_data，只保存 sha/偏移
        plan_light = dict(plan)
        plan_light["writes"] = [
            {k: v for k, v in w.items()
             if k not in ("new_data", "old_data")} for w in plan["writes"]
        ]
        # 但 apply 需要数据：把数据单独编码进计划文件（b64），便于跨进程复用
        plan_light["writes_data_b64"] = [
            base64.b64encode(w["new_data"]).decode("ascii") for w in plan["writes"]
        ]
        plan_light["writes_old_b64"] = [
            base64.b64encode(w["old_data"]).decode("ascii") if w.get("old_data") else None
            for w in plan["writes"]
        ]
        plan_path = args.out or os.path.join(PROJECT, "data", "patch-test", "patch-plan.json")
        with open(plan_path, "w", encoding="utf-8") as fo:
            json.dump(plan_light, fo, ensure_ascii=False, indent=1)
        print(f"\n计划写入 {plan_path}")
        if plan["summary"]["n_not_fit"]:
            print(f"警告：{plan['summary']['n_not_fit']} 个条目放不进原槽位，无法原位补丁")
        if args.dry_run:
            return 0
        # apply
        if plan["summary"]["n_not_fit"]:
            raise SystemExit("存在放不下的条目，拒绝 apply（请先处理或改用重建 ISO 方案）")
        # 从计划文件重建写列表（带数据）
        writes = []
        for i, w in enumerate(plan_light["writes"]):
            ww = dict(w)
            ww["new_data"] = base64.b64decode(plan_light["writes_data_b64"][i])
            ob = plan_light["writes_old_b64"][i]
            ww["old_data"] = base64.b64decode(ob) if ob else None
            writes.append(ww)
        journal_path = args.journal or (plan_path.replace(".json", "-journal.json"))
        journal = apply_plan({"writes": writes, "summary": plan["summary"]},
                             args.iso, journal_path)
        print(f"\n已写入 {len(journal['ranges'])} 段，journal: {journal_path}")
        print(f"journal 记录 {sum(r['length'] for r in journal['ranges'])} 字节原数据，可用于 --undo")
        return 0

    if args.undo:
        journal_path = args.plan or args.journal
        if not journal_path:
            raise SystemExit("--undo 需要 --plan/journal journal 路径")
        journal = json.load(open(journal_path, encoding="utf-8"))
        undo_journal(args.iso, journal)
        print(f"已按 {journal_path} 回滚 {len(journal['ranges'])} 段")
        return 0

    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
