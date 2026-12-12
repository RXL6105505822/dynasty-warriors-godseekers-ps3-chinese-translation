# 07 文本回写 / XL 重建 / ISO 补丁链路（rebuild + build_patch）

本文记录「译文覆盖表 → 重建 XL 文本表 → 递归重建容器 → 重压缩 → 写入 ISO 副本 → 三重验证」
链路的接口、实现规则、真实译文 v1 的修改清单与验证数据、限制与复现命令。

**当前状态：已打通并用真实译文跑完 v1 全流程（写入 + 挂载校验 + ISO 直读校验 + 回滚校验全部通过）。**

| 项目 | 值 |
| --- | --- |
| 补丁镜像 | `data/patch2/game.zh-v1.iso` |
| 镜像大小 | 12,891,914,240 字节（与原始 ISO 完全一致） |
| 镜像 SHA-256 | `4f67cd777299e72a2d570992149c090a97b11912f2ba4eb3883029c99880325b` |
| 原始 ISO（只读）SHA-256 | `4ec35f9de78d0cfbe9171d6cea692f3c7748c46b173f9eacb70e80692089310d`（补丁前后哈希一致，未被改动） |
| 修改条目数 | 24（#1 + 23 个剧情条目） |
| 译文覆盖行数 | 9,927 |
| payload 总大小 | 859,020 → 816,136 字节 |
| BIN 内 stored 总大小 | 859,020 → 216,128 字节（45 段写入 / 216,298 字节） |
| 验证报告 | `data/patch2/verify-zh-v1.json` |
| 工具 | `tools/rebuild.py`（回写/重建）、`tools/build_patch.py`（重压缩/打补丁/验证） |

---

## 1. 输入接口：覆盖表（patch_map）

由翻译流水线产出，`tools/rebuild.py` 与 `tools/build_patch.py` 直接读取，无需二次转换。

```json
{
  "entry": 1,
  "overrides": [
    {"path": [0, 5], "row": 123, "field": 0,
     "text": "最终 UTF-8 文本（可含真实 ESC 控制字符 \\u001b，也可含 \\n）"}
  ]
}
```

| 字段 | 含义 |
| --- | --- |
| `entry` | LINKDATA 条目号（本作 0–23744）。工具会校验与目标 payload 一致（可用 `--allow-entry-mismatch` 关闭）。 |
| `path` | `tools/parse_text_container.py` 的 `Node.path`。条目 #1 的 6 张表是 `[0,0]`…`[0,5]`；`DataTable→内层 chunked-zlib→LX` 的表是 `[0,"zlib"]`；`DataTable→27×LX` 的表是 `[0]`…`[26]`。 |
| `row` | 该表 `walk_rows()` 的行号（0 起）。 |
| `field` | 行内 cell 列索引（`walk_rows()` 的 cells 下标），必须对应 `StringPointer` 列（opcode `0x00`）。#1 的 6 张表 opcodes 都是 `(0x00,)` → 恒为 `0`；`[0x01,0x00]` 表（#21268–21287）是 `1`；`[0x02×5,0x00]` 表（#4/#21368/#22370）是 `5`。 |
| `text` | 最终 UTF-8 文本，直接 `encode('utf-8')` 写字符串池。允许 ESC 控制字符（`\u001bC4`/`\u001bR`/`\u001bPL`…）、`%s`/`%d`、`\n`。允许空串（表示空文本）。**禁止 NUL（0x00）**。也接受 `text_b64`（base64 的 UTF-8 字节）。 |

规则：**未出现在 overrides 的行，字符串逐字节保持原样**（工具自检强制校验）。

真实译文示例（entry1 block0）：

```json
{"path":[0,0],"row":0,"field":0,"text":"使用“PlayStation™Network”\n上傳／下載存档数据，\n即可共享游戯進度…"}
{"path":[0,4],"row":628,"field":0,"text":"\u001bC4%s\u001bR已学会！"}
```

