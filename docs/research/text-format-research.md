# 《真·三国无双：英杰传》PS3 日版 文本容器格式调研

> 目标：搞清 KTGL / Soft Engine 的文本容器（LINKDATA → DataTable → "LX" 表 / 内层 chunked-zlib），
> 特别是剧情文本的注音控制码（ESC `F0/F1/F2`）、消息表头结构；
> 给出可复现解析器 `tools/parse_text_container.py`；
> 并记录现成可复用工具、官方中文版/民间汉化情况。
>
> 证据来源：对 `D:\PS3_GAME\USRDIR\LINKDATA.BIN`（7.12 GB）解压出的 12,462 个非空条目的全量扫描
> （`data/extracted/`），以及 Cethleann、GokonSoftworks、TitanUnpacker 等公开研究/工具源码。
> 所有结论都附了可复现命令与 hexdump 证据。

---

## 0. 结论速览（TL;DR）

1. **文本全部在 "LX" 块（Cethleann 称之为 XL / XL19，版本 0x13）里**，块可以出现在三层位置：
   - 直接是 LINKDATA 条目负载（少见）；
   - 在 **DataTable**（`u32 count + count×{u32 offset,u32 size}`）子项里；
   - 在 DataTable 子项 = **内层 chunked-zlib 压缩流**里（解压后是 LX 块）。
2. **LX 块头 16 字节大端**：`magic("LX") u16=0x4C58 / version u16=0x0013 / block_size u16 / types u16 / sets u16 / width u16 / table_offset u16 / data_offset u16`，
   后接 `types` 个列类型字节（0x00=字符串指针、0x01=Int32 …），`0xFF` 补齐 4 字节；
   再后是 `sets × width` 的行数组；字符串区在行数组后，**字符串偏移 = 相对 `data_offset` 的 u32**。
   - `block_size` 是 **u16**，>64 KiB 的块会被截断（#1 第 5 张表实际 725,051 B，字段只有低 16 位 `0x103B`），
     补丁时**以父容器记录的 size 为准**。
3. **注音标记是 3 字节 ESC 序列，不是裸 F0**：
   `1B 46 30` = ESC 'F' '0'（汉字基词）→ `1B 46 31` = ESC 'F' '1'（假名读音）→ `1B 46 32` = ESC 'F' '2'（恢复后续正文）。
   全游戏只有 #4 / #21368 / #22370 三个条目含该标记：157 行、248 组，全部严格 `F0→F1→F2`。
4. **表结构是"行数组 + 变长字符串池 + 字符串偏移表"**（不是定长槽位），所以**翻译改变字符串长度是安全的**，
   重算偏移即可（详见 §10 回写清单）。
5. 编码：**UTF-8 绝对主导**；仅两个遗留条目（#17336、#17636，共 298 行战斗任务提示）是 **Shift-JIS(cp932)**，
   解析器做了自动回退。全文没有 UTF-16/BOM。
6. 全量文本规模（解析器 `--all --stats` 实测）：**630 个含日文条目 / 1,023 张文本表 / 45,866 条非空日文行 /
   去重后 26,501 行 / 577,429 字符**。分类明细见 §8。
7. 官方有 **PS4/PS3/PSV 繁体中文版**（2016 冬），英文版为 PS4/PSV 的 *Dynasty Warriors: Godseekers*；
   **未发现 PS3 日版的民间汉化/文本 DUMP**。官方中文 PS3 版与日版同引擎同 LINKDATA 结构，
   是最有价值的译文/术语来源（详见 §12）。
8. 现成可复用实现：**Cethleann**（KTGL/Soft Engine 研究库，已停止维护）里有 XL19 解析、XL 头结构、列类型枚举、
   chunked-zlib/StreamCompression 实现；**GokonSoftworks** 是 Omega Force 游戏 mod 工具，其"追加 payload + 改 IDX"的
   mod 方案可直接借鉴到本作 PS3 的重新打包（详见 §11）。

---

## 1. 数据链路总览

```
LINKDATA.IDX (23,745 × 32B BE)
   {u64 offset, u64 inflated, u64 stored, u64 compressed}   ← tools/ktgl.py 已实现
        │  compressed=1: u32 chunk_size, u32 chunk_count, u32 total,
        │                 u32 stored[n], 0x80 对齐, 每块 u32 len + zlib
        ▼
LINKDATA.BIN 中某条目  (解压后的 payload)
        │
        ├─(A) 直接是 LX 块                      例：#2（二进制表）、#1 的下一层
        ├─(B) DataTable                         例：#21368、#22370、#4、#16732
        │       u32 count; count × {u32 offset, u32 size}; 子项紧跟表后
        │       └─ 子项可能是 LX / 嵌套 DataTable / 内层 chunked-zlib
        └─(C) DataTable → 内层 chunked-zlib → LX  例：#21268、#22000、#3、534 个战斗台词条目
```

PS3 全是大端；`#1` 的嵌套是 `DataTable(1) → DataTable(6) → 6 张 LX 表`（见 §3 证据）。

---

## 2. LINKDATA 外层（已有结论，略）

`tools/ktgl.py`：IDX 为 23,745 条 32 字节大端 `{u64 offset, u64 inflated, u64 stored, u64 compressed}`；
`compressed=1` 为分块 zlib（BE 头 `u32 chunk_size, u32 chunk_count, u32 total, u32 stored[n]`，0x80 对齐后每块
`u32 len + zlib`）。全部非空条目可解压，共 12,462 个非空条目、10.83 GB。

---

## 3. DataTable（偏移表容器）

