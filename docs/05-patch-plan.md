# 05 回封装与 ISO 原位补丁方案（已打通并验证）

本文是本项目"文本改完 → 回封装 → 打补丁进 ISO → 可被 Windows/RPCS3 正常读取"这条链路的
结论、工具用法、空间约束、验证记录与人工测试步骤。

相关工具：

| 文件 | 作用 |
| --- | --- |
| `tools/repack.py` | 把解压后的 LINKDATA 条目重压回"分块 zlib（大端）"格式；往返验证；统计重压后 stored 大小与可增长空间 |
| `tools/iso_patch.py` | 解析 PS3 ISO 的 UDF 2.50、定位 `LINKDATA.BIN/IDX` 的物理 extent；按"条目修改清单"生成/应用/回滚 ISO 原位补丁 |
| `data/patch-test/` | 全部测试产物：修改后的条目、补丁计划、journal、挂载校验结果、回滚校验结果等 |

---

## 1. 结论（TL;DR）

1. **原位补丁方案可行，且已完成端到端验证**：不需要重建 12.9 GB 的 ISO。UDF 2.50 解析出
   `LINKDATA.BIN` 在 ISO 内是 7 段连续 extent（ISO 内绝对偏移 `265,601,024`，共
   `7,120,169,216` 字节，实际完全连续），`LINKDATA.IDX` 在 `7,385,772,032`（`759,840` 字节）。
   直接改写 ISO 副本的这些偏移后，Windows 仍可 `Mount-DiskImage` 挂载为 `PS3VOLUME`（UDF），
   文件大小不变、内容改动可被挂载卷读回。
2. **分块 zlib 重压格式已打通**：`repack(原条目字节)` 可被解压回逐字节相同的原文
   （**全量 11,426 条非空压缩条目 11,426/11,426 通过**，解压总量 10.39 GB；另随机 200 条、
   指定纹理/模型/大文件/文本类条目也全部往返一致）。原游戏 zlib 流不能按标准 zlib 参数
   字节级复现（厂商定制 deflate），但**用 `level=9, memLevel=9` 重压未修改条目，全量净省
   14,262,528 B（−0.213%）**；单条最坏 +29,312 B。
3. **最小可行补丁验证通过**（详见 §6）：
   - 补丁 1：把系统消息表（条目 #1，`compressed=0` 原样存放）里一条日文系统消息**等长**替换为
     中文，原位写回 BIN 对应 ISO 偏移；挂载副本后读回 SHA-256 与预期一致，IDX 完全未动。
   - 补丁 2：把条目 #1（文本变长 + 自动转分块 zlib）和条目 #4（剧情文本，等长替换 + 合成追加）
     重压后写回**同一个 offset 槽位**，并原位改写 IDX 中这 2 条记录（`stored/inflated/compressed`）；
     挂载读回后解压得到的中文内容与预期逐字节一致，IDX 仅这 2 条变化。
   - 回滚：`--undo` 按 journal 回滚后，副本的 BIN/IDX 与原始 ISO **逐字节一致**。
4. **空间约束（关键）**：ISO 的 UDF 分区几乎写满——全部 263 个文件（合计 12,890,092,960 B）
   加上 UDF 元数据（约 0.66 MB）后，分区内未分配空隙只剩 **438,880 B（约 0.42 MiB）**，
   最大单块仅 **63,488 B**，因此**无法把
   `LINKDATA.BIN` 文件扩大**；而 BIN 内部对齐空隙总共只有 **0.84 MiB、单块最大 252 B**，
   最后一个条目的 `offset+stored` 恰好等于 BIN 文件大小（尾部闭合）。所以补丁只能在
   "BIN 固定 `7,120,169,216` 字节 + IDX 固定 `759,840` 字节"的框架内完成。
5. **"翻译变长放得下吗？"的答案**：
   - 对 `compressed=0`（原样存放）的文本条目，**转成分块 zlib 后能释放大量槽位空间**：
     条目 #1 可增长 **609,136 B（+77.9%）**、#21368 +14,864 B（+59.2%）、#4 +3,076 B（+63.2%）、
     #22370 +12,440 B（+56.8%）等（见 §4 表格）——文本变长基本都放得下。
   - 对本来就是 `compressed=1` 的条目，重压净收益只有 ±0.2%，**几乎没有增长余量**；这类条目
     （多为模型/纹理容器，其中文本量很小）如果文本变长，需要走 §5 的方案 B（BIN 整体重排）或
     方案 C（重建 ISO）。
6. 本机未安装 RPCS3，**RPCS3 实机启动测试需人工完成**，步骤见 §7。补丁后的副本已保留在
   `data/patch-test/game-patched.iso`（内容为机制验证用合成文本，不是成品翻译）。

---

## 2. 工具用法