> 译文用字为「日文字库已有汉字（繁体/日式字形）」，依据是 `docs/04-font-analysis.md`：
> 游戏渲染使用内置 UTF-8 字符表（JIS 系字形），不新增字库时只能用表中已有字符写中文；
> 是否缺字/显示异常需要 RPCS3 实测（见 §7.2）。

---

## 2. 回写实现（`tools/rebuild.py`）

### 2.1 支持的容器链（自动递归，来自 `parse_text_container.parse_payload`）

```
payload
  = DataTable          u32 count; count×{u32 offset,u32 size}; 子项按 4 字节对齐
      = XL(LX19) 表     16B 头 + 列类型 + 行数组 + NUL 结尾字符串池
      = chunked-zlib    u32 chunk_size/chunk_count/total + stored[] + 0x80 对齐的块
      = DataTable       可多层嵌套（#1 = DT→DT→6×XL；#21368 = DT→27×XL）
      = RAW             其它二进制资源，原样保留
```

判定顺序与 `parse_payload` 一致（XL → DataTable → chunked-zlib → RAW）；覆盖路径只允许落在 XL 表上。
`DataTable→内层 chunked-zlib→LX` 的情况（#21268–#21287）会先解压内层、重建 LX、再按原
chunk_size 重新分块压缩，并校验解压往返一致。

### 2.2 XL 表重建规则

1. 行数组原样复制，只改 `StringPointer` 列（u32 大端）；
2. 字符串池按**行序**重建：
   - 未覆盖行：按原指针取原文（NUL 结尾），**同指针的未覆盖行保持共享**；
   - 覆盖行：写 `text.encode('utf-8') + b"\x00"`；
   - `0xFFFFFFFF` 空指针保持不动；越界指针/指向行数组的异常指针保持原始数值（本作 #1 全部为合法指针）；
3. `StringPointer` 的基准是 **`data_offset`**，因此新指针 = `sets×width + 池内偏移`
   （即行数组之后；这一点是回写的第一处坑，见 §10 踩坑记录）；
4. `block_size` 字段 = 新块长 `& 0xFFFF`（>64 KiB 时按 u16 截断，与游戏原行为一致；
   权威长度由父 DataTable 的 size 决定）；
5. `version/types/sets/width/table_offset/data_offset` 不变。

### 2.3 DataTable 重建规则

- 子项新 offset 从 `align4(4 + 8×count)` 起，逐个 `align4` 排布；
- 子项 size = 子项新长度；
- 容器总长 = `align4(最后一个子项结束位置)`；
- 该规则对**全部 2,170 个原始容器采样验证 100% 成立**（含 #1 的 1 子项 wrapper 与 6 子项内层容器）。

### 2.4 内层 chunked-zlib 重压缩

`chunk_size` 沿用原值（本作恒为 0x10000），`chunk_count`/`total` 重算；
每块 `u32 zlib_len + zlib 流`（若压缩后不小于原长则整块原样存放，与原逻辑一致）；
块间及表头后按 0x80 对齐；重建后再次解压并与新 LX 字节逐字节比对。

### 2.5 最外层 wrapper

条目 #1 的根就是一个 `count=1` 的 DataTable（`{u32 1, u32 0x0C, u32 payload_len}`），
由 §2.3 的通用规则自动重建。工具自检会确认：根为 DataTable、count=1、首子项 offset=0x0C、
size = payload_len − 0x0C。

### 2.6 自检项（每次回写自动执行，失败即非 0 退出）

| 检查 | 内容 |
| --- | --- |
| `tree_same` | 新 payload 重新解析后节点树（路径+类型）与原树同构 |
| `parse_payload_ok` | 重新用 `parse_text_container.parse_payload` 解析无异常 |
| `xl_header_ok` | 每张表 version/types/sets/width/table_offset/data_offset 不变；block_size == 新块长 & 0xFFFF |
| `text_overrides_ok` | 每个覆盖行文本 == 覆盖文本（逐字节） |
| `text_untouched_ok` | 每个未覆盖行文本 == 原文（逐字节） |
| `nontext_cells_ok` | 非文本列数值不变 |
| `untouched_tables_identical` | 未被覆盖的 XL 表字节完全不变 |
| `container_ok` | 所有 DataTable 的 offset 满足 align4 规则、长度 == `align4(末尾)` |
| `wrapper_ok` | 最外层 wrapper 结构正确 |
| `overrides_consumed` | 覆盖表条数与实际落地条数一致 |
| `zlib_wrapper_ok` | 每个内层 chunked-zlib 可解压且长度与内容一致 |