```
u32 count
count × { u32 offset   ; 相对本 DataTable 起点的绝对偏移
          u32 size }   ; 子项长度（不含对齐填充）
子项数据，按 offset 升序，允许 1~3 字节零填充使其 4 字节对齐
```

实测证据：

```
#21368（剧情旁白，27 段）：
000000  00 00 00 1B | 00 00 00 DC 00 00 04 BC | 00 00 05 98 00 00 05 43 | ...
         count=27    子项0: off=0xDC size=0x4BC  子项1: off=0x598 size=0x543
0xDC = 4 + 27×8 = 表尾，即首个 LX 块紧跟在表后。子项 size 与 LX 头 block_size 字段一致。
```

```
#4（50 个 LX 空槽 + 3 个剧情场景）：
000000  00 00 00 32 | 00 00 01 94 00 00 00 27 | 00 00 01 BC 00 00 00 27 | ...
         count=50    子项0: off=0x194 size=0x27(39) 子项1: off=0x1BC size=0x27
子项0 结束于 0x194+0x27=0x1BB，子项1 从 0x1BC 开始 → 有 1 字节 0x00 对齐填充。
39 B 的 LX 块 = 24 B 头 + 1 行×14 B + 1 B 填充，是"空表占位"。
```

```
#1（系统/UI 消息，两层嵌套）：
outer:  count=1,  (off=0x0C, size=0xBF064)
inner:  count=6,  (52,2513) (2568,3038) (5608,2073) (7684,6087) (13772,43612) (57384,725051)
        6 张 LX 表分别有 50/50/100/250/1490/23371 行字符串指针
```

> Cethleann 里对应 `DataTable` / `StringTable`（`Cethleann/Tables/DataTable.cs`、`StringTable.cs`），
> 但它的记录结构与本作不同（其记录更宽、写入时按 0x10 对齐 base），**本作按上面的 8 字节记录解析**。

---

## 4. "LX"（Cethleann 的 XL19）块结构

### 4.1 文件头（16 字节，大端）

| 偏移 | 类型 | 字段 | 实测/说明 |
|---|---|---|---|
| 0x00 | u16 | magic | 恒为 `0x4C58`。PS3 大端下字节序列是 `4C 58`（呈现为 "LX"）；Cethleann 的 `DataType.XL = 'X'<<0 \| 'L'<<8 \| 0x13<<16`（小端平台文件里写出来是 `58 4C 13 00`）。**同一个格式，Cethleann 叫 XL，本作按大端写作 "LX"** |
| 0x02 | u16 | version | 本作全部 `0x0013` = 19（Cethleann `XLHeader.Version`，对应 `XL19`）；`0x0014`=XL20(struct 变体) 本作未使用 |
| 0x04 | u16 | block_size | 块总长。**>64 KiB 时按 u16 截断**（证据见 §4.5）|
| 0x06 | u16 | types | 列数（列类型字节数）|
| 0x08 | u16 | sets | 行数 |
| 0x0A | u16 | width | 每行字节数 = 各列尺寸之和 |
| 0x0C | u16 | table_offset | 本作恒为 0（未解，疑为"行数组相对头部的偏移"变体保留字段）|
| 0x0E | u16 | data_offset | **行数组起点 = 头部长度 = align4(16+types)**；字符串偏移相对该值 |

头后紧跟 `types` 字节列类型，按 **4 字节对齐、用 `0xFF` 填充** 到 `data_offset`：

```
#21268 解压后（types=2）：
000000  4C 58 00 13 0C 08 00 02 01 00 00 08 00 00 00 14 | 01 00 FF FF
         magic    ver   size  types sets  width tbloff dataoff  Type0=Int32  Type1=StringPointer  0xFF 填充
data_offset = 0x14 = align4(16+2)

#21368（types=6）：
000000  4C 58 00 13 04 BC 00 06 00 14 00 0E 00 00 00 18 | 02 02 02 02 02 00 FF FF
         size=0x4BC  types=6 sets=20 width=14        dataoff=0x18 = align4(16+6)
         5×Int16 + 1×StringPointer
```

### 4.2 列类型（XLType）

| 值 | 含义 | 尺寸 |
|---|---|---|
| 0x00 | StringPointer（u32 大端，指向字符串的偏移，**相对 data_offset**）| 4 |
| 0x01 | Int32 | 4 |
| 0x02 | Int16 | 2 |
| 0x03 | Int8 | 1 |
| 0x04 | UInt32 | 4 |
| 0x05 | UInt16 | 2 |
| 0x06 | UInt8 | 1 |
| 0x07 | Single(float) | 4 |
| 0xFF | NOP/填充（不占行宽）| 0 |

来源：Cethleann `Cethleann.Structure/Table/XLType.cs`（枚举一致）。
实测全库 1,459 张 LX 表：`width == Σ列尺寸` **100% 成立**；`data_offset == align4(16+types)` **100% 成立**；
`table_offset == 0` **100% 成立**；类型区 0xFF 填充 **100% 成立**。

> 与 Cethleann `XLHeader` 的字段顺序差异：Cethleann 把第 7 个 u16 命名为 `TableOffset`、第 8 个为 `Unknown`，
> 而本作实测**第 8 个 u16（0x0E）才是行数组/字符串偏移的基址**，第 7 个（0x0C）恒为 0。
> 引用 Cethleann 代码时以本表为准（其代码针对小端平台的其它游戏，且从未在本作验证过）。

### 4.3 行数组与字符串区

```
行数组: data_offset .. data_offset + sets×width
字符串: 紧随其后，NUL(0x00) 分隔；偏移可以任意（不要求等长/有序），也可多行共享同一字符串
```

