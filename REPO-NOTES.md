# 仓库内容说明（REPO NOTES）

本仓库是《真·三国无双：英杰传》（PS3 日版 BLJM61347）非官方汉化项目的**工程产物仓库**：
文档、工具链、翻译底稿、字库/字符映射、校验报告等。

> **状态（2026-12-13）：项目完结。**
> - **最终版 v6.2**：`data/patch2/game.zh-v6.iso`
>   SHA-256 `13d98ffd422509ec4bbf83278bdb9cb19f53e313c7ef2f1d1dfd281b474f5f1b`
>   —— 自然译文 + 字库扩展（载体槽位），可读性明显优于 v4；改动字库，风险高于 v4。
> - **稳定回退版 v4**：`data/patch2/game.zh-v4.iso`
>   SHA-256 `F00CF9F012288113821765BE21EF2E8B7356604C4BC0C4D03584C4639DAE2E85`
>   —— 只改文本、不改字库。
> - 两个版本都**不需要任何 RPCS3 patch 文件**；v5 时期的 patch 试验已废弃。
> - 原始 ISO 未被修改：`4EC35F9DE78D0CFBE9171D6CEA692F3C7748C46B173F9EACB70E80692089310D`。
> - 未完整通关测试，不保证全流程零 bug；v6 异常时请回退 v4。

## 已包含

- `README.md`：项目说明、最终版本、快速开始、复现步骤、限制与免责声明。
- `docs/`：全部中文文档：
  - `01~07`：ISO/容器格式、LINKDATA 格式、文本盘点、字库分析、补丁方案、可行性、重建原理；
  - `08~14`：v1~v4 各轮进度、raw/压缩崩溃修复、cp932 旧表鉴定；
  - `15`：v4 时期最终报告（历史）；`16`：维护者备忘（含 v6 补充）；
  - `17~30`：字体扩展/PSV 资源/EBOOT 内存补丁试验/载体槽位/v5c/v6/v6.1/v6.2 全过程；
  - `31`：v6 全部 412 条字级替换清单；
  - `32`：**最终交付/交接说明（必读）**。
- `tools/`：完整工具链（KTGL/LINKDATA 解析、XL19 文本容器解析、重建、ISO 原位补丁、
  翻译批处理/校验、字库分析、字集替换、RPCS3 headless 回归等）。
- `data/translation/`：自然译文底稿（`out/*.zh.jsonl`，15,624 条）、批次、v4 `patch_map_*.json`、校验报告。
- `data/translation_v6/`：v6 最终文本映射（628 个覆盖表）。
- `data/font/`：可渲染字符集、字形替换表、字库分析数据。
- `data/analysis/`：文本盘点/校验/分析报告与 cp932 旧表鉴定产物。
- `data/patch2/verify-*.json`：v4/v6 镜像的校验报告。
- `SHA256SUMS.txt`：最终镜像与原始 ISO 的校验和记录。

## 未包含（因体积/版权原因，保留在作者本地）

| 内容 | 说明 |
| --- | --- |
| 原始 ISO / v4 / v6 补丁镜像 | 游戏本体与 12.9GB 镜像不进仓库 |
| `data/extracted/` | LINKDATA 全条目解压数据（约 10.8GB） |
| `data/text/` | 全量文本导出（游戏原文 dump） |
| `data/rpcs3-debug/` | RPCS3 日志与解密后的 EBOOT 等游戏文件 |
| `backup/original/` | 原始 EBOOT/IDX/SFO 备份（游戏文件） |
| `data/patch2/work-*/` | 补丁中间产物与回滚 journal（可重新生成） |
| `data/font/research/` | 字体表/图集/PSV 资源等（依赖游戏文件） |

## 重建/应用（需自备原始 ISO）

### v6.2（最终版）

1. 准备原始 ISO（SHA-256 见上）；
2. 准备 `data/extracted`（原始 LINKDATA 全条目解压）与 `data/translation/out/*.zh.jsonl`；
3. 执行：
   ```powershell
   py -3 tools/build_v6.py
   py -3 tools/build_patch.py --overrides "data/translation_v6/patch_map_*.json" `
     --out-iso "data/patch2/game.zh-v6.iso" --work-dir "data/patch2/work-v6" --recreate-iso
   py -3 tools/research/build_atlas_test_iso.py `
     --payload "data/font/research/atlas_v6.bin" `
     --source-iso "data/patch2/game.zh-v6.iso" --inplace
   ```
4. 详细说明与已知限制见 `docs/32-project-completion-final.md`。

### v4（稳定回退）

见 `docs/15-final-report.md` 或 `docs/16-maintainer-notes.md`；
最终镜像 SHA-256 见上。

## 说明

- 本项目为非官方汉化研究，仅供学习交流；游戏本体及相关素材版权归原权利方所有，
  本仓库不包含任何游戏文件。
- v4 采用“借字”方案（受游戏内置子集字体限制），存在日文汉字字形、生硬措辞等已知限制；
  v6 扩展了字库并重译整合，但未完整通关测试，不保证全流程无 bug。
- 详细免责声明见 `README.md`。