### 2.7 CLI / Python API

```bash
# 生成合成覆盖表（确定性，含 token/长段落/多行/空串）
py -3 tools/rebuild.py --entry 1 --gen-synthetic data/patch2/overrides-synth.json

# 只自检、不写文件
py -3 tools/rebuild.py --entry 1 --overrides data/translation/patch_map_entry1_entry1.json --dry-run

# 回写并输出新 payload + 报告
py -3 tools/rebuild.py --entry 1 --overrides <patch_map.json> \
    --out data/patch2/zh/00001_new.bin --report <report.json>

# 内层 chunked-zlib 递归用例
py -3 tools/rebuild.py --entry 21268 --gen-synthetic data/patch2/overrides-synth-21268.json \
    --out data/patch2/test/entry21268_new.bin
```

```python
import rebuild
new_payload, report = rebuild.apply_overrides(
    payload_bytes, overrides_list, entry=1, meta={"entry": 1})
# report["checks"] 为上面所有自检项；report["ok"] 为总结果
```

退出码：0=成功；2=覆盖表校验失败；3=自检失败；1=其它错误。

---

## 3. 打补丁实现（`tools/build_patch.py`）

### 3.1 存储形态选择（raw vs 分块 zlib）

对每个条目分别计算「原样存储」与「分块 zlib 存储」的 stored 大小，**取较小的那个**：

- #1：`782,448 → 752,100`（payload）→ 分块 zlib `172,672`（远小于原槽位 782,592）；
- 剧情小条目（#21268–21287 等）：payload 本身接近随机（内层已有 chunked-zlib），
  重压缩反而变大（如 1,164 → 1,280），因此**保持原样存储**（compressed=0），stored = payload。

> 这也顺带规避了 `tools/iso_patch.py` 的一个原型限制：它的 `build_plan` 在「新 stored > 旧 stored」
> 时只读取了旧 stored 长度的 `old_data`，apply 阶段按新长度校验会失配（见 §7.5）。
> 当前策略下 24 个条目新 stored 均 ≤ 旧 stored，`iso_patch` 的 manifest/`--apply` 可正常使用。

### 3.2 单条目模式 / 批量模式

- 只有 1 个覆盖表文件 → 单条目模式：产物 `data/patch2/game.zh-entry1.iso`、
  报告 `verify-entry1.json`、journal `journal-entry1.json`；
- 多个文件 / 通配符 / 目录 → **批量模式**：一次生成 manifest（多条目），`iso_patch --apply`
  一次性写入，一个 journal，一份报告；默认产物 `data/patch2/game.zh-v1.iso` + `verify-zh-v1.json`。

两种模式共用同一套验证：挂载校验、ISO 直读校验、IDX 校验、回滚校验。

### 3.3 ISO 副本状态管理与回滚

- 原始 ISO 只以 `"rb"` 打开（复制并同时算源 SHA-256），所有写入只落在副本；
- `data/patch2/iso-state.json` 记录副本状态（源 SHA-256 / 是否已打补丁 / journal 路径）；
  再次运行（例如换覆盖表）时，若副本已打补丁会先用 journal `--undo` 回滚并校验 SHA-256
  等于原始 ISO，再打新补丁；`--recreate-iso` 可强制重新复制；
- 打补丁前用 `iso_patch` 的「旧内容 SHA-256」机制逐段校验，防止叠加/错位写入。

### 3.4 CLI