**字符串偏移指向哪里？（回答 lead 的问题）**

- 偏移 = **相对 `data_offset`**（即头部长度，含列类型区与 0xFF 填充）的偏移，**不是**绝对文件偏移，
  也不是相对"字符串区起点"的偏移，更**不存在"每条文本前 0x14 字节子记录"**。
- 你观察到的"第一个字符串 0x814 与表 offset 0x800 相差 0x14"恰恰是 `data_offset=0x14`（16 B 头 + 2 列类型 + 2 B
  0xFF 填充 = 20 = 0x14）。`绝对位置 = data_offset + offset`。
- `#21268` 实测：行数组 `0x14..0x814`（256 行 × 8 B）；行 0 = `(0x0D47, 0x800)` → 字符串 `0x14+0x800=0x814` ✓；
  行 1 = `(0x0D48, 0x858)` → `0x14+0x858=0x86C` ✓。
- `#21368` 实测：`data_offset=0x18`（types=6 → 16+6+2=24）；行 0 = `scene=0 idx=0 timing=0x19A,0x320 char=0 offset=0x118`
  → 字符串 `0x18+0x118=0x130` ✓。

```
#21268（解压后，data_offset=0x14）
000000  4C 58 00 13 0C 08 00 02 01 00 00 08 00 00 00 14 01 00 FF FF
000014  00 00 0D 47 00 00 08 00 | 00 00 0D 48 00 00 08 58 | ...   ← 行0: id=3399, offset=0x800
...
00080C  FF FF FF FF 00 00 0B F3 | ...                            ← 行255: id=-1, offset=0xBF3(空串)
000814  E5 B0 81 E5 8D B0 ...                                    ← = 0x14 + 0x800，首条文本「封印から…」
```

### 4.4 常见行布局（本作实测）

| opcodes | width | 语义 | 数量 | 典型条目/内容 |
|---|---|---|---|---|
| `[0x00]` | 4 | 纯字符串指针数组 | 146 张 | #1 系统/UI（6 张共 25,311 槽）、#16732 等 |
| `[0x01,0x00]` | 8 | Int32 文本 ID + 字符串 | 535 个条目 | 256 槽/条目的对白表：战斗台词、剧情对话、旁白纯文本版（#21268~#21287、#21869~#22324 等），全部走内层 zlib |
| `[0x03,0x03,0x03,0x00]` | 7 | 3×Int8 + 字符串 | 143 张 | **关卡目标/任务提示**（"趙雲を選択し、敵に接近せよ！"）、系统模板（含 `%s`）|
| `[0x02,0x02,0x02,0x02,0x02,0x00]` | 14 | 5×Int16 + 字符串 | 104 张 | **剧情文本（带注音）**：#4(50 张)、#21368(27)、#22370(27) |
| `[0x02]`,`[0x02,0x02,0x02,0x05,0x02,0x02,0x02]`,`[0x05,0x05,…]` 等 | 各种 | 纯数值配置表（无文本列）| ~430 张 | 同一 LX 容器也用于二进制数据表，解析器会跳过无字符串列的表 |

### 4.5 block_size 的 u16 截断（重要）

```
#1 第 5 张 LX 表：实际长度 725,051 B (0xB103B)，块内 block_size 字段只有 0x103B (=4155)：
000000  4C 58 00 13 10 3B 00 01 5B 4B 00 04 00 00 00 14 00 FF FF FF ...
                    ↑block_size=0x103B（低 16 位）  sets=23,371  行指针0=0x16D2C
全库 1,459 张表验证：block_size == (实际长度 & 0xFFFF) 100% 成立（含这张溢出表）。
```

→ **判断块长度必须用父容器 DataTable 记录的 size（或 IDX 的长度）；块内字段只能当校验提示。**
回写时若块 >64 KiB，按原行为写 `size & 0xFFFF`。

### 4.6 空行/哨兵值

- `StringPointer = 0xFFFFFFFF`：空文本（越界哨兵）。
- 有些表指向字符串区里的 `0x00` 填充（这时每行 offset 不同、内容为空串）。
- `[0x01,0x00]` 表里空行通常是 `(id=-1, ptr=空串/0xFFFFFFFF)`；也有 `(合法 id, ptr=0xFFFFFFFF)` 的组合
  （id 存在但本表无文本，语义未定，回写时应原样保留）。
- `[0x02×5,0x00]` 剧情表的空行：`(0,0,0,0,0, 空串)`；"纯停顿行"会是 `(scene,idx,t0,t1,0, " ")`（一个空格）。

---

## 5. 内层 chunked-zlib 压缩包装

`#21268` / `#22000` / `#3` 以及 534 个战斗台词条目：DataTable 子项不是 LX，而是一个**分块 zlib 流**，
解压后才是 LX 块。格式与 `tools/ktgl.py` 的 LINKDATA 分块压缩**完全同构**（大端）：

```
u32 chunk_size          ; 固定 0x10000（实测本作全部如此；算法接受 0x1000..0x80000）
u32 chunk_count         ; 分块数（本作 1 或 2）
u32 total_inflated      ; 解压后总长
u32 stored_size[chunk_count]
[0x00 填充到 (12+4×count) 的 0x80 对齐位置]
for each chunk:
    u8  data[stored_size]      ; stored_size == 该块解压长度 → 原样存储
                               ; 否则: u32 zlib_len + zlib 流
    填充到 0x80 对齐
```

