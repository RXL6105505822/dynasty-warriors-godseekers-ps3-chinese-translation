> **历史文档说明（2026-12-13 项目完结后）**：本文件记录 v4 时期的最终状态，现已被
> [docs/32-project-completion-final.md](32-project-completion-final.md) 取代作为最终交付说明。
> 最终版本为 v6.2（data/patch2/game.zh-v6.iso，SHA-256 13d98ffd…5f1b），
> v4（F00CF9F0…2E85）保留为稳定回退版。

# 15 最终报告：基础汉化完成（补丁 v4 定稿）

日期：2026-12-13 ｜ 状态：**基础汉化工作完成**，补丁镜像定稿 ｜ 本轮无游戏文件改动，仅文档归档

## 0. TL;DR

- **最终补丁镜像**：`data/patch2/game.zh-v4.iso`（12,891,914,240 B）
  - SHA-256：**`F00CF9F012288113821765BE21EF2E8B7356604C4BC0C4D03584C4639DAE2E85`**
  - 原始 ISO 未被修改（SHA-256 `4EC35F9D…9310D`）；可用 journal 回滚。
- **覆盖**：LINKDATA 全部 UTF-8 文本表（628 个条目 / 34,242 行 / 约 32.7 万字符），
  涵盖系统 UI、教程/事典、故事模式全 41 关、自由模式 69 关、他传 24 关、指南所 7 关的
  关卡数据与战斗对白、战场情报、战斗播报/语音字幕。
- **已验证**：自动校验（回写自检、挂载、ISO 直读 628/628 条目、undo 确定性）全通过；
  RPCS3 v0.0.44-20769 headless 各版本启动回归通过；用户实机确认：标题、初始关卡、
  战场情报、汜水关章节均为中文，无「※」。
- **未做**：图片内文字、过场影片（.pam）、奖杯 TROPHY.TRP、EBOOT/PARAM.SFO 内文字、
  2 张 cp932 旧数据表（经分析为未使用的旧版「董卓讨伐」合体关卡，见 docs/14，用户已确认
  汜水关章节为中文 → 无需翻译）。
- **已知限制**：借字汉化（受游戏内置子集字体 2,657 字限制），存在日文汉字字形、生硬/不合
  汉语习惯、个别近义替换；**未完整通关测试**，不保证全流程无 bug；完美汉化需要修改字库。

## 1. 项目回顾（8 个提交/6 个主要阶段）

| 阶段 | 成果 | 文档/提交 |
| --- | --- | --- |
| 1. 可行性 | 破解 KTGL LINKDATA（IDX + 分块 zlib），解析 XL19 文本表，全量导出 45,701 串；确定字体限制；验证 UDF 原位改写 ISO | docs/01–06，`a59cc27` |
| 2. v1 | 系统 UI（#1）9,322 行 + 序章/回顾 605 行；建立 翻译→校验→字形转换→重建→打补丁→验证 流水线 | docs/07/08，`8f51f8f` |
| 3. 修复启动崩溃 | 定位到「raw 条目被改成 chunked-zlib」导致 PPU 栈溢出；改为**保持原存储形态** | docs/09，`3aa5617` |
| 4. 剧情 + 「※」修复 | ADV 主线剧情 372 条目；用实机录像逐帧定位「※」根因（游戏内置子集字体，可渲染字符=原文用字 2,657 字） | docs/10–12，`3c71754`/`304c398` |
| 5. 全量收尾 | 战场情报（#16732）、关卡数据/目标（141 关）、教程、战斗播报（#3）；词语级顺句；v4 定稿 | docs/13，`bb3fb62` |
| 6. cp932 鉴定 | 鉴定 #17336/#17636 为旧版「董卓讨伐」合体关卡遗留数据（未使用）；用户实机确认汜水关为中文 | docs/14，`40fef0b` |

## 2. 交付物

| 文件 | 说明 |
| --- | --- |
| `data/patch2/game.zh-v4.iso` | **最终补丁镜像**（SHA-256 `F00CF9F0…2E85`，12.9 GB） |
| `data/patch2/verify-v4.json` | 打补丁全流程验证报告（回写/挂载/直读/undo） |
| `data/patch2/work-v4/journal-zh-v1.json` | 回滚 journal（1,095 段 / 1,909,948 字节） |
| `data/translation/patch_map_*.json` | 628 个条目的逐行译文（可直接用于重建） |
| `docs/*` | 全部分析/进度/最终报告 |
| `tools/*` | 完整工具链（逆向解析 → 翻译批处理 → 校验 → 重建 → 打补丁 → 验证/回归） |

