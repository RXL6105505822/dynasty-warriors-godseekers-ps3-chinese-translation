# 02 LINKDATA 格式规范（已完全验证）

本文记录《真·三国无双 英杰传》PS3 版 `LINKDATA.IDX` / `LINKDATA.BIN` 的容器与压缩格式。所有结论均已用 `tools/ktgl.py` 在全部 23,745 条条目上验证。

参考引擎：Koei Tecmo **Soft Engine / KTGL**（与 `Cethleann` 项目同源）。PS3 版与 Cethleann 面向的 PS4/PC 版在索引布局上不同，但压缩方式同属"分块 zlib"。

## 1. LINKDATA.IDX

- 大小 759,840 B = **23,745 条 × 32 B**（整除，无文件头）。
- 每条 **32 字节，大端（PowerPC BE）**：

| 偏移 | 类型 | 含义 |
| --- | --- | --- |
| 0x00 | u64 BE | 在 `LINKDATA.BIN` 中的偏移 |
| 0x08 | u64 BE | 解压后大小（inflated size） |
| 0x10 | u64 BE | 存储大小（stored size，压缩后大小） |
| 0x18 | u64 BE | 压缩标志：`0`=原样存储，`1`=分块 zlib 压缩 |

验证结果：
- 所有条目按 offset 排序后**无重叠**；相邻条目之间存在 0x18/0x80/0xF4 等对齐空隙（共 6,704 处），全部属于对齐/保留区；
- 最后一个条目的 `offset+stored` 恰好等于 BIN 文件大小 `0x1A8652900`（完全闭合）；
- 压缩标志分布：`compressed=1` 12,462 条（非空），`compressed=0` 9,241 条，空条目 2,042 条；
- 解压后总大小 `0x285B98035`（约 10.8 GB）。
- 条目 #13–#17 等存在 `inflated=0, stored=0` 的空条目，其 offset 指向下一个非空条目位置。

## 2. 压缩条目格式（compressed=1）

```
偏移 0x00  u32 BE  chunk_size          // 每块解压后大小（0x10000/0x20000/0x40000/0x80000/0x100000）
偏移 0x04  u32 BE  chunk_count         // 块数
偏移 0x08  u32 BE  total_inflated      // 整条解压后大小
偏移 0x0C  u32 BE  stored_size[chunk_count]  // 每块在文件中的存储大小
...
对齐到 0x80 之后为块数据区：
  每块:
    若 stored_size[i] == min(chunk_size, total - i*chunk_size)：
        直接存放的原始数据（未压缩）
    否则:
        u32 BE  zlib_len
        zlib 流（zlib_len 字节）
    块与块之间按 0x80 向上对齐
```

要点：
- 头部+表之后的数据区起点 = `align_up(12 + 4*chunk_count, 0x80)`（**不是固定 0x80**；块数多时会 >0x80，这一点是解压 394 个大条目最初失败的原因）。
- 分块大小和块数由压缩器决定，不同条目不同（早期大文件用 0x100000 块大小、33 块等）。
- `zlib` 流为标准 zlib（deflate），Python `zlib.decompress` 可直接解。
- 验证：**12,462 条压缩条目全部解压成功，解压后长度与 IDX 的 inflated 字段全部一致（0 失败）**。

## 3. 条目内部的二级结构（重要）

解压后的条目本身可能是多种资源，已确认的类型：

| 类型 | 特征 | 说明 |
| --- | --- | --- |
| `G1TG0060` | 文件头魔数 | G1T 纹理（3,185 条） |
| `G1M_` / `G1MF` / `G1MM` | 含 ASCII 名称 | 3D 模型（约 5,000+ 条，含 1.34MB 模型文件） |
| `MDLK0001` | 魔数 | 模型集合 |
| `KSHL` | 魔数 | 音效/声音 bank |
| `LX\x00\x13` | 文本块 | **剧情/说明文本**，UTF-8 + ruby 标记 |
| `u32 count + {u32 offset,u32 size}×count` | 容器头 | 子文件容器（如条目 #0 含 23 个 LX 块；#21368 含 27 个 LX 块） |
| `u32=1` + `0x0C` 头 + 偏移表 | 消息表 | 系统/UI 消息（条目 #1） |

**文本可能被内层 zlib 再次压缩**：例如条目 #22000（1,292 B）内部偏移 0x90 有 zlib 流（`78 DA`），解压得到 3,170 B 的 LX 文本块。因此文本提取必须"解压外层 → 扫描内层 zlib → 再解析 LX"。

另有大量 `compressed=0` 的原样条目（纹理、模型、视频等）。`EBOOT.BIN` 为 PS3 SELF，不属于 LINKDATA。