```
#21268 条目负载：
000000  00 00 00 01 | 00 00 00 0C 00 00 05 00        ← DataTable: 1 项, off=0xC, size=0x500
00000C  00 01 00 00 00 00 00 01 00 00 0C 08 00 00 04 11   ← 包装头: chunk_size=0x10000, count=1,
                                                            total=0xC08(3080), stored=0x411(1041)
...(0x00 填充到 0x80)...
000080  00 00 04 0D | 78 DA ...                       ← u32 zlib_len=0x40D(1037) + zlib
解压 → 3080 B 的 LX 块（4C 58 00 13 0C 08 ...）

#3（2 块示例）：chunk_size=0x10000, count=2, total=129,415,
                stored=[27,094, 19,216], 块0解压 65,536、块1解压 63,879，两块的 u32 长度前缀分别为 27,090 / 19,212。
```

> 与 Cethleann 的关系：`Cethleann.Structure/Archive/KTGLCompressionInfo.cs` 的
> `{int ChunkSize /*通常 0x0001_0000*/, int ChunkCount, uint Size}` 描述的就是这种头；
> `Cethleann.Gz/Program.cs` / `Cethleann/Compression/StreamCompression.cs` 是同类分块 zlib 的解压器
> （`.gz`/`.zl` 扩展名）。注意 `StreamCompression.Decompress` 用 **小端**读取，PS3 数据要换大端。

---

## 6. 控制码全表

字符串里所有 <0x20 的字节都是控制码（`0x00` 是终止符）。实测全库统计：

| 字节序列 | 出现次数 | 含义 | 备注 |
|---|---|---|---|
| `1B 46 30` | 248 | **ESC F0**：注音基词开始 | 只出现在 #4/#21368/#22370 |
| `1B 46 31` | 248 | **ESC F1**：读音（furigana）开始 | 与 F0 数量严格相等 |
| `1B 46 32` | 248 | **ESC F2**：恢复正文 | 与 F0/F1 数量严格相等 |
| `1B 43 31/32/34/35` | 2442 / 2093 / 509 / 474 | **ESC C\<n\>**：文字颜色切换（实测只用到 1/2/4/5 号，C3 未出现）| 多为武将名/地名着色 |
| `1B 52` | 5646 | **ESC R**：颜色/格式复位 | 2 字节，无参数（解析时注意不是 3 字节）|
| `1B 50 4C` 等 | 见 §6.3 | **ESC P\<键\>**：手柄按键图标 | 3 字节 |
| `1B 41 30/31/32/35/36` | 48/49/13/2/16 | **ESC A\<0-9\>**：未知（疑为名字/阵营标识格式）| 只出现在任务提示/模板表 |
| `0A` | 8,759 | 换行 | 系统/UI、战斗台词使用；剧情表 0 个 |
| `%s` / `%d` / `%2d` | 1,330 / 5 / 4 | printf 占位符，由 EXE 替换 | 如 `[C4]%s[R]を制圧！`、`%s人撃破` |
| `0x00` | — | 字符串终止符 | 偏移表定位，无需长度字段 |

### 6.1 注音（ruby）详细分析

格式：`[ESC F0]<基词汉字>[ESC F1]<假名读音>[ESC F2]<后续正文>`。
渲染语义：基词上标读音；`F2` 之前读音不显示，`F2` 之后恢复正常排版。

```
1B 46 30  =>  [ruby:趙雲/ちょううん]  <=  1B 46 31         1B 46 32
        趙雲         ちょううん         、と名乗る若武者は…
```

- 全库 248 组，**全部严格满足 `F0…F1…F2` 顺序、无嵌套、无错配**（157 行含 ruby，共 248 组）。
- 出现位置：`#21368`（剧情旁白，20 个非空场景 201 行）、`#22370`（剧情对话，27 个场景 203 行）、
  `#4`（结局/后日谈片段，3 个场景 27 行）。
- 翻译建议：把 `[F0基词][F1读音][F2]` 整组保留、只改 `F0` 基词为中文；`F1` 读音可以保留日文原读音、
  改成拼音、或**整组删除**（只留基词）——实测解析/回写都不依赖 ruby 组是否存在（F0/F1/F2 是普通字节串，
  不参与偏移计算）。若删除，注意不要让其他行偏移错乱（偏移表本来就要重算，见 §10）。

### 6.2 颜色码

`ESC C<n>` 设定颜色，`ESC R` 复位；`<n>` 为 1..5。典型：

```
[C2]董卓[R]様も、[C2]奉先[R]様も……       （#22000 对话）
敵将、[C1]夏侯元譲[R]が討ち取った！        （#3 战斗播报）
```

### 6.3 按键图标（ESC P）

`ESC P<键>` 会被替换成手柄按键图标；键位名（从 #1 上下文抄录）：

| 序列 | 图标含义（游戏内文案） |
|---|---|
| `1B 50 4C` (PL) | 決定 / 次へ |
| `1B 50 4D` (PM) | 戻る / 終了 |
| `1B 50 4A` (PJ) | 移動 |
| `1B 50 47` (PG) | 拡大 / 全体 |
| `1B 50 48` (PH) | メニュー |
| `1B 50 4B` (PK) | モデル回転 |
| `1B 50 44/45` (PD/PE) | カメラ左/右回転 |
| `1B 50 42/43` (PB/PC) | 共鳴 / 行動 |
| `1B 50 49` (PI) | 初期設定 / リスト非表示 |
| `1B 50 30` (P0) | 入力 |
| `1B 50 32` (P2) | 停止 |
| `1B 50 33` (P3) | 習得予約 |
| `1B 50 35` (P5) | 変更 |