```bash
# 单条目（合成测试 / 单条目调试）
py -3 tools/build_patch.py --entry 1 --overrides data/patch2/overrides-synth.json

# 批量（真实译文最终镜像）
py -3 tools/build_patch.py --overrides "data/translation/patch_map_*.json" \
    --out-iso data/patch2/game.zh-v1.iso --report data/patch2/verify-zh-v1.json

# 只快速重打补丁（跳过挂载/回滚验证）
py -3 tools/build_patch.py --overrides "data/translation/patch_map_*.json" \
    --skip-mount --skip-undo

# 强制重新复制 ISO 副本
py -3 tools/build_patch.py --overrides ... --recreate-iso
```

产物：`zh/<entry>_new.bin`（新 payload）、`zh/<entry>_stored.bin`（BIN 内存储字节）、
`manifest-zh-v1.json`、`patch-plan-zh-v1.json`、`journal-zh-v1.json`、`zh/mount-jobs.json`、
`zh/mount-result.json`、`zh/readback/`（挂载读回的原始字节）、`verify-zh-v1.json`。

---

## 4. 真实译文 v1 修改清单

24 个条目、9,927 行覆盖；全部放得下（最小余量 116 字节）。

| 条目 | 覆盖行 | XL表/文本格 | payload 原→新 | stored 原→新 | 槽位 | 余量 | 存储形态 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| #1 | 9322 | 6/25311 | 782448→752100 | 782448→172672 | 782592 | +609920 | 分块zlib |
| #21268 | 10 | 1/256 | 1292→1164 | 1292→1164 | 1536 | +372 | 原样 |
| #21269 | 12 | 1/256 | 1292→1292 | 1292→1280 | 1536 | +256 | 分块zlib |
| #21270 | 10 | 1/256 | 1164→1164 | 1164→1164 | 1280 | +116 | 原样 |
| #21271 | 10 | 1/256 | 1164→1164 | 1164→1164 | 1280 | +116 | 原样 |
| #21272 | 10 | 1/256 | 1292→1164 | 1292→1164 | 1536 | +372 | 原样 |
| #21273 | 10 | 1/256 | 1292→1164 | 1292→1164 | 1536 | +372 | 原样 |
| #21274 | 10 | 1/256 | 1292→1164 | 1292→1164 | 1536 | +372 | 原样 |
| #21275 | 10 | 1/256 | 1164→1164 | 1164→1164 | 1280 | +116 | 原样 |
| #21276 | 10 | 1/256 | 1164→1164 | 1164→1164 | 1280 | +116 | 原样 |
| #21277 | 9 | 1/256 | 1164→1164 | 1164→1152 | 1280 | +128 | 分块zlib |
| #21278 | 10 | 1/256 | 1292→1292 | 1292→1280 | 1536 | +256 | 分块zlib |
| #21279 | 11 | 1/256 | 1292→1164 | 1292→1164 | 1536 | +372 | 原样 |
| #21280 | 10 | 1/256 | 1164→1164 | 1164→1164 | 1280 | +116 | 原样 |
| #21281 | 10 | 1/256 | 1292→1164 | 1292→1164 | 1536 | +372 | 原样 |
| #21282 | 10 | 1/256 | 1164→1164 | 1164→1164 | 1280 | +116 | 原样 |
| #21283 | 10 | 1/256 | 1292→1164 | 1292→1164 | 1536 | +372 | 原样 |
| #21284 | 10 | 1/256 | 1292→1164 | 1292→1164 | 1536 | +372 | 原样 |
| #21285 | 10 | 1/256 | 1292→1164 | 1292→1164 | 1536 | +372 | 原样 |
| #21286 | 10 | 1/256 | 1164→1164 | 1164→1164 | 1280 | +116 | 原样 |
| #21287 | 9 | 1/256 | 1164→1164 | 1164→1152 | 1280 | +128 | 分块zlib |
| #21368 | 183 | 27/516 | 25104→18992 | 25104→9600 | 25344 | +15744 | 分块zlib |
| #22370 | 197 | 27/526 | 21912→17068 | 21912→8704 | 22016 | +13312 | 分块zlib |
| #4 | 24 | 50/122 | 4868→4440 | 4868→1664 | 5120 | +3456 | 分块zlib |

