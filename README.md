# 《真·三国无双：英杰传》PS3 版汉化项目

目标：为 PS3 游戏 **真・三國無双 英傑伝**（Shin Sangoku Musou - Eiketsuden，日版，BLJM61347）
制作中文补丁：把游戏内可解析文本（系统 UI、教程/事典、剧情、战斗对话、战场情报、播报等）
日译中；图片/影片/奖杯等按用户要求不处理。

> **状态（2026-12-13，项目收尾）**：**基础汉化完成，补丁 v4 定稿**。
> - **最终镜像**：`data/patch2/game.zh-v4.iso`（12,891,914,240 B）
>   **SHA-256：`F00CF9F012288113821765BE21EF2E8B7356604C4BC0C4D03584C4639DAE2E85`**
> - 原始 ISO 未被修改（`4EC35F9D…9310D`）；补丁只改副本，可用 journal undo 回滚。
> - **覆盖**：LINKDATA 全部 UTF-8 文本表 —— **628 个条目 / 34,242 行 / 约 32.7 万字符**：
>   系统 UI/教程/事典（#1）、序章与章节回顾、ADV 主线剧情 372 条目、战斗事件对白 89 条目、
>   战场情报（#16732）、故事模式 41 关 + 自由模式 69 关 + 他传 24 关 + 指南所 7 关的关卡数据与目标、
>   战斗播报/武将语音字幕（#3）。141 个正式关卡全部覆盖。
> - **验证**：回写自检 / 挂载 / ISO 直读 628/628 条目 / undo 确定性 全部通过；
>   RPCS3（v0.0.44-20769，删缓存 headless）启动回归通过；用户实机确认：标题、初始关卡、
>   战场情报、汜水关章节均为中文，无「※」。
> - **未做（用户此前已明确不做）**：图片/贴图文字、过场影片（.pam）、奖杯 TROPHY.TRP、
>   EBOOT/PARAM.SFO 内文字、BGM/语音。另有 2 张 cp932 旧数据表（#17336/#17636）经鉴定为
>   未使用的旧版「董卓讨伐」合体关卡遗留数据（[docs/14](docs/14-cp932-tables-analysis.md)）。
> - **已知限制**：借字汉化（受游戏内置子集字体 2,657 字限制）存在日文汉字字形、生硬/不合汉语习惯、
>   个别近义替换；**未完整通关测试，不保证全流程零 bug**；完美汉化需修改字库。
> - **已完成/验证细节与后续建议见 [docs/15-final-report.md](docs/15-final-report.md)；
>   后续接手/继续维护必读 [docs/16-maintainer-notes.md](docs/16-maintainer-notes.md)。**

## 快速开始（RPCS3）

1. 用 RPCS3（测试版本 v0.0.44-20769）启动 `data/patch2/game.zh-v4.iso`；
2. 建议启动前对游戏执行「删除全部缓存」；
3. 若需回滚补丁副本：
   ```powershell
   py -3 tools/iso_patch.py --undo --iso data/patch2/game.zh-v4.iso --journal data/patch2/work-v4/journal-zh-v1.json
   ```

## 从译文重建补丁（约 1~2 分钟）

```powershell
cd C:\Users\ranxi\Documents\deepseek-harness\ps3trans
foreach ($s in "entry1","story1","story2","battle","sysmsg","objective","tutorial","barks") {
  py -3 tools/zh_finalize.py --scope $s          # 校验 + 用字限制 + token→ESC + 生成 patch_map
}
py -3 tools/build_patch.py --overrides "data/translation/patch_map_entry1_entry1.json" `
  "data/translation/patch_map_story1_entry*.json" "data/translation/patch_map_story2_entry*.json" `
  "data/translation/patch_map_battle_entry*.json" "data/translation/patch_map_sysmsg_entry*.json" `
  "data/translation/patch_map_objective_entry*.json" "data/translation/patch_map_tutorial_entry*.json" `
  "data/translation/patch_map_barks_entry*.json" `
  --out-iso data/patch2/game.zh-v4.iso --recreate-iso
py -3 tools/rpcs3_test.py --iso data/patch2/game.zh-v4.iso --wait 170 --clear-cache --tag verify
```

## 项目结构

```
ps3trans/
├─ README.md                 本文件
├─ backup/original/          原始文件备份（LINKDATA.IDX、PARAM.SFO、EBOOT.BIN）
├─ docs/                     全部文档（01 布局、02 容器、03 文本盘点、04 字库、05 补丁方案、
│                           06 可行性、07 重建、08~13 各轮进度、14 cp932 鉴定、
│                           15 最终报告、16 维护者备忘）
├─ tools/                    完整工具链（解析/重建/打补丁/校验/RPCS3 回归）
├─ data/
│  ├─ extracted/             LINKDATA 全条目解压数据（约 10.8GB，不入 git）
│  ├─ text/                  全量文本解析（all_rows.jsonl 45,701 行）
│  ├─ translation/           翻译底稿、批次、patch_map、校验报告
│  ├─ font/                  可渲染字符集（2,657 字）与字形替换表
│  └─ patch2/                补丁镜像、verify-v4.json、work-v4（journal/校验产物）
└─ Shin Sangoku Musou - Eiketsuden (Japan)/   原始 ISO（只读）
```

## 技术要点（详见 docs/）

- **LINKDATA**：IDX 23,745 条 × 32B `{offset, inflated, stored, compressed}`；条目 raw 或分块 zlib；
  文本为 wrapper → DataTable → XL19（StringPointer + ESC 控制码）。
- **原位补丁**：只改 `LINKDATA.BIN/IDX` 副本字节，UDF 文件大小不变；journal 可回滚。
- **不能把 raw 条目改成压缩存储**（会启动崩溃，docs/09）；
- **译文用字必须限制在游戏内置子集字体可渲染的 2,657 字集合内**，否则显示「※」（docs/10/12/14）。

## 已知限制（交付说明）

1. 借字汉化：会出现日文汉字/异体字、生硬或不合汉语习惯的句子、个别近义/形近替换（如 张郃→张部）；
2. 未完整通关，无法保证全流程汉化效果与零 bug；
3. 图片/影片/奖杯/EBOOT 文字未汉化；
4. 完美汉化需要逆向并修改游戏内置字库（思路见 docs/15 第 8 节）。

## 免责声明

非官方汉化研究，仅供学习交流；原始 ISO 未被修改，请自行承担使用风险。