> 翻译时必须原样保留这些 3 字节序列，否则按键图标丢失。

### 6.4 未解控制码

- `ESC A<n>`（如 `1B 41 30`）：只出现在任务/模板表，前后常伴随 `%s`，猜测与"名字/阵营/单位名"的排版或
  着色范围有关，未解；翻译时原样保留。
- `ESC P 其它键`、`ESC C6+` 等未观测到。
- 剧情表里 `reserved/char_id` 字段（5th Int16）非 0 的行是**人名条/立绘**：
  `#22370` 场景 0 的 r14~r17 = `常山の若武者`(char_id=4) / `趙雲 子龍`(11) / `趙雲の旧友`(6) / `雷斌 師伯`(13)，
  即 `char_id` 是角色/立绘 ID，0=普通旁白（详见 §7.2）。

---

## 7. 剧情文本（带注音）结构

### 7.1 文件级

| 条目 | 内容 | 结构 |
|---|---|---|
| `#21368` | 剧情**旁白**（黎霞的第一人称叙述）| DataTable 27 项 → 27 张 LX 表（未压缩）|
| `#22370` | 剧情**对话**（角色对白 + 人名条）| DataTable 27 项 → 27 张 LX 表（未压缩）|
| `#4` | 剧情片段（含结局对话）| DataTable 50 项 → 50 张 LX 表（47 张空占位） |
| `#21268~#21287` | **#21368 的纯文本版**（去 ruby、补句号；每个条目 = #21368 的一个非空场景，约 10 行）| DataTable 1 项 → chunked-zlib → LX `[Int32 id, StringPointer]`，256 槽 |

> `#21268` 与 `#21368` 场景 0 逐行对照（id 3399~3408）：
> `封印から目覚めた私は、人間たちと行動を共にすることにした。`（#21268，带句号、无 ruby）
> vs `封印から目覚めた私は、人間たちと行動を共にすることにした`（#21368，无句号、显示用）。
> 推测 #21268 一类是脚本/文本日志用的纯文本镜像；两套都要翻（或确认引擎实际用哪套）。

### 7.2 单行记录（`[02,02,02,02,02,00]`，14 字节/行）

| 列 | 类型 | 字段 | 实测语义 |
|---|---|---|---|
| 0 | Int16 | `scene_id` | 场景号（= 该 LX 表在本文件中的子项序号，0 起）|
| 1 | Int16 | `msg_index` | 场景内行号（0 起、连续）|
| 2 | Int16 | `timing_start` | 起始计时 |
| 3 | Int16 | `timing_end` | 结束计时 |
| 4 | Int16 | `char_id` | **0 = 普通旁白/对白；非 0 = 角色/立绘 ID**（人名条、介绍立绘行）|
| 5 | StringPointer | `text` | u32 偏移（相对 `data_offset`），NUL 终止 UTF-8 |

```
#21368 r0（0x18 起，14 字节）：
00 00 | 00 00 | 01 9A | 03 20 | 00 00 | 00 00 01 18
scene  msg     t0=410   t1=800  char=0   offset=0x118 → 0x18+0x118=0x130 处开始
```

**timing 字段未解**：数值在同一场景内单调递增、首尾相接（如 410→800、832→1140、1152→1540…，
每行约 300~500 单位），像"旁白/语音的时间轴"，但单位与作用未验证；翻译时**不要改这两个字段**。
`char_id` 非 0 的行用于人名条，翻译人名时注意与文本行的对应关系。

---

## 8. 文本资产清单（可翻译内容分布）

用 `py -3 tools/parse_text_container.py --all --stats` 全量实测（`data/extracted/`，12,462 条目）：

| 类别 | 条目数 | 表数 | 槽位 | 非空日文行 | 字符数 | 最长(字节) | 说明 |
|---|---|---|---|---|---|---|---|
| 系统/UI 消息 `#1` | 1 | 6 | 25,311 | 20,659 | 244,394 | 492 | 含 PSN/存档/设置/教学/剧情用语；`%s` 314 |
| 战斗播报 `#3` | 1 | 1 | 2,068 | 1,958 | 38,077 | 115 | "敵将、～が討ち取った！" 类（内部走 zlib）|
| 名称/任务目标/模板 | 143 | 430 | 43,949 | 18,179 | 89,087 | 99 | 关卡目标、系统提示模板、武将/地名表；`%s` 1,016；其中 154 行 cp932 |
| 战斗台词/事件对白 | 534 | 534 | 136,704 | 4,753 | 194,936 | 209 | 256 槽/条目、多数为空；内部全部 zlib；含 144 行 cp932；`ESC C/R` 着色多 |
| 剧情旁白/对话（注音）| 3 | 104 | 1,164 | 413 | 11,798 | 171 | #4/#21368/#22370；157 行含 ruby |
| **合计（去重前）** | **682** | **1,075** | — | **45,962** | **578,292** | — | 条目数含 52 个全空占位条目 |
| **parser `--stats` 口径** | **630** | **1,023** | — | **45,866** | **577,429** | — | 只统计含 ≥1 行日文的条目；去重后 **26,501 行** |

> 口径说明：上表按"语义分组"统计，包含少量槽位重复（如 `#21268~#21287` 是 `#21368` 的纯文本镜像），
> 所以合计略大于 `--stats` 的全局口径。lead 另一路独立统计为 631 条目 / 449,862 字符，
> 与本文差额主要来自"名称/任务目标表"与"战斗播报 #3"是否计入；**以 `--stats`/`--tsv` 导出的行集为准**即可。
> 另外战斗台词 534 张表中有 69 张是重复内容（按文件 hash 去重后唯一表 **465 张**；其中单个 hash 最多重复 52 次），
> 翻译时可以先去重再回填。