备注：
- 「槽位」= 按 offset 排序的下一条目 offset − 本条 offset（最后一条到 BIN 末尾）；
- #21268–#21287 中部分条目原 stored = 1292、新 payload 1164：写回后 IDX 的 inflated/stored 同步更新为 1164；
- #21368/#22370/#4 的 payload 明显变小，是「去注音/去 ruby」的结果（译文直接写成正文，见 §7.2）。

---

## 5. 验证记录

### 5.1 合成覆盖测试（工具自测，单条目模式）

合成覆盖表 `data/patch2/overrides-synth.json`：**22 条 / 6 张表**，覆盖以下边界：

| 类型 | 条数 | 示例 | 目的 |
| --- | ---: | --- | --- |
| 简单中文 | 9 | `测试文本A` | 基础替换（含跨 6 张表） |
| %s/%d 占位符 | 6 | `测试%s效果文本` | 占位符保留 |
| ESC 颜色控制码 | 4 | `\x1bC1测试彩色文本\x1bR` | 真实 ESC 字节写入 |
| 多行 | 1 | `测试第一行\n测试第二行\n测试第三行` | 0x0A 保留 |
| 长段落 | 1 | 约 300+ 字节、含换行/标点/占位符 | 字符串池变长、容器扩长 |
| 空串 | 1 | `""` | 文本变短路径 |

结果（`data/patch2/rebuild-report.json` / `verify-entry1.json`）：
payload `782,448 → 781,620`；6 张表分别 `2513→1780 / 3038→2975 / 2073→1996 / 6087→6091 / 43612→43644 / 725051→725065`；
自检 **11 项全部通过**；重压缩 stored `782,448 → 173,056`（槽位 782,592，余量 609,536）；
ISO 副本挂载/直读/回滚验证全部通过，补丁副本 SHA-256 `ac06c618…a3581e`
（该合成测试镜像在 v1 产出后已删除以节省空间，报告 `verify-entry1.json` 保留）。

内层 chunked-zlib 递归用例（#21268，`DT → zlib → LX`）：5 条合成覆盖，payload `1292 → 1292`，
内部 LX `3080 → 3244`，重新分块压缩后整体 stored 不变，自检全部通过
（`data/patch2/test/rebuild-report-21268.json`）。

负例校验（全部按预期报错退出）：不存在的 path / row 越界 / field 不是 StringPointer 列 /
重复覆盖 / 文本含 NUL / 缺少 text / 覆盖表 entry 与目标不一致。

### 5.2 真实译文 v1 全链路验证（`data/patch2/verify-zh-v1.json`）

| 验证项 | 结果 |
| --- | --- |
| rebuild 自检（24 条目 × 11 项） | 全部通过；未覆盖行文本 0 处不一致 |
| 文本格逐行比对（ISO 直读） | 24/24 条目通过：共 130 张 XL 表、31,595 个文本格，覆盖行=中文、未覆盖行=原文，mismatches=0 |
| 重压缩 + 槽位 | 24/24 放得下（新 stored 全部 ≤ 旧 stored；最小余量 116 B） |
| 补丁计划 | 24 条目全部 `inplace`，45 段写入 / 216,298 字节 |
| apply（journal） | 45 段 / 216,298 字节（`bin-entry` + `idx`） |
| 挂载校验（Mount-DiskImage） | 卷 `PS3VOLUME` / 文件系统 `UDF`；`LINKDATA.BIN` 7,120,169,216 B、`LINKDATA.IDX` 759,840 B 大小不变；`EBOOT.BIN` 11,454,176 B、`PARAM.SFO` 1,040 B、`PS3_DISC.SFB` 1,536 B 不变；24 段读回 SHA-256 与本地一致；IDX 整文件读回 SHA-256 一致 |
| IDX 校验 | 仅 24 条记录变化（38 个连续差异段，全部落在目标记录 32 字节内）；其余 23,721 条记录逐字节不变；补丁后 IDX SHA-256 = `941983e8b777d75aadf6b485bbfba54d68e23c28a7f9a3d2eb41eeaba0e223ee` |
| 回滚校验 | `iso_patch --undo` 后副本 SHA-256 == 原始 ISO `4ec35f9d…310d` |
| 重新打补丁 | 与首次补丁结果 SHA-256 完全一致（确定性） |
| 原始 ISO | 补丁后重新哈希仍为 `4ec35f9d…310d`，未被修改 |
| 总耗时 | 51.5 秒（含"回滚→重打"与 12.9 GB 副本 SHA-256 计算 ×3；首次 apply 约 38 秒） |

