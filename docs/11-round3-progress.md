# 11 第 3 轮进度：修复「※」缺字形 + ADV 主线剧情全量汉化（补丁 v2）

日期：2026-12-13 ｜ 补丁镜像：`data/patch2/game.zh-v2.iso`（SHA-256 `0C7956A7…41A9A`）

## 1. 本轮完成内容

### 1.1 「※」缺字形问题修复（详见 docs/10-font-missing-glyph-fix.md）

- 根因：v1 按 JIS X 0213（14,367 码位）限制译文用字，但 RPCS3 实际使用的固件日文字体
  `SCE-PS3-NR-R-JPN.TTF` 只有 **9,820 码位**；字体 cmap 之外的翻译字符被游戏显示为「※」。
- 修复：译文可用字符集改为该字体 cmap；新增 OpenCC/人工替换表（51+ 个中文口语/生僻字 →
  日文字体可渲染字，如 她→他、您→你、晚→晩、踢→蹴、傕→催、詡→語；语气词 呢/嗎 直接删除）。
- 校验：全部 396 个 patch map 的译文用字 **0 个超出字体 cmap**（不再产生 ※）。

### 1.2 ADV 主线剧情全量翻译

- 新增翻译并回写 **story2**（ADV 主线剧情对白/旁白，条目 21869–22324 等，19 个批次）：
  - 2,332 条唯一文本（去重后），2,385 行实际回写；
  - 加上前两轮的 #1 系统 UI（9,322 行）与序章/回顾（605 行），累计回写 **12,312 行 / 396 个 LINKDATA 条目**。
- 翻译质量：逐条直译（按用户要求暂不做连贯/润色）；控制 token、`%s` 占位符、`\n` 全部校验一致。

### 1.3 补丁 v2

| 项目 | 值 |
| --- | --- |
| 镜像 | `data/patch2/game.zh-v2.iso`（12,891,914,240 B） |
| SHA-256 | `0C7956A7F9395236FDFB6F055E332B24214B2D5E724903D4B60E50C327D41A9A` |
| 修改 | 396 个 LINKDATA 条目、12,312 行文本；payload 1,319,164 → 1,258,564 B |
| 存储形态 | **396 个条目全部保持原始 raw 存储**（compressed=0，避免启动崩溃） |
| 槽位 | 全部放得下，最小余量 116 B |
| IDX | 150 条记录实际变化（其余条目文本变了但 offset/size 未变，无需改 IDX） |
| 校验 | 回写自检、挂载校验、ISO 直读逐行比对（12,312/12,312 行一致）、undo 回滚确定性 全部通过 |
| RPCS3 回归 | 同版本（v0.0.44-20769）、清缓存、headless 170 s：无崩溃/无 frozen，正常进标题/菜单（Intro 级通过） |
| 原始 ISO | 未修改，SHA-256 仍 `4EC35F9D…9310D` |

## 2. 游戏内可见范围（v2）

- **系统/UI/菜单/教程/事典**（#1）：同 v1（主菜单、设置、存读档确认、教程帮助、道具/武器/技能说明、关卡目标名等）。
- **序章 + 章节回顾**（#4 / #21268–#21287 / #21368 / #22370）：同 v1。
- **ADV 主线剧情**（本轮新增：21869–22324 等 372 个条目）：剧情模式/事件对话中的旁白与对白，如
  虎牢关、汜水关、徐州、官渡、赤壁等章节剧情台词。
- 仍未汉化：战斗事件台词（17337–17613）、关卡目标/提示（17107–17313）、教程战斗提示（17037–17077）、
  战斗播报（#3）、战斗系统消息（#16732）、2 张 cp932 任务表、奖杯、图片/影片内文字。

## 3. 复现

```powershell
cd C:\Users\ranxi\Documents\deepseek-harness\ps3trans
# 生成译文回写表（自动做字体字形替换/控制码校验；三个 scope 都跑）
py -3 tools/zh_finalize.py --scope entry1
py -3 tools/zh_finalize.py --scope story1
py -3 tools/zh_finalize.py --scope story2
# 构建补丁 v2（保持原 raw 存储；含挂载/回滚/ISO直读校验）
py -3 tools/build_patch.py --overrides "data/translation/patch_map_entry1_entry1.json" "data/translation/patch_map_story1_entry*.json" "data/translation/patch_map_story2_entry*.json" --out-iso data/patch2/game.zh-v2.iso --recreate-iso
# RPCS3 Intro 级回归
py -3 tools/rpcs3_test.py --iso data/patch2/game.zh-v2.iso --wait 170 --clear-cache --tag verify
```

## 4. 磁盘清理

- 为节省空间，已删除旧镜像 `data/patch2/game.zh-v1.iso`（12.9 GB，含 ※ 问题、且不含 story2）；
  当前保留：原始 ISO、`game.zh-v2.iso`、`data/extracted/`（10.8 GB）与各类报告/日志。

## 5. 下一轮计划

1. 翻译并回写剩余类别：战斗事件台词（89 条目/68K 字）、关卡目标/提示（100 条目/45K 字）、
   教程战斗提示（41 条目/23K 字）、#3 战斗播报（36K 字）、#16732（2K 字）→ 补丁 v3。
2. cp932 两张任务表（298 行）单独处理（保持 cp932 编码，用 JIS X 0208 内字形）。
3. 继续按 RPCS3 Intro 级回归 + 必要时请用户实机验证；翻译质量统一润色留到全量完成后。