---

## 9. 编码、长度、可修改性

### 9.1 编码

- **UTF-8（无 BOM）**：全部 630 个文本条目里，除下述 2 个例外，所有字符串都能严格 UTF-8 解码。
- **Shift-JIS(cp932) 遗留**：`#17336`（154 行）和 `#17636`（144 行）——都是**关卡目标/任务提示**表。
  这两张表内容与 UTF-8 版同构（同为 `[3,3,3,0]` 布局、同样带 `ESC C/R` 与 `%s`），
  疑似历史遗留/不同批次本地化。解析器 `decode_text()` 先试 UTF-8，失败自动 cp932 回退并在
  `--dump/--tsv` 中标注 `enc=cp932`；翻译/回写时**必须保持原编码**（否则游戏渲染乱码）。
- 无 UTF-16、无 BOM、无 Shift-JIS 双字节转义。

### 9.2 长度限制与变长安全性

- 表结构 = 行数组 + 字符串偏移（u32，相对 data_offset）+ NUL 终止 → **字符串可以自由变长**，
  只需重算本块内所有 `StringPointer`（详见 §10）。
- 真正的上限来自字段宽度：
  - `StringPointer` u32：单块字符串区 <4 GiB，实际不受限；
  - `sets`/`width`/`data_offset` 是 u16：行数 ≤65,535、行宽 ≤65,535、头部 ≤65,535（本作远小于）；
  - 块内 `block_size` u16 会截断 >64 KiB（§4.5）——**父容器 size 才是权威**；
  - DataTable `count`/`offset`/`size` 与 IDX 条目长度都是 u32/u64，够用。
- UI 实际限制（窗口宽度/字号/换行）需在游戏内实测；实测最长行：系统 UI 492 字节（约 164 个全角字符）、
  战斗台词 209 B、剧情 171 B、任务目标 99 B。翻译时建议：**每行不超过原文显示宽度**，
  多行文本用 `0x0A` 自行换行（剧情表本来无换行，单行靠排版自动折行，不能加 `\n`）。
- 结论：**可以安全改变字符串长度**（包括增删 ruby 组），前提是按 §10 重算偏移/尺寸并重新压缩/改 IDX。

---

## 10. 修改字符串后需要同步更新的字段（回写清单）

自底向上（任何一层变长都必须向上更新）：

1. **字符串池（LX 块内）**：重新拼接所有字符串（NUL 终止，可保持原顺序与共享关系），
   记录每个字符串新偏移。
2. **行数组**：把每个 `StringPointer` 列改写为新偏移（相对 `data_offset`，保持 u32 大端）；
   空行哨兵（0xFFFFFFFF / 指向空串）保持原语义。
3. **LX 头**：`block_size` = 新块长（若 >0xFFFF 写 `新块长 & 0xFFFF`，与游戏原行为一致）；
   `types/sets/width/table_offset/data_offset` 一般不变（除非增删行/列）。
   建议同时保留"块尾空串填充区"，让空行偏移仍有合法指向。
4. **父 DataTable**：本块 size 改为新块长；**其后所有子项的 offset 平移**（offset 是容器内绝对偏移），
   子项间按原规则补 1~3 字节 0x00 对齐到 4 字节。
5. **更上层 DataTable**（#1 是两层）：同 4 递归处理。
6. **内层 chunked-zlib 包装**（若该块被压缩，如 #21268/#22000/534 个对白条目）：
   - 重新分块：`chunk_size` 建议沿用 0x10000；
   - 每块 `u32 zlib_len + zlib(数据)`（若压缩后不小于原始，则可按原逻辑原样存储，`stored=块解压长度`）；
   - 更新 `chunk_count`、`total_inflated`、每个 `stored_size`；
   - 各块按 0x80 对齐；包装总长 = 最后一个块对齐后的长度；
   - 更新承载它的 DataTable 记录的 size/offset。
7. **LINKDATA 条目（IDX）**：
   - `inflated` = 新 payload 长度；
   - 若保持"条目整体分块 zlib 压缩"（`compressed=1`）：重新压缩并更新 `stored`；
     若改为 `compressed=0` 原样存储：`stored = inflated`、`compressed=0`；
   - `offset`：**最简单的回写策略是"追加 + 改 IDX"**（GokonSoftworks 的 mod 方案）——
     把新 payload 追加到 LINKDATA.BIN 末尾（0x80/0x800 对齐），IDX 对应条目改 offset/inflated/stored/compressed，
     完全不动原来的 7.12 GB 数据；PS3 端如果走文件直读（非 PKG 加密校验），这是最小改动方案。
     若要重建整个 BIN，则所有条目 offset 都要重排（工作量/风险大）。
8. **不要动**：`[02×5,00]` 表的 `timing_start/timing_end/char_id/scene_id/msg_index`；
   `[01,00]` 表的文本 `id`（EXE/脚本按 id 引用）；`ESC C/R/P/A` 控件、`%s/%d` 占位符、`0x0A` 换行位置。

> 一句话：**改字符串本身安全；危险的是忘了任何一层的 size/offset。**
> 解析器已把每层的 offset/size 打印出来（`--list/--dump`），可作为回写自检。

---

## 11. 现成工具与可复用资料