IDX 变化记录样例（#1）：

| 字段 | 原值 | 新值 |
| --- | ---: | ---: |
| offset | 438,016 | 438,016（不变，原位） |
| inflated | 782,448 | 752,100 |
| stored | 782,448 | 172,672 |
| compressed | 0 | 1 |

---

## 6. 改动在游戏哪里能看到

| 条目 | 游戏内位置（依据 `docs/03-text-inventory.md`） |
| --- | --- |
| **#1**（6 张表，9,322 行） | **系统/UI/菜单/事典总表**：主菜单与系统设置、存档/读档/在线存储提示、确认框、教程/帮助、按键说明、事件提示、事典（人物/武器/道具说明）等；block0–4 为系统 UI 消息，block5（23,371 行）为事典/说明类真实文本。进入游戏、打开菜单/存档界面即可看到中文。 |
| **#4**（3 张表，24 行） | **注音剧情脚本**（序章/早期剧情演出）：剧情对话/旁白（原作含 F0/F1/F2 注音 + 颜色码，已按正文重写）。 |
| **#21268–#21287**（20 个条目，各 10~12 行） | **剧情摘要/章节回顾**（`#21368` 27 个子块的纯文本镜像，无注音版）：剧情回顾/章节选择界面。 |
| **#21368 / #22370**（各 183/197 行） | **注音剧情脚本**（27 段 LX 子块）：剧情演出对白/旁白。 |

即：**系统界面与菜单（#1）+ 序章/回顾剧情（#4、#21268–#21287、#21368、#22370）** 已中文化；
其余战斗台词（#3、#21288–#22324 等 482 条）、关卡目标、教程、事典之外的条目仍为日文，
后续可沿用同一套工具链扩展（`--overrides` 支持任意多个 patch_map）。

---

## 7. 限制与风险

### 7.1 槽位/空间

- 原位补丁的硬约束：**新 stored ≤ 槽位（下一条目 offset − 本条 offset）**。
  v1 全部满足；最小余量仅 116 字节（#21270 等小条目），这些条目日后若再加长文本会放不下；
- 若某条目放不下，可选方案（按优先级）：
  1. 提高压缩级别 / 调整分块大小（收益有限）；
  2. 换存储形态（raw ↔ chunked zlib 取小者，本工具已自动做）；
  3. 把条目追加到 `LINKDATA.BIN` 末尾、IDX 记录改 offset/inflated/stored（需 BIN 有尾部空间或扩展文件；
     游戏走文件直读时可行，但会改动 UDF 文件长度，风险高，未在本轮实现）；
  4. 重建整个 ISO（`data/patch2` 现有方案的反向：解包→改→重打包，需要额外 13+ GB 空间与更长的验证周期）。
- 本工具在批量模式会**提前预检**并拒绝放不下的条目，不会强行写入。

### 7.2 字库覆盖（**需要在游戏内实测**）

- 本作渲染依赖内置 UTF-8 字符表（JIS 系字形，见 `docs/04-font-analysis.md`），本轮**没有新增中文字库**；
- 译文使用「字库已有汉字（繁体/日式字形 + 少量假名/符号）」表达中文，因此部分简体字无法显示，
  可能出现缺字/方框（例如「这/说/们/时/门/国/战」若不在字符表内）；
- 需要 RPCS3 冒烟测试确认：系统菜单、存档界面、序章剧情是否完整显示；如果缺字，后续可选
  （a）替换用字为字符表内的同义/繁体字；（b）给字符表/字库纹理加字（工具见 `tools/find_font.py` 与 `docs/04`）。