> Python 一律用 `py -3`。默认读取 `backup/original/LINKDATA.IDX` 与 `D:\PS3_GAME\USRDIR\LINKDATA.BIN`
> （可用 `--bin/--idx` 覆盖）。

### 2.1 `tools/repack.py` —— 条目重压缩 / 往返验证

```powershell
# 合成数据自检（长度/块大小边界/文本/随机数据）
py -3 tools/repack.py --self-test

# 抽样验证（读 BIN 真实条目 -> 解压 -> 重压 -> 再解压 -> 逐字节比对 + 大小统计）
py -3 tools/repack.py --verify --sample 200 --json-out data/patch-test/repack_verify_sample200.json

# 全量验证（11,426 条非空压缩条目；约 10 分钟，见 §6 结果）
py -3 tools/repack.py --verify --all --json-out data/patch-test/repack_verify_all.json

# 指定条目（可混文本/纹理/大文件；raw 条目会提示"跳过"）
py -3 tools/repack.py --verify --indices 2,5,7,9,10,311,319,915,826

# 查看某条目结构
py -3 tools/repack.py --entry 4

# 把修改后的条目文件封成"BIN 内存放字节"（可指定 --out 保存）
py -3 tools/repack.py --entry 4 --new-file data/patch-test/entry4_zipped_mod.bin --out data/patch-test/entry4_stored.bin

# 模拟"文本变长 N 字节"，看还能否放回槽位
py -3 tools/repack.py --entry 4 --grow-bytes 2000

# 文本条目可增长空间统计（条目列表 JSON：下标数组或 [{"index":...}]）
py -3 tools/repack.py --space-report --entries-json data/patch-test/text_entries.json `
    --json-out data/patch-test/space-report.json
```

实现要点（与 `docs/02-linkdata-format.md` 一致）：

- 分块 zlib 条目 = `u32 chunk_size | u32 chunk_count | u32 total | u32 stored[n]`，
  头部+块表按 `0x80` 对齐；每块存放 `u32 zlib_len + zlib 流`，若该块"压缩后不小于原样"
  则整块原样存放（此时 `stored_size[i] == 该块解压大小`）；块与块之间按 `0x80` 对齐。
- 重压时**沿用原条目的 `chunk_size`**（`0x10000/0x20000/0x40000/0x80000/0x100000`，新增数据
  变长时块数按 `ceil(len/chunk_size)` 重算），这样最贴近原格式。
- 条目总 stored 公式：`align_up(12+4*n, 0x80) + Σ align_up(stored_size[i], 0x80)`。

### 2.2 `tools/iso_patch.py` —— ISO 原位补丁

```powershell
# 只读：打印 UDF + LINKDATA extent 信息（对原始 ISO 跑也安全）
py -3 tools/iso_patch.py --info --iso "Shin Sangoku Musou - Eiketsuden (Japan)\Shin Sangoku Musou - Eiketsuden (Japan).iso"

# 只读：校验 ISO 可解析、关键文件大小
py -3 tools/iso_patch.py --verify-iso --iso <副本.iso>

# 生成补丁计划（打印每段写入的 ISO 偏移 / 长度 / 新 SHA-256 / 旧 SHA-256，不写盘）
py -3 tools/iso_patch.py --dry-run --iso data/patch-test/game-patched.iso `
    --manifest data/patch-test/manifest-2.json --out data/patch-test/plan-2.json

# 应用（先全量校验"旧 SHA-256"再写；生成 journal 供回滚）
py -3 tools/iso_patch.py --apply --iso data/patch-test/game-patched.iso `
    --manifest data/patch-test/manifest-2.json --journal data/patch-test/journal-2.json

# 回滚
py -3 tools/iso_patch.py --undo --iso data/patch-test/game-patched.iso `
    --journal data/patch-test/journal-2.json

# 从 ISO 里提取文件（含 6.6 GB 的 LINKDATA.BIN）
py -3 tools/iso_patch.py --extract PS3_GAME/USRDIR/LINKDATA.IDX --iso <副本.iso> --out idx.bin
py -3 tools/iso_patch.py --extract-all --iso <副本.iso> --out-dir data/patch-test/iso-extract
```

"条目修改清单" JSON（`--manifest`）格式：

```json
{
  "entries": [
    {"index": 1, "file": "entry1_zipped_mod.bin", "keep_compression": false},
    {"index": 4, "file": "entry4_zipped_mod.bin", "keep_compression": false},
    {"index": 12, "data_b64": "..."}
  ]
}
```

- `file`：完整的**解压后**条目内容（通常是 `data/extracted/NNNNN.bin` 的修改版）；相对路径
  先按清单文件所在目录解析，再按 `data/extracted/` 解析。
- `keep_compression`：默认 `true`（原 `compressed=0` 的条目仍原样写、原 `compressed=1` 的仍分块
  zlib）；设为 `false` 可把原样条目转成分块 zlib——**这是给文本条目腾空间的关键开关**。