| 资料 | 价值 | 链接 |
|---|---|---|
| **Cethleann**（KTGL/Soft Engine 研究库，C#/.NET，**已停止维护**）| 本作格式的"官方命名"来源：XL19/XL20、XLHeader、XLType、DataTable/StringTable、StreamCompression/Stream8000Compression、KTGLCompressionInfo | https://github.com/neptuwunium/Cethleann |
| Cethleann `Cethleann/Tables/XL19.cs` | XL 表读取：`header.Magic/Version/TableOffset/Types/Sets/Width`，按列类型读 Int/StringPointer，字符串读法 `buffer.Slice(TableOffset + offset)` | https://raw.githubusercontent.com/neptuwunium/Cethleann/develop/Cethleann/Tables/XL19.cs |
| Cethleann `Cethleann.Structure/Table/XLHeader.cs` / `XLType.cs` | 16 字节头字段名、列类型枚举（0x00 StringPointer…0x07 Single，0xFF NOP）| 同上仓库 `/Cethleann.Structure/Table/` |
| Cethleann `Cethleann.Structure/DataType.cs` | `XL = 'X'<<0 \| 'L'<<8 \| 0x13<<16`（扩展名 .xl）、`XL20`(.xlstruct) | 同上 |
| Cethleann `Cethleann/Compression/StreamCompression.cs`、`Cethleann.Gz/Program.cs`、`KTGLCompressionInfo.cs` | chunked zlib 的同类实现（注意它按小端读，PS3 需换大端）| 同上 |
| Cethleann `Cethleann/ManagedFS/Flayn.cs` | LINKDATA.IDX/BIN 读取与 entry 解压流程 | 同上 |
| **GokonSoftworks**（Omega Force 游戏 mod 工具，C，源码公开）| 不直接支持本作，但**"解包 + 追加新 payload + 改 IDX + 可安全卸载"**的 mod 架构正是我们回写需要的方案；其 `linkv2.c`/`offtable.c`/`repack.c`/`textfit.c` 可参考 | https://github.com/PythWare/GokonSoftworks |
| **TitanUnpacker**（Koei Tecmo LINKDATA 解包/重打包，C）| `-unpack/-repack/-zlib`，面向《进击的巨人》LINKDATA；README 标注 WIP 大端支持，可参考其 LINKDATA/zlib 流程 | https://github.com/TraduSquare/TitanUnpacker |
| reshax: FOTNS Ken's Rage Linkdata 格式讨论 | 同引擎早期 LINKDATA 的大端 IDX/文件表结构，另有 UniPyX 增加 Koei Tecmo 扩展名猜测的提交 | https://reshax.com/topic/19198-fotns-kens-rage-xbox360-linkdata-archives/ |
| 本仓库 `tools/ktgl.py` | IDX 解析 + LINKDATA 分块 zlib 解压（已实现）；新解析器复用了同一压缩算法 | 本地 |
| 本仓库 `tools/reference/Cethleann/` | 上述 Cethleann 关键源码离线副本（XL19/XLHeader/XLType/StreamCompression/Stream8000Compression/DataTable/StringTable/KTGLCompressionInfo）| 本地 |
| 本仓库 `tools/parse_text_container.py` | 本调研产出的解析器：DataTable/LX/chunked-zlib 递归、控制码注音标注、UTF-8/cp932、JSONL/TSV/stats | 本地 |

> Cethleann README 明确写着："While this library can write and modify files, support is experimental…
> development has stalled for Cethleann, no fixes or new updates will be released."
> 因此**不能指望它直接处理本作**（且它按小端、其 XLHeader 字段顺序与本作实测的 `data_offset` 位置不一致，
> 见 §4.1），但作为格式命名/列语义的交叉验证非常有价值。

---

## 12. 官方中文版与民间汉化调研

- **官方繁体中文版存在，且 PS3 也有**：KOEI TECMO 台湾官网《真·三國無雙 英傑傳》页面标注对应机种
  **PlayStation®4 / PlayStation®3 / PlayStation®Vita**，且"中文版 好評發售中"；中文版 2016 年冬发售。
  https://www.gamecity.com.tw/smusou_eiketsuden/
  亚洲版中文 PSV 商品名"真三国无双 英杰传（中文字幕）"，编号 PCSH10006（港版中文，NONPDRM）。
  https://www.play-asia.com/zh-cn/shin-sangoku-musou-eiketsuden-chinese-subs/13/70a0op
- **英文版**：《Dynasty Warriors: Godseekers》（PS4/PSV，2017 年欧美发行）——可作英文译名/术语参考
  （三国人物英文名、技能名等）。
- **PS3 日版的民间汉化**：检索 GitHub / reshax / zenhax / GBAtemp / 贴吧 / a9vg 均**未发现**本作 PS3 日版的
  汉化补丁或公开文本 DUMP；GBAtemp 的 PS3 fan translation 讨论帖提到本作但无实际项目。
  https://gbatemp.net/threads/ps3-fan-english-translation.444583/
- **可借鉴路径**：
  1. 官方中文 PS3 版的 LINKDATA 与日版同构（同引擎同版本），**理论上可直接解包中文版取译文**，
     按本调研的偏移表映射回日版文本槽位，能极大提高翻译质量/一致性（前提是拿到中文版 PKG/ISO 并解密）。
  2. 英文版（Godseekers）文本若格式相同，可作术语表/机翻校验语料。
  3. 若只能人工翻译，建议以 §8 的 `--tsv` 导出为 CAT 工作底稿（已带 ruby/控制码标注与 clean 列）。

---

## 13. 未解疑点（留给后续）