## 3.1 文本表格式：XL19（"LX" 表）

文本全部存放于 **XL19 本地化文本表**（Cethleann 项目 `Cethleann/Tables/XL19.cs` 有对应实现），PS3 版为大端。一个 XL 块：

```
偏移  类型      字段            说明
0x00  u16 BE    magic           0x4C58（字节 "LX"）
0x02  u16 BE    version         0x0013
0x04  u16 BE    file_size       块字节数；>64KB 时被截断为低16位（#1 sub5 实际 725,051，字段仅 0x103B），
                                实际大小以容器表/enclosing size 为准
0x06  u16 BE    types_len       types 数组字节数（1 个 type = 1 字节）
0x08  u16 BE    sets            行数
0x0A  s16 BE    width           每行字节宽度
0x0C  u16 BE    unknown         实测 0
0x0E  u16 BE    table_offset    行表与字符串指针的基准地址（通常 = align4(0x10+types_len)）
0x10  u8[types_len] types       XLType 数组（见下）
      ... 对齐到 4 字节
table_offset  行表 sets × width 字节
              每行按 types 顺序连续编码
table_offset + 指针值           NUL 结尾的 UTF-8 字符串
```

XLType 字节（`Cethleann.Structure.Table.XLType`）：`0x00`=StringPointer(u32 BE 相对偏移)、`0x01`=Int32、`0x02`=Int16、`0x03`=Int8、`0x04`=UInt32、`0x05`=UInt16、`0x06`=UInt8、`0x07`=Single、`0xFF`=NOP（不占字节）。

实例（条目 #21268 解压后 3,080 B）：types=[Int32, StringPointer]、sets=256、width=8、table_offset=0x14；行 `(0x0D47, 0x800)` 表示 id=0xD47、字符串在 `0x14+0x800=0x814`。空行用 `0xFFFFFFFF` 指针。

文本内控制码（UTF-8 字符串内部，0x1B = ESC）：

| 字节序列 | 含义 | 处理建议 |
| --- | --- | --- |
| `1B 43 31`..`1B 43 35` | 颜色/强调开始（C1–C5） | 保留或丢弃均可（丢弃只损失颜色） |
| `1B 52` | 格式复位（R） | 与颜色成对，需配对处理 |
| `1B 46 30` / `1B 46 31` / `1B 46 32` | 注音 ruby：F0=汉字正文、F1=假名读音、F2=后续正文 | 中文化时建议去掉 F1 读音，只保留正文 |
| `1B 50 4D` / `1B 50 4C` | 按钮图标：PM/PL + 后续文字（如"戻る"/"決定"） | 可保留图标码，翻译其后文字 |
| `1B 41 30` | 武将/势力名标签（A0） | 保留 |
| `%s` `%d` 等 | 格式化占位符 | **必须原样保留** |
| `0A` | 换行 | 控制换行位置 |

注意：XL 表也用于**非文本**数据（纯整数行），如条目 #0 的 23 个 LX 块；只有含 StringPointer 且有日文的表才是文本。

补丁时需同步修改的字段（详见 `05-patch-plan.md`）：
1. 行表中的 StringPointer 值；2. 块内字符串区与块总大小；3. 外层容器的 `{offset,size}` 表（若有）；4. wrapper 的 payload 长度字段；5. 内层 chunked-zlib 的块表/总长；6. `LINKDATA.IDX` 条目的 inflated/stored/offset（若大小变化并需要重定位）。

## 4. 工具

`tools/ktgl.py`：

```python
import ktgl
ents = ktgl.load_entries()          # 23,745 条 Entry(index, offset, inflated, stored, compressed)
with open(ktgl.BIN, "rb") as f:
    data = ktgl.read_entry(f, ents[21368])   # 解压后的字节
```

- 自动处理 0x80 对齐、分块 zlib、原样块。
- `tools/extract_all.py` 将全部条目解包到 `data/extracted/NNNNN.bin` 并生成 `manifest.json`（含 SHA1）。
- `tools/repack.py`（patch-architect 负责）实现逆过程：把修改后的条目重新压缩为相同格式并校验解压一致。

## 5. 待补充/未解

- 分块 zlib 之外是否存在其它压缩方式（PS3 版目前未见；全部 12,462 条均为该格式）。
- LX 块内部布局表（文本排版/坐标/颜色）的完整字段含义；翻译时只需保持文本字节长度可调、同步更新偏移与块大小。
- 条目编号与游戏资源的映射关系（如哪一段索引是剧情、哪一段是模型）——`docs/03-text-inventory.md` 给出已知结论。