## 3. 汉化覆盖与统计

| 范围 | 条目数 | 回写行数 | 唯一文本 | 游戏内位置 |
| --- | --- | --- | --- | --- |
| 系统 UI/教程/事典（#1） | 1 | 9,322 | 8,044 | 主菜单、设置、存读档、在线存储、教程帮助、事典、道具/武器/技能说明、关卡目标名等 |
| 序章/章节回顾（#4、#21268–21287、#21368、#22370） | 23 | 605 | 575 | 标题后序章、剧情回顾字幕 |
| ADV 主线剧情（#21869–#22324 等） | 372 | 2,385 | 2,331 | 故事模式过场/对话（章节 1~最终章） |
| 战斗事件对白（#17337–#17613） | 89 | 1,989 | 1,662 | 各关战前/战中角色对白、事件台词 |
| 战场情报（#16732） | 1 | 211 | 208 | 战斗中击破/压制/败走/军团崩溃/士气/奇袭/火计/攻城兵器等播报 |
| 关卡数据/目标（#17107–17313，自由/他传/指南 100 关） | 100 | 12,600 | 282 | 各关目标、战场提示、地点名、城门名 |
| 故事模式关卡数据（#17037–17077，41 关） | 41 | 5,214 | 678 | 故事模式 41 关的目标/提示/地点名 |
| 战斗播报/武将语音字幕（#3） | 1 | 1,916 | 1,732 | 战斗语音字幕、开场/胜利/败走/死亡台词 |
| **合计** | **628** | **34,242** | **15,446（最终文本）** | — |

补充统计：译文约 327,471 字符（含 ESC 控制字节 11,300、换行 8,723）；payload 2,060,768 → 1,905,432 B；
**628 个条目全部保持原始 raw 存储形态**；IDX 实际变化 467 条记录（其余条目文本变但 offset/大小未变）；
plan 写入 1,095 段（628 条目数据 + 467 IDX 记录），全部 inplace；最小槽位余量 116 B。

游戏正式关卡结构（本轮厘清）：**故事模式 41 关 + 自由模式 69 关 + 他传 24 关 + 指南所 7 关 = 141 关**；
这 141 关的关卡数据/对白（UTF-8 条目）均已翻译。

## 4. 技术方案摘要

1. **容器/文本格式**：UDF 2.50 ISO → `PS3_GAME/USRDIR/LINKDATA.{IDX,BIN}`；
   IDX 为 23,745 × 32 B 大端 `{offset, inflated, stored, compressed}`；
   条目可为 raw 或分块 zlib；文本表为 wrapper → DataTable → XL19 表（StringPointer + 控制码 ESC）。
2. **翻译流水线**：`prep_batches.py` 分批 → 人工/代理翻译 JSONL → `verify_zh_batches.py` 校验
   （token/占位符/换行/假名） → `zh_finalize.py`（用字限制到游戏可渲染字符集 + token→ESC + 生成
   patch_map） → `build_patch.py`（重建 XL 表/DataTable/内层 zlib → **优先保持原 raw 存储** →
   生成 manifest → ISO 副本原位写入 → 挂载/直读/undo 全流程校验）。
3. **两条关键经验**（以后维护必看）：
   - **不要把 raw 条目改成压缩存储**：会触发游戏启动崩溃（PPU 栈溢出），见 docs/09。
   - **译文用字必须限制在游戏内置字体可渲染的 2,657 字集合**（= 游戏原文用字集），否则显示「※」，
     见 docs/10/12（含替换表 `data/font/game_text_map*.json`）。
4. **ISO 修改方式**：只在 LINKDATA.BIN/IDX 上原位改写（UDF 文件大小不变），不触碰 EBOOT/PARAM.SFO/影片/BGM。

## 5. 验证记录

### 5.1 自动校验（每版都跑，v4 为最终）