- 可选 `strategy` 仅作记录；原型只支持"同 offset 槽位"放置，放不下会拒绝 apply 并给出原因。

放置规则：条目槽位 = 同条目 offset 与"按 offset 排序的下一条目 offset"之间的字节数（最后一条
到 BIN 末尾）。新 stored ≤ 槽位 → 原位；否则 dry-run 标红、apply 拒绝。

安全阀与可重复性（已实测）：

- `--apply` 前会检查目标 ISO 是否正被 `Mount-DiskImage` 挂载：**若已挂载则拒绝写入**
  （防止误把补丁写到通常挂载在 `D:` 的原始 ISO 上）；写前还会逐段校验"当前字节 SHA-256 ==
  计划里的旧 SHA-256"，任何一段不符立即中止、不写任何字节。
- 同一份清单对**原始 ISO** 生成的计划，与对"已回滚副本"重新 apply 生成的新字节 SHA-256
  完全一致（`plan-2-from-original.json` vs `journal-2.json`，见 §6.6），补丁可重复构建。

### 2.3 `data/patch-test/rebuild-test-iso.ps1` —— 一键重建补丁测试 ISO

```powershell
# 删掉旧副本 -> 从原始 ISO 复制新副本 -> 校验副本哈希 -> 依次 apply manifest-1/2 -> 打印最终 SHA-256
powershell -ExecutionPolicy Bypass -File data/patch-test/rebuild-test-iso.ps1

# 只打"补丁 1"（等长系统消息，结构安全，适合 RPCS3 启动冒烟测试）
powershell -ExecutionPolicy Bypass -File data/patch-test/rebuild-test-iso.ps1 -Only 1
```

---

## 3. 技术细节

### 3.1 PS3 ISO 的 UDF 2.50 结构（`tools/iso_patch.py` 自解析，无第三方依赖）

原 ISO 为 **UDF 2.50（Metadata Partition）**（VRS 中为 `NSR03`），关键结构（数值均为实测）：

| 结构 | 位置/取值 |
| --- | --- |
| AVDP（anchor） | ISO LBA 256（`0x0200`），tag checksum 有效 |
| 主 VDS | LBA 32 起 16 扇区（PVD/PD/LVD/USD…）；备份 VDS LBA 64 |
| PD 物理分区 | partition start **LBA 352**、长度 **6,294,527 扇区**（≈12 GiB） |
| LVD partition maps | map0 = 物理分区（partnum 0）；map1 = **Metadata Partition**（UDF 2.50） |
| Metadata Partition Map | metadata file lbn=0、mirror lbn=6,294,496（=分区尾）、bitmap=0xFFFFFFFF、alloc unit 32 |
| Metadata File FE | 分区相对 lb 0 → ISO 绝对偏移 **720,896**；其数据区 320 个块 @ ISO 绝对 LBA 384（=分区相对 lb 32，ISO 偏移 786,432） |
| FSD | 元数据分区 lb 0（4096 B） |
| 根目录 ICB | FSD 偏移 400 的 long_ad：lb=2、partref=1（元数据分区） |

实现中踩到的坑（都已处理）：

1. **Metadata Partition**：FE/目录数据在元数据分区里，逻辑块要经"Metadata File 的 extent 列表"
   映射到物理 LBA；文件数据 extent 仍在物理分区（short_ad/long_ad 的 `partition_ref` 为 0）。
2. **FID 文件名是 CS0 压缩串**：`FileIdentifier` 首字节是压缩 ID（8=8 位字符），且文件名以
   dstring 形式无结尾 0；直接当裸字节匹配会差 1 字节。
3. **tag location** 是描述符所在逻辑块号，可用来判定 FE/FSD 是否读对。
4. FSD 里 `RootDirectoryICB` 在偏移 400；EFE/FE 的 `InformationLength` 分别在偏移 56
   （FE）/56（EFE `InformationLength` + 64 处 `ObjectSize`）。
5. 直接写 ISO 文件偏移不会破坏 UDF 元数据：只要**文件大小和 extent 不变**，只改文件数据区
   的字节，Windows/RPCS3 看到的仍是同一个合法 UDF 卷。

### 3.2 LINKDATA.BIN / LINKDATA.IDX 在 ISO 中的位置（实测 + 交叉验证）

```
LINKDATA.BIN : ISO 绝对偏移 265,601,024（0xFD4C000），7 段 extent，但首尾相接完全连续，
               总长 7,120,169,216 B，末字节 = 7,120,169,216 + 265,601,024 - 1
LINKDATA.IDX : ISO 绝对偏移 7,385,772,032（0x1B839F000），1 段，759,840 B
               （BIN 末尾与 IDX 之间有 1,792 B 对齐空隙）
```