### 7.3 UI 排版

- 文本长度变化会改变换行位置；系统消息里原有的 `\n` 已保留，译文按原文行数排版；
- 剧情表（`[0x02×5,0x00]`）原本不含换行，靠引擎自动折行，译文未加 `\n`；
- 若某行超出窗口宽度会被裁剪——需游戏内截图逐项核对（`verify-zh-v1.json` 内没有排版信息，只有文本字节）。

### 7.4 未做游戏内实测

本机未安装 RPCS3，只做到「ISO 结构/挂载/字节级/文本级」验证。
RPCS3 冒烟步骤：加载 `game.zh-v1.iso` → 进标题 → 打开系统菜单/存档界面看中文 → 进序章看剧情 → 检查缺字/排版。

### 7.5 上游工具 `tools/iso_patch.py` 的原位补丁限制

- `build_plan()` 在「新 stored > 旧 stored」时，`old_data` 只按旧 stored 长度读取，
  apply 阶段按新长度校验会失配并拒绝写入（原型限制，非数据损坏）；
- 本轮的规避：存储形态取 raw/chunked 较小者 → 24 个条目新 stored 均 ≤ 旧 stored；
  `build_patch.py` 里另外加了显式拦截（`stored_grows_over_orig`），不会带病写入；
- 若后续条目必须变大（超旧 stored 但仍在槽位内），建议给 `iso_patch.build_plan` 打一个小补丁：
  `old_parts` 按 `max(e["stored"], rep["stored"])` 读取、`old_data` 截取到新长度即可
  （只读原槽位内数据，语义安全；因不在本轮写入范围，未改他人文件）。

### 7.6 其它未覆盖文本

- 本条链路只处理「XL 文本表」；`TROPHY.TRP`（奖杯）、EBOOT 内嵌字符串、DLC 等不在其中；
- 两个 Shift-JIS(cp932) 遗留条目（#17336/#17636）需保持 cp932 编码回写，本工具当前按 UTF-8
  处理，用于它们时需扩展（`parse_text_container.decode_text` 已能识别 cp932，但回写未做编码分支）。

### 7.7 幂等、回滚与安全

- 原始 ISO 全程只读（复制/哈希），补丁后哈希不变（已实测）；
- 每次 apply 都生成 journal（旧字节 base64），`py -3 tools/iso_patch.py --undo --iso <副本> --journal <journal>`
  可完整回滚，回滚后 SHA-256 与原始 ISO 一致（已实测）；
- `iso_patch` 写入前逐段校验旧内容 SHA-256，重复 apply/错位写入会被拒绝；
- 批量重跑（换覆盖表）时，`build_patch.py` 会先用状态文件+journal 回滚副本再打新补丁，保证基线干净。

---

## 8. 复现命令

```bash
# 0) 环境：Windows PowerShell 7 + Python 3（py -3）
#    原始 ISO 路径见 tools/build_patch.py 的 DEFAULT_SOURCE_ISO

# 1) 预检（不写 ISO）：逐条目 rebuild + 重压缩 + 槽位检查，输出 data/patch2/preflight-zh-v1.json
py -3 data/patch2/preflight.py

# 2) 单条目回写（以 #1 为例）
py -3 tools/rebuild.py --entry 1 \
    --overrides data/translation/patch_map_entry1_entry1.json \
    --out data/patch2/zh/00001_new.bin \
    --report data/patch2/zh/rebuild-report-entry1.json

# 3) 最终补丁镜像（24 条目一次性写入；首次会复制 12.9 GB 副本）
py -3 tools/build_patch.py \
    --overrides "data/translation/patch_map_*.json" \
    --out-iso data/patch2/game.zh-v1.iso \
    --report data/patch2/verify-zh-v1.json

# 4) 单独验证/回滚（任意时刻）
powershell -NoProfile -ExecutionPolicy Bypass -File data/patch2/zh/verify_mount.ps1 `
    -Iso data/patch2/game.zh-v1.iso `
    -Jobs data/patch2/zh/mount-jobs.json `
    -Out data/patch2/zh/mount-result.json `
    -ReadbackDir data/patch2/zh/readback
py -3 tools/iso_patch.py --undo --iso data/patch2/game.zh-v1.iso \
    --journal data/patch2/journal-zh-v1.json

# 5) 合成测试（工具回归，单条目模式，约 2 分钟含复制 ISO）
py -3 tools/rebuild.py --entry 1 --gen-synthetic data/patch2/overrides-synth.json
py -3 tools/build_patch.py --entry 1 --overrides data/patch2/overrides-synth.json \
    --out-iso data/patch2/game.zh-entry1.iso
```