- 回写自检：未覆盖行文本 0 处不一致；覆盖行 = 译文；XL 表头/DataTable/内层 zlib 往返正确。
- 字符集校验：628 个 patch_map、约 30.7 万译文字符 → **0 个超出可渲染字符集**。
- 挂载：可挂为 UDF `PS3VOLUME`，LINKDATA.BIN/IDX 大小与原始一致。
- ISO 直读：按 IDX 直读 628 个条目 → 解压 → 解析 → 逐行比对 **628/628 条目、34,242/34,242 行一致**；
  patched IDX SHA-256 `5EA5F645…48FEF`。
- undo：按 journal 回滚后副本 SHA-256 == 原始 ISO（`4EC35F9D…`），再重打补丁 SHA-256 一致（确定性）。
- RPCS3 回归：v0.0.44-20769，删除全部缓存，headless 运行 170 s：无崩溃/无 frozen，正常进标题/菜单。

### 5.2 用户实机验收（截至本项目结束）

- 可进入游戏并显示标题画面；正常通过初始关卡；系统设置、教程帮助、武器技能等已替换。
- 实机录像逐帧确认「※」问题已定位并修复（v3 起无 ※）。
- 初始关卡除战场情报外的文本、战场情报本身、汜水关章节均为中文。
- 用户尚未完整通关，全流程汉化效果与稳定性未实际确认（见限制）。

## 6. 未汉化 / 范围外（用户确认此前已明确不做）

1. **图片/贴图内文字**（G1T 纹理中的文字、Logo、UI 图形文字等）。
2. **过场/事件影片**（`movie/*.pam` 内的硬字幕/文字；实时渲染剧情已由文本表汉化）。
3. **奖杯 TROPHY.TRP**（名称/说明）。
4. **EBOOT.BIN / PARAM.SFO 内文字**（系统级保存数据提示、标题元数据等，显示为 UTF-8 日文/英文）。
5. **2 张 cp932 旧数据表 #17336 / #17636**：鉴定为旧版「董卓讨伐」整章合体关卡的遗留数据，
   不在正式 141 关清单内（docs/14）；用户实机确认汜水关章节为中文 → 确认未被使用，无需翻译。
6. BGM、语音、字体美术本身。

## 7. 已知限制与风险（重要，交付说明）

1. **借字汉化**：游戏使用内置子集字体（可渲染字符 = 游戏原文用字集 2,657 字 + ASCII）。译文被限制在
   该集合内，因此存在：
   - 使用日文新字体/异体字（如 說→説、晚→晩、踢→蹴、俱→倶）；
   - 为规避缺字而删字或改字（如「們」删除、你→君、，→、；人名近义/形近替换如 张郃→张部、李傕→李催、
     金日磾→金日碑、刘璝→刘瑰 等）；
   - 词语级顺句后仍存在**生硬、不符合汉语习惯、个别语义偏移**的情况（用户已知悉并接受）。
2. **未完整通关**：仅完成自动校验 + RPCS3 Intro 级回归 + 用户前几关实测；**不保证全流程无 bug**
   （后续章节的文本/事件触发、边界情况均未全部实机验证）。
3. **存档/在线功能未测试**：未改动存档相关代码，但跨版本存档/在线存储兼容性未验证。
4. **RPCS3 版本依赖**：测试使用 RPCS3 v0.0.44-20769（用户环境）；用户要求项目期间不升级 RPCS3。
   若升级模拟器，建议重新跑 headless 回归（`tools/rpcs3_test.py`）。
5. **cp932 表**：结论为未使用；若未来发现游戏中仍出现日文/乱码文本，可回头补做 cp932 写回支持（docs/14 方案 C）。
6. **原始 ISO 安全**：从未修改；补丁只作用于 `data/patch2/` 下的副本；可用 journal undo。

## 8. 若要做「完美汉化」的后续建议

1. **字库方案（解决借字问题的根本）**：
   - 现状：游戏自带内置子集字体（推测为按原文用字生成的位图/轮廓字体，资源未在 LINKDATA 中以 TTF 形式出现；
     EBOOT 未见 cellFont 依赖，文本渲染在自研引擎内）。
   - 建议路径：① 用 RPCS3 调试器/RSX 抓帧定位字形来源（贴图图集或 EBOOT 数据段）；② 解析字体/字形表格式；
     ③ 扩充字形（新增中文字形）或整体替换字体；④ 重做译文用字（可保留现 patch_map 作为底稿，重新映射到新字集）。
   - 风险：可能涉及修改 EBOOT/压缩数据；需重新验证启动与渲染；工作量较大。