- 交叉验证方法：用本工具按解析出的 extent 从 ISO 直读，与 Windows 挂载卷 `D:` 上的文件比对：
  BIN 在 0%、13%、37%、50%、72%、91%、99.9% 处各取 1 MiB，SHA-256 全部一致；IDX 全量一致。
- 也做了"ISO 直读 == 挂载卷读回"的双向验证（补丁后）。

### 3.3 为什么不能字节级复现原 zlib 流

试过 `level 1..9 × memLevel 8/9 × strategy(default/filtered/RLE/HUFFMAN_ONLY)` 全矩阵，
没有任何组合能复现原条目的 zlib 字节流，说明原压缩器不是标准 zlib 参数（应为厂商定制
deflate）。这不影响补丁：**解压器只认 zlib 格式，不要求压缩器一致**；我们只保证
`decompress(repack(x)) == x`，并用 `level=9/memLevel=9` 尽量把重压后体积压小。

---

## 4. 空间约束：翻译文本变长后放得下吗？

### 4.1 硬约束（原始 ISO 是"写满"的）

- **ISO/UDF 分区**：全部 263 个文件（`PS3_GAME/USRDIR/` 下 EBOOT、LINKDATA、bgm 37 个、
  movie 若干、TROPDIR、ICON/PIC 等，合计 12,890,092,960 B）几乎填满分区；加上元数据
  （metadata file 655,360 B + FE 块等）后，把所有已分配 extent 合并计算，分区内未分配空隙
  只有 **440,928 B（0.42 MiB）**，最大单块 **63,488 B**（`data/patch-test/free-space.json`）。
  → **不能扩大 LINKDATA.BIN**（改 UDF FE 的 InformationLength + 新增 extent 也没有连续空间）。
- **LINKDATA.BIN 内部**：23,745 条按 offset 排序无重叠；对齐空隙共 6,704 处、合计
  **0.84 MiB、单块最大 252 B**；最后条目 `end == 7,120,169,216`（尾部闭合）。→ 没有
  "把变大条目塞到尾部/空隙"的实用空间。
- **LINKDATA.IDX 固定 759,840 B（23,745×32 B）**，可原位改写任意 32 B 记录（已实测）。

结论：补丁必须在"BIN 大小不变"框架内完成。幸好有下面两个免费的腾挪手段。

### 4.2 腾挪手段一：`compressed=0`（原样存放）的文本条目 → 转分块 zlib

`tools/repack.py --space-report` 对已知文本条目（`data/analysis/text_inventory.json` 中
system_ui/story_scene/text_other + 扫描范围外的已知文本条目）实测（`data/patch-test/space-report.json`）：

| 条目 | 原 stored (B) | 转分块 zlib 后 stored (B) | 可增长空间 (B) | 可增长比例 |
| ---: | ---: | ---: | ---: | ---: |
| #1（系统/UI 消息表） | 782,448 | 173,312 | **609,136** | **77.9%** |
| #3（剧情场景容器，含嵌套 zlib） | 46,604 | 45,824 | 780 | 1.7% |
| #4（剧情文本） | 4,868 | 1,792 | 3,076 | 63.2% |
| #21368（剧情文本容器） | 25,104 | 10,240 | 14,864 | 59.2% |
| #22370（剧情文本容器） | 21,912 | 9,472 | 12,440 | 56.8% |
| #16732 / #17039…/ #17309 等 | 3.9–9.7 KB | 1.4–3.1 KB | 约 2.5–6.6 KB | 58–68% |

小结论：**纯文本原样条目转压缩后余量巨大**，翻译变长基本无忧；像 #3 这种"文本只是嵌套
zlib 流里一小部分、外层条目本身没压缩过"的容器，只有 1.7% 余量（780 B），需要看译文净变化。

### 4.3 腾挪手段二：重压缩本身的盈亏（对已是 `compressed=1` 的条目）

- **全量 11,426 条非空压缩条目**（`repack_verify_all.json`）：全部往返一致；
  `repack_stored_total 6,662,543,232 B` 比 `orig_stored_total 6,676,805,760 B`
  **净省 14,262,528 B（−0.213%）**；单条最大正增长 +29,312 B（条目 #321），
  按百分比最坏 +6.67%（出现在极小条目上，绝对量 < 1 KiB）。
- 200 条随机抽样：合计 −251,392 B（−0.101%），最坏 +2.05%（+5,248 B，条目 #15711）。
- 指定类型（纹理 #7、模型/大文件 #915/#826/#311/#319 等 9 条）：全部往返一致，合计 −159,232 B。
- 说明：这些数字是"重新压缩未修改内容"的净收益，可作为方案 B（BIN 整体重排）的预算；
  对单条已压缩条目来说仍可能变大约 0.0–0.5%，不能单独指望它给该条文本腾空间。

→ 对已压缩条目，逐条重压的净收益接近 0（±0.2%），**不能指望它给单条文本腾出多少空间**；
但全量看是正收益，可作为 §5 方案 B"BIN 整体重排"的预算来源。