## 9. 产物清单（`data/patch2/`）

| 文件 | 说明 |
| --- | --- |
| `game.zh-v1.iso` | **最终补丁镜像**（12.9 GB，SHA-256 `4f67cd77…325b`） |
| `verify-zh-v1.json` | v1 完整校验报告（含 mount/readback/IDX/undo 全部证据） |
| `journal-zh-v1.json` | apply 回滚日志（45 段 / 216,298 字节旧数据） |
| `manifest-zh-v1.json` / `patch-plan-zh-v1.json` | iso_patch 的条目清单与补丁计划 |
| `zh/<entry>_new.bin` | 24 个条目的新 payload（可用于其它封包方式） |
| `zh/<entry>_stored.bin` | 24 个条目的 BIN 内存储字节 |
| `zh/mount-jobs.json` / `zh/mount-result.json` / `zh/readback/` | 挂载校验的读回证据 |
| `zh/rebuild-report-NNNNN.json` | 24 个条目的 rebuild 自检明细（11 项 checks + 每张表的原/新长度） |
| `verify_mount.ps1` | 挂载校验脚本（Mount-DiskImage / 读回 SHA-256 / Dismount） |
| `preflight.py` / `preflight-zh-v1.json` | 预检脚本与结果 |
| `verify-entry1.json` | 合成测试（单条目模式）的完整校验报告（对应 ISO 已删） |
| `overrides-synth*.json`、`entry1_new.bin`、`entry1_stored.bin` | 合成测试产物 |
| `iso-state.json` | ISO 副本状态（是否已打补丁 / journal 路径 / 当前 SHA-256） |
| `build-zh-v1.log` / `build-synth.log` | 两次全流程的日志 |

---

## 10. 踩坑记录（给后续维护者）

1. **StringPointer 是相对 `data_offset` 的**（不是相对字符串区起点）：新指针必须写
   `sets×width + 池内偏移`，否则整表文本都会指到行数组里；
2. **block_size 是 u16 且 >64 KiB 时截断**（#1 block5 实际 725,051 → 字段 0x103B），
   权威长度看父容器 size；
3. **DataTable 容器长度 = align4(最后一个子项结束)**，不是精确末尾（#1 内层容器比最后子项
   末尾多 1 字节对齐）；对 2,170 个容器验证成立；
4. 小条目「重压缩反而变大」（payload 已含内层压缩数据），必须按 raw/chunked 取小者，
   否则既浪费槽位又触发 `iso_patch` 的 old_data 截断问题；
5. ISO 内 `LINKDATA.BIN` 的 7 个 UDF extent 在镜像中连续存放（间隔 0x3FFFF800 = 1 GiB − 2 KiB），
   但不要假设连续，`iso_patch` 的 extent 映射已正确处理跨 extent 读写。


---

## 11. 更新（2026-12-13）：存储形态策略修正（重要）

RPCS3 实测发现：把原本 raw（compressed=0）的条目 #1 改为分块 zlib 存储会导致游戏启动崩溃
（PPU 栈溢出，Access violation writing location 0xd0041000）。因此 	ools/build_patch.py
的存储选择已改为**优先保持原条目存储形态**：

- 原 compressed=0：新 payload 放得进槽位 → 保持 raw；只有放不下才转 zlib；
- 原 compressed=1：保持压缩。

修复后的 v1 镜像中 24 个条目全部保持 raw；详见 docs/09-crash-fix-raw-storage.md。