1. `timing_start / timing_end`（Int16×2）的单位与用途：疑似旁白/语音时间轴或显示时长，未验证。
2. `char_id`（Int16）与角色表的对应关系：只确认了 `#22370` 场景 0 的 4 行（值 4/11/6/13 = 人名条），
   完整角色 ID 映射需要结合其他数据表（如名称表/立绘表）确认。
3. `ESC A<0-9>` 的确切含义（任务提示表专用）；`table_offset`（头部 0x0C）恒 0 的原因。
4. `#21268~#21287` 这类"纯文本镜像表"由引擎哪个模块消费（脚本/日志/语言切换？）。
5. `#4` 的 50 个槽位中 47 个为空：是预留容量还是未使用内容（结局/后日谈只用了 3 个）。
6. >64 KiB 块的 `block_size` 截断：引擎读取时是否完全不看该字段（推测以父容器为准），未在运行时验证。
7. PS3 是否需要重签 EBOOT/更新 PKG 校验才能加载修改后的 LINKDATA（取决于部署方式：ISO 直改 vs PKG vs HEN 加载）。
8. 官方中文版文本与日版的槽位对应关系（拿中文版后可做 diff 验证）。

---

## 14. 复现方式

```powershell
# 单条目：表清单（默认）
py -3 tools/parse_text_container.py --index 21368 --list

# 逐行 Dump（自动标注 ruby/颜色/按键/占位符；含空行）
py -3 tools/parse_text_container.py --index 21368 --dump
py -3 tools/parse_text_container.py --index 21368 --dump --include-empty

# JSONL（机读，含 raw/annotated/clean/表头信息）
py -3 tools/parse_text_container.py --index 22000 --json

# TSV（翻译记忆/术语提取，clean 列已去 ruby、保留 [C1]/[btn:PL] 占位）
py -3 tools/parse_text_container.py --index 1 --tsv > system_ui.tsv

# 其他条目 / cp932 例外 / 内层 zlib 包装
py -3 tools/parse_text_container.py --index 17336 --dump     # enc=cp932
py -3 tools/parse_text_container.py --index 21268 --dump     # DataTable->chunked-zlib->LX

# 直接从 D: 读（无需 data/extracted；走 tools/ktgl.py + LINKDATA_BIN）
$env:LINKDATA_BIN="D:\PS3_GAME\USRDIR\LINKDATA.BIN"
py -3 tools/parse_text_container.py --index 21368 --list

# 全库清点（约 20 秒）
py -3 tools/parse_text_container.py --all --stats
```

---

## 附录 A：关键 hexdump 证据速查

```
#21368 外层 DataTable：count=27, 子项0 off=0xDC size=0x4BC
000000  00 00 00 1B 00 00 00 DC 00 00 04 BC 00 00 05 98 00 00 05 43 ...

#21368 LX 头 + 行0（types=6, sets=20, width=14, data_offset=0x18）
000000  4C 58 00 13 04 BC 00 06 00 14 00 0E 00 00 00 18
000010  02 02 02 02 02 00 FF FF
000018  00 00 00 00 01 9A 03 20 00 00 00 00 01 18     ← 行0: scene0 idx0 t0=410 t1=800 char0 off=0x118
0x130:  封 印 か ら 目 覚 め た 私 は …                    ← 0x18+0x118

#21268 包装头（DataTable 子项 @0xC）
00000C  00 01 00 00 00 00 00 01 00 00 0C 08 00 00 04 11   ← 0x10000, count=1, total=3080, stored=1041
000080  00 00 04 0D 78 DA ...                             ← zlib_len=1037 + zlib
解压后：4C 58 00 13 0C 08 00 02 01 00 00 08 00 00 00 14  01 00 FF FF
        行0: 00 00 0D 47 00 00 08 00                         ← id=3399, off=0x800 → 0x14+0x800=0x814

#1 第5张 LX 表（block_size 溢出）
000000  4C 58 00 13 10 3B 00 01 5B 4B 00 04 00 00 00 14   ← 实际 725,051 B, 字段=0x103B
```

## 附录 B：参考 URL

- Cethleann 仓库 / README：https://github.com/neptuwunium/Cethleann
- Cethleann XL19：https://raw.githubusercontent.com/neptuwunium/Cethleann/develop/Cethleann/Tables/XL19.cs
- Cethleann DataType（XL 常量）：https://raw.githubusercontent.com/neptuwunium/Cethleann/develop/Cethleann.Structure/DataType.cs
- Cethleann XLHeader / XLType：https://raw.githubusercontent.com/neptuwunium/Cethleann/develop/Cethleann.Structure/Table/XLHeader.cs 、 `.../XLType.cs`
- Cethleann StreamCompression：https://raw.githubusercontent.com/neptuwunium/Cethleann/develop/Cethleann/Compression/StreamCompression.cs
- Cethleann KTGLCompressionInfo：https://raw.githubusercontent.com/neptuwunium/Cethleann/develop/Cethleann.Structure/Archive/KTGLCompressionInfo.cs
- GokonSoftworks：https://github.com/PythWare/GokonSoftworks
- TitanUnpacker：https://github.com/TraduSquare/TitanUnpacker
- reshax FOTNS Linkdata：https://reshax.com/topic/19198-fotns-kens-rage-xbox360-linkdata-archives/
- 官方中文版（KOEI TECMO 台湾）：https://www.gamecity.com.tw/smusou_eiketsuden/
- 中文 PSV 商品页：https://www.play-asia.com/zh-cn/shin-sangoku-musou-eiketsuden-chinese-subs/13/70a0op
- GBAtemp PS3 fan translation 讨论：https://gbatemp.net/threads/ps3-fan-english-translation.444583/