---

## 5. 条目变大的三种处理（按推荐顺序）

### 方案 A（首选，已实现）：同槽位原位替换 + 必要时 raw→zlib

- 适用：新 stored ≤ 原条目槽位（下一条目 offset − 本条 offset）。
- 文本条目优先用 `keep_compression:false` 转分块 zlib（见 §4.2 表格）；不增长或译文变短的
  也可以保持原样 `raw`。
- 操作：`--dry-run` 确认 `放置=inplace`、`可写=是` → `--apply`。
- 风险：IDX 记录（offset 不变、stored/inflated/compressed 变化）与游戏加载器对两种格式都支持
  （非空条目中：`compressed=0` 1,036 条、`compressed=1` 11,426 条，另 11,283 条空条目），
  转换格式理论上透明；**仍需 RPCS3 实测**。

### 方案 B（整包增长的兜底，未在原型实现，步骤已给出）：LINKDATA.BIN 整体重排，文件大小不变

当"所有条目的新 stored 之和"仍 ≤ `7,120,169,216`（对齐后）时，可以重排整个 BIN：

1. 对全部 23,745 条：空条目保持空；其余按 §2.1 重压（未修改条目可用原 stored 直接拷贝，
   修改条目用新 stored；`compressed` 标志按新格式写）。
2. 从 offset 0 开始按 `0x80` 对齐顺序排布，生成新 `offset` 列表；记录每条新 `(offset, inflated,
   stored, compressed)`，并校验 `Σ align_up(stored) ≤ 7,120,169,216`（差额用 0 填充尾部）。
3. 生成新 IDX（759,840 B，原地可写）与新 BIN（7,120,169,216 B）。
4. 把新 BIN 整体写回 ISO 的 BIN 区间（`265,601,024` 起 7.12 GB，正好覆盖原 BIN 的 7 段连续
   extent）→ **UDF 元数据完全不动**（文件大小/extent 不变）。
5. 验证：重新挂载读回 → 逐条按新 IDX 解压 → 与"期望条目内容"SHA-1/SHA-256 比对；未修改条目
   与 `data/extracted/*.bin` 全量比对；`data/patch-test/diff_iso.py` 确认 ISO 其余字节不变。
6. 预算估计：全量重压净收益 **14.26 MB（−0.213%，实测）** + 文本条目 raw→zlib 收益
   （如 #1 省 609 KB），合计可吸收**约 20 MB 级的翻译膨胀**（≈压缩后 stored 增长；文本压缩比
   实测约 2.5~4.5:1，约合 50–90 MB 原文 UTF-8 增量）；若不够则只能方案 C。
7. 代价：写 7.12 GB（SSD 约 1–2 分钟）；需额外 7.12 GB 临时空间存放新 BIN。

### 方案 C（最后手段）：重建整个 ISO

只有当 LINKDATA.BIN 必须**变大**（方案 B 的总预算也不够）时才需要。注意：

- 原盘 UDF 分区无连续空闲（§4.1），不能在 ISO 尾部随便追加文件；必须重排/重建文件系统。
- Windows/跨平台可用工具（来源已记录）：
  - `makeps3iso`（Estwald PS3ISO utils，Windows/Linux/macOS 构建）：
    <https://github.com/cualquiercosa327/ps3iso-utils> 、
    <https://github.com/bucanero/ps3iso-utils/releases>；
  - `PS3 ISO TOOLS`（Windows 图形工具，psXtools 社区）；
  - Linux 下 `mkisofs/genisoimage`（UDF 1.02/2.01）或 `xorriso`（libisofs，UDF 2.01）。
- **风险**：这些工具重建出的文件系统多为 ISO9660/Joliet 或 UDF 2.01，与原盘 UDF 2.50 并不
  相同；PS3 实机/RPCS3 对两者的兼容性需实测（RPCS3 对文件夹格式和 ISO 都支持，文件夹
  方式见 §7）。因此能原位就别重建。
- 重建步骤：解出原始 ISO 全部文件到文件夹（保留 `PS3_DISC.SFB` 与 `PS3_GAME/` 的相对位置）
  → 替换 `LINKDATA.BIN/IDX` → `makeps3iso <folder> <out.iso>` → 用本工具 `--verify-iso`
  和新 ISO 挂载比对文件内容 → RPCS3 启动测试 → SHA-256 记录。

---

## 6. 验证记录（本机实测）

测试环境：Windows（PowerShell 7），Python 3.15（`py -3`），原始 ISO 只读（从未写入），
测试在副本 `data/patch-test/game-patched.iso`（12,891,914,240 B）上进行。

### 6.1 基准哈希