2. **全量试玩与回归**：逐章检查文本触发、错位、缺字、崩溃；建议用 RPCS3 存档点分段测试。
3. **润色与统一**：以现有 patch_map 为底稿做全量校对（术语表：人名/地名/兵种/技能/UI 用语），
   在字体限制内优化措辞；可用 `data/translation/*_final.jsonl` 复核。
4. **图片/影片/奖杯汉化**：G1T 贴图文字需重绘（工作量视数量）；PAM 视频需替换/叠加字幕；
   TROPHY.TRP 可解包/重打包（注意签名与兼容）。
5. **质量门禁**：任何新补丁都走 `build_patch.py` 全流程校验 + `rpcs3_test.py` headless 回归；
   扩展新条目时保持 raw 存储、字符集限制、控制码/占位符/换行规则。

## 9. 复现与回滚

```powershell
cd C:\Users\ranxi\Documents\deepseek-harness\ps3trans

# 生成译文回写表（8 个 scope；自动做字形替换与控制码校验）
foreach ($s in "entry1","story1","story2","battle","sysmsg","objective","tutorial","barks") {
  py -3 tools/zh_finalize.py --scope $s
}

# 构建最终补丁（含挂载/直读/undo 全流程校验；约 1~2 分钟）
py -3 tools/build_patch.py --overrides "data/translation/patch_map_entry1_entry1.json" `
  "data/translation/patch_map_story1_entry*.json" "data/translation/patch_map_story2_entry*.json" `
  "data/translation/patch_map_battle_entry*.json" "data/translation/patch_map_sysmsg_entry*.json" `
  "data/translation/patch_map_objective_entry*.json" "data/translation/patch_map_tutorial_entry*.json" `
  "data/translation/patch_map_barks_entry*.json" `
  --out-iso data/patch2/game.zh-v4.iso --recreate-iso

# RPCS3 Intro 级回归（清缓存、headless、约 3 分钟；期望 crash=false/frozen=false）
py -3 tools/rpcs3_test.py --iso data/patch2/game.zh-v4.iso --wait 170 --clear-cache --tag verify

# 回滚补丁副本到原始 ISO
py -3 tools/iso_patch.py --undo --iso data/patch2/game.zh-v4.iso `
  --journal data/patch2/work-v4/journal-zh-v1.json
```

## 10. 环境与文件索引

- 原始 ISO（只读）：`Shin Sangoku Musou - Eiketsuden (Japan)\Shin Sangoku Musou - Eiketsuden (Japan).iso`
  （SHA-256 `4EC35F9DE78D0CFBE9171D6CEA692F3C7748C46B173F9EACB70E80692089310D`，12,891,914,240 B）
- 补丁镜像：`data/patch2/game.zh-v4.iso`（SHA-256 `F00CF9F0…2E85`）
- 提取数据：`data/extracted/`（LINKDATA 全条目解压，约 10.8 GB）
- 文本解析结果：`data/text/all_rows.jsonl`（45,701 行）、`data/analysis/`（盘点/校验报告）
- 翻译底稿：`data/translation/{batches,out,patch_map_*.json,*_final.jsonl}`
- 字体/字符数据：`data/font/`（`game_text_charset.json` 可渲染字符集、`game_text_map*.json` 替换表等）
- 文档：`docs/01`~`docs/16`（本文件为最终报告；`docs/16` 为维护者备忘）
- 工具链：`tools/`（解析/重建/补丁/校验/RPCS3 回归）
- RPCS3（用户环境）：`C:\MYFILES\rpcs3-v0.0.40-19295-b6ed4201_win64_msvc\emulator`（实际 v0.0.44-20769）

## 11. 免责声明

本项目为非官方汉化研究：补丁镜像仅在副本上原位修改 LINKDATA，原始 ISO 未改动；不提供任何官方授权，
请自行承担使用风险（包括但不限于存档/兼容性/稳定性）。用户已明确知悉：**未完整通关，无法保证
全流程汉化效果与零 bug；借字汉化的显示/文法限制为已知代价。**