| 项目 | SHA-256 |
| --- | --- |
| 原始 ISO | `4EC35F9DE78D0CFBE9171D6CEA692F3C7748C46B173F9EACB70E80692089310D` |
| ISO 副本（复制后） | 同上（逐字节一致，`data/patch-test/hashes.txt`） |
| 原始 `LINKDATA.IDX` | `2028F2DF9BA58BF6C9CE0F83915E9FE64F56064E6023815047B99825CAD8542C` |
| 原始 ISO 复查（补丁测试后） | 仍为 `4EC35F9D…9310D`（`data/patch-test/hash-recheck.txt`）→ 原始 ISO 未被改动 |

### 6.2 重压缩往返验证

- `py -3 tools/repack.py --self-test`：127 个合成用例（0/1 字节、块边界 ±1、多块、全零、
  随机、中英混排文本）全部往返一致。
- 随机 50 条：50/50 往返一致（`repack_verify_sample50.json`，重压合计 −92,288 B）。
- 随机 200 条：200/200 往返一致（`repack_verify_sample200.json`，合计 −251,392 B，均值 −0.101%，
  最坏 +2.05%）。
- 指定类型 9 条（纹理 #7、小条目 #2/#5/#9/#10、大文件 #915/#826、0x100000 块条目 #311/#319）：
  9/9 往返一致，合计 −159,232 B（`repack_verify_types.json`）。
- 全量（11,426 条非空压缩条目，约 10 分钟）：**11,426/11,426 往返一致，0 失败**；解压总量
  10,390,979,270 B；`orig_stored_total=6,676,805,760`、`repack_stored_total=6,662,543,232`，
  净省 14,262,528 B（−0.213%）；单条 delta 范围 −202,112 … +29,312 B
  （`data/patch-test/repack_verify_all.json` / `repack_verify_all.log`）。
- 说明：原样条目（`compressed=0`，如 #1/#4/#22894）不需要 zlib 往返，脚本会跳过并提示。

### 6.3 补丁 1：系统消息等长替换（raw 原位，不改 IDX）

- 修改内容：条目 #1 中 `データのダウンロードに失敗しました。`（54 B，出现 2 次）→
  `下载数据失败，请检查网络连接是否正常`（54 B）。
- **当前保留的测试镜像 `data/patch-test/game-patched.iso` 就是这个状态**（仅补丁 1，
  结构安全，适合 RPCS3 冒烟测试）：SHA-256 =
  `3BB52E0353908BC65CFE0FA989C03D590AE4206C294987F6ABB6E2FEDC7AF5E8`；
  最近一次挂载校验见 `verify-result-patch1.json`（`ok=True`，卷 `PS3VOLUME`/UDF/Healthy，
  IDX 未变、条目 #1 读回 SHA-256 匹配）。
- 计划：1 段写入，`ISO offset=266,039,040`（`0xFDB6F00` = BIN 起始 265,601,024 + 条目 offset
  438,016），长度 782,448，新旧 SHA-256 见 `plan`/`journal`。
- 挂载副本（`mount-result-1.json`）：
  - 卷 `PS3VOLUME`/UDF/Healthy，大小 `12,891,912,192`，`LINKDATA.BIN` 大小仍 `7,120,169,216`；
  - 读回条目 #1 区间 SHA-256 = `c35e2bb3…7de86` = 期望值；
  - 条目前后 4 KiB 邻区 SHA-256 = 原值；`LINKDATA.IDX` SHA-256 = 原值（未动）。
- 结论：**"改文本 → 写 ISO 原位 → 挂载读回"成立**。

### 6.4 补丁 2：重压缩 + 改 IDX（文本变长，同槽位）

- 修改内容：
  - 条目 #1：在补丁 1 基础上追加 4,095 B 合成中文（模拟译文变长）→ 解压后 786,543 B；
    转分块 zlib 后 stored 173,696 B（原槽位 782,448 B，**余量 608,752 B**）。
  - 条目 #4：一条剧情台词等长替换（60 B 日语 → 60 B 中文）+ 追加 2,046 B 合成中文 →
    解压后 6,914 B；转分块 zlib 后 stored 1,920 B（原槽位 4,868 B）。
  - 注：追加的合成文本会破坏文本容器内部偏移表，仅用于验证技术链路；真实翻译构建时由文本
    容器工具保证结构自洽。
- 计划：6 段写入 = 2 段 BIN 条目 + 4 段 IDX 差异；`--apply` 前逐段校验旧 SHA-256 通过。
- 挂载副本（`mount-result-2.json` / `mount-result-final.json`）：
  - 卷/文件大小同上，仍可正常挂载；
  - 挂载读回条目 #1 的 173,696 B stored 数据 → 解压后 SHA-256 = `eb7f3700…`（期望），
    中文消息出现 2 次、旧日文 0 次、追加合成文本存在；
  - 挂载读回条目 #4 的 1,920 B stored → 解压后 SHA-256 = `abf4c65e…`（期望）；
  - 挂载读回 IDX SHA-256 = `7be16d84…`（期望）；与原始 IDX 比较，**只有条目 1、4 的 32 B 记录变化**：
    - #1：`(438016, 782448, 782448, 0)` → `(438016, 786543, 173696, 1)`
    - #4：`(1274624, 4868, 4868, 0)` → `(1274624, 6914, 1920, 1)`
  - `LINKDATA.BIN` 直读（按 UDF extent）与挂载卷读回内容互相一致。
- ISO 其余部分：`data/patch-test/diff-result.json` 用 4 KiB 粒度比较"补丁副本 vs 原始 ISO"：
  - BIN 共约 174 万个 4 KiB 块，差异 45 块，**全部落在补丁的 2 个条目区间内**
    （44 块 = 条目 #1 的 173,696 B 覆盖范围±首尾边界块，1 块 = 条目 #4 的 1,920 B；
    边界块因补丁区间非 4 KiB 对齐而"部分相交"）；区间外差异 **0**；
  - IDX 差异仅 1 个 4 KiB 块（就是条目 1/4 的记录所在块）；
  - `EBOOT.BIN`、`PARAM.SFO`：0 差异；文件大小全部不变。

### 6.5 回滚验证

1. `--undo journal-2.json`（6 段）→ `--undo journal-1.json`（1 段）；
2. `data/patch-test/verify_rollback.py`：副本 BIN/IDX 与原始 ISO **逐字节一致**
   （`rollback-verify.log`：`diff_4k_blocks=0`，`ROLLBACK_VERIFY ok = True`）；
3. 之后重新 `--apply` 两个 manifest，恢复补丁状态，`mount-result-final.json` 复验通过。

→ 回滚方案可靠：**原始 ISO 不动 + 副本可随时回滚/重建**；journal 里保存了被改动区域的原始
字节（base64），不依赖 12.9 GB 备份也能撤销。

### 6.6 失败保护与可重复性

- **放不下时拒绝写入**：用 `manifest-notfit.json`（把变长后的条目 #1 强制以 raw 存放）
  对原始 ISO 做 dry-run → 报告"新 stored 786,543 > 槽位 782,592，可写=否"，0 段写入；
  `--apply` 直接拒绝并提示改用重建 ISO 方案（`plan-notfit.json`）。
- **误写原始 ISO 的保护**：对已挂载的原始 ISO 直接 `--apply` → 被安全阀拒绝
  （"目标 ISO 当前已被挂载…"），未写任何字节。
- **可重复构建**：用同一 `manifest-2.json` 对原始 ISO 生成的计划
  （`plan-2-from-original.json`）与之前实际写入副本的 journal（`journal-2.json`）对比，
  2 段 BIN 写入的新 SHA-256 完全一致（`b0601f99…`、`22dfc029…`）。

---

## 7. 人工 RPCS3 测试步骤（本机未安装 RPCS3）

> 本机未发现 RPCS3（`Get-Command rpcs3` 无结果、常见安装目录不存在），以下步骤供人工执行。

1. **准备 RPCS3**：下载 <https://rpcs3.net/download>（Windows 版），首次启动按提示安装
   PS3 固件（`PS3UPDAT.PUP`，需自备）；图形/音频/CPU 设置默认即可（本作 BLJM61347 兼容性
   请查 RPCS3 官方兼容列表）。
2. **准备测试镜像**（二选一）：
   - **ISO 方式**：直接把 `data/patch-test/game-patched.iso`（机制验证版）复制到任意目录，
     RPCS3 → `File → Boot Game` → 选择该 ISO。
   - **文件夹方式**（改动更直观、无需处理 ISO）：先把补丁打到 ISO 副本（如 `-Only 1`），
     `Mount-DiskImage` 挂载该副本，把卷内全部内容复制到一个文件夹（文件夹根目录下要有
     `PS3_GAME\` 和与之同级的 `PS3_DISC.SFB`）→ RPCS3 `Boot Game` 选择该文件夹。
     注意挂载卷本身只读，不能直接往里写，所以要先在 ISO 层打补丁再解出文件夹。
3. **冒烟测试（补丁 1 内容，结构安全）**：进入游戏 → 标题画面 → 打开存档/读档界面或
   触发与"下载数据失败"相关的系统提示（原日文 `データのダウンロードに失敗しました。`）→
   预期看到中文：`下载数据失败，请检查网络连接是否正常`。
4. **观察点**：
   - 游戏能否进入标题并开始新游戏（说明 LINKDATA 读取正常）；
   - 系统消息/菜单文字是否显示中文而非乱码/方块（字库问题见 `docs/04-font-analysis.md`，
     当前项目策略是复用日文字形，可能出现缺字）；
   - RPCS3 日志（`View → Log`）是否有 `cellFs`/`LINKDATA` 读取错误；
   - 补丁 2 的条目 #4 追加了合成数据，**若进入对应剧情场景崩溃属预期**（结构被人为破坏）；
     正式的启动冒烟测试建议用"只打补丁 1"的副本（复制原始 ISO 后仅 `--apply manifest-1.json`）。
5. **记录**：截图、RPCS3 版本、日志片段；通过后即可作为"封装/补丁链路可用于成品构建"的依据。

---

## 8. 已知限制与后续工作

1. **文本容器内部结构**（消息表头部偏移表、LX 文本块布局、嵌套 zlib 文本块）由文本格式/翻译
   工具负责更新；本工具只保证"给定完整的新条目解压内容 → 正确回封装 → 正确写入 ISO"。
   对 #3/#22000 这类"文本在嵌套 zlib 流里"的条目，需要**两级流程**：改内层文本 → 重压内层
   zlib → 重组条目 → 再走本工具重压外层并补丁。
2. **已压缩条目的增长余量≈0**：若译文变长导致某同槽位放不下，需走 §5 方案 B（BIN 整体重排，
   预算约 20 MB 级）或方案 C（重建 ISO）。原型未实现 B/C。
3. **grow-bin（扩大 BIN + 改 UDF FE）未实现**：理论上可在 ISO 分区空闲处追加 extent 并改
   Metadata File 的 FE（InformationLength/lb_recorded/AD 表 + 重算 tag CRC-16/checksum），
   但实测分区内没有足够连续空闲（§4.1），故不做。
4. **RPCS3 兼容性未实测**（本机无 RPCS3）。格式层面：原盘同时存在 raw/zlib 两种条目，转换
   格式应被加载器接受；但最终需人工按 §7 验证。
5. `--apply` 是"先全量校验旧 SHA-256，再逐段写"。若写入过程被中断（断电/杀进程），可用
   journal 回滚或直接重新复制原始 ISO 再打补丁（原始 ISO 永远只读）。
6. 校验采用 4 KiB/段级 SHA-256；如需"整 ISO 逐字节一致"级别的最终发布校验，建议构建完成后
   计算并记录最终 ISO 的 SHA-256（12.9 GB，约 1–2 分钟）。

---

## 9. 测试产物清单（`data/patch-test/`）

| 文件 | 说明 |
| --- | --- |
| `game-patched.iso` | 原始 ISO 的副本（12.9 GB），当前状态 = **仅补丁 1**（等长系统消息替换，结构安全，适合 RPCS3 启动冒烟测试）；补丁 1+2 的完整验证记录见 `mount-result-2/final.json`、`journal-2.json`，可用 `rebuild-test-iso.ps1` 重建任意组合 |
| `make_test_data.py` | 生成测试用修改条目 + `manifest-1/2.json` 的脚本 |
| `entry1_raw_mod.bin` / `entry1_zipped_mod.bin` / `entry4_zipped_mod.bin` | 测试用"修改后解压内容" |
| `manifest-1.json` / `manifest-2.json` | 补丁 1/2 的条目修改清单 |
| `plan-1.json` / `patch-plan.json`、`journal-1.json` / `journal-2.json` | 补丁计划与回滚日志（含原始字节） |
| `plan-2-from-original.json` / `plan-notfit.json` / `manifest-notfit.json` | 失败保护/可重复性验证的计划（从原始 ISO 生成，只读） |
| `mount_verify.ps1` / `mount-jobs-1.json` / `mount-jobs-2.json` / `mount-result-*.json` | Windows 挂载校验脚本与结果 |
| `mount-jobs-patch1.json` / `expected-patch1.json` | 当前副本（仅补丁 1）的挂载校验作业与期望值 |
| `readback-2/` / `readback-final/` | 挂载后读回的字节（供 Python 复核/解压） |
| `diff_iso.py` / `diff-result.json` | 补丁副本 vs 原始 ISO 的逐字节差异报告 |
| `verify_rollback.py` / `rollback-verify.log` | 回滚后一致性校验 |
| `repack_verify_*.json` / `repack_verify_all.json` | 重压缩往返验证统计 |
| `space-report.json` / `text_entries.json` | 文本条目可增长空间统计 |
| `udf-file-list.json` | ISO 内全部 263 个文件的 UDF extent 清单 |
| `free-space.json` | UDF 分区内未分配空隙统计（0.42 MiB，最大块 63,488 B） |
| `summary.json` | 本次任务全部关键结论/哈希/统计的机器可读汇总（供后续构建核对） |
| `hashes.txt` / `hash-recheck.txt` / `hashes-final.txt` | 原始 ISO / 副本哈希记录（多次复查原始 ISO 未变；含最终测试镜像 `3BB52E03…`） |
| `rebuild-test-iso.ps1` | 一键从原始 ISO 重建补丁测试副本（含副本哈希校验） |
| `udf_probe*.py` / `mount-jobs-*.json` 等 | 调试/探索脚本（可删） |
