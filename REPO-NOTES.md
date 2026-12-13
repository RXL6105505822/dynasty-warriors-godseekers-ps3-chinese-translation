# 仓库内容说明（REPO NOTES）

本仓库是《真·三国无双：英杰传》（PS3 日版 BLJM61347）非官方汉化项目的**工程产物仓库**：
文档、工具链、翻译底稿、字体/字符映射、校验报告等。

## 已包含

- `README.md`：项目说明、最终补丁信息、快速开始、限制与免责声明。
- `docs/`：全部中文文档（01 ISO/容器格式、02 LINKDATA 格式、03 文本盘点、04 字库分析、
  05 补丁方案、06 可行性、07 重建、08~13 各轮进度、14 cp932 表鉴定、15 最终报告、16 维护者备忘、17 字库修复/扩展调研、18 PSV 官方繁中版资源提取进度、19 字体定位进展、20 字体系统定位成功、21 字体修改途径验证、22 RPCS3 内存补丁路线调试、23 字库改造工具链与可行性、24 v5 字体扩充版构建、25 v5c 载体槽位方案、26 v5c 统一字体、27 字体修复、28 v6 自然译文重译整合）。
- `tools/`：完整工具链（KTGL/LINKDATA 解析、XL19 文本容器解析、重建、ISO 原位补丁、
  翻译批处理/校验、字形替换、RPCS3 headless 回归测试等）。
- `data/translation/`：全部翻译底稿（批次、译文输出、逐行回写表 `patch_map_*.json`、最终文本、校验报告）。
- `data/font/`：游戏可渲染字符集（`game_text_charset.json`）、字形替换表
  （`game_text_map.json` / `game_text_map_extra.json`）、字库分析数据。
- `data/analysis/`：文本盘点/校验/分析报告以及 cp932 旧数据表的鉴定产物。
- `data/patch2/verify-v4.json`：最终补丁镜像（v4）的完整验证报告。
- `SHA256SUMS.txt`：最终补丁镜像与原始 ISO 的校验和记录。

## 未包含（因体积/版权原因，保留在作者本地）

| 内容 | 说明 |
| --- | --- |
| 原始 ISO / 补丁 ISO | 游戏本体与 12.9GB 补丁镜像不进入仓库 |
| `data/extracted/` | LINKDATA 全条目解压数据（约 10.8GB） |
| `data/text/` | 全量文本导出（数十 MB 的游戏原文 dump） |
| `data/rpcs3-debug/` | RPCS3 运行日志与解密后的 EBOOT 等游戏文件 |
| `backup/original/` | 原始 EBOOT/IDX/SFO 备份（游戏文件） |
| `data/patch2/work-*/` | 补丁中间产物与回滚 journal（可重新生成） |

## 重建/应用补丁（需自备原始 ISO）

1. 准备原始 ISO（SHA-256 `4EC35F9DE78D0CFBE9171D6CEA692F3C7748C46B173F9EACB70E80692089310D`）。
2. 参考 `docs/15-final-report.md` 第 9 节或 `docs/16-maintainer-notes.md` 第 3 节：
   用 `tools/zh_finalize.py` 生成 patch_map，再用 `tools/build_patch.py` 生成补丁副本，
   `tools/rpcs3_test.py` 做启动回归。
3. 最终镜像（v4）SHA-256：
   `F00CF9F012288113821765BE21EF2E8B7356604C4BC0C4D03584C4639DAE2E85`。

## 说明

- 本项目为非官方汉化研究，仅供学习交流；游戏本体及相关素材版权归原权利人所有，本仓库不包含任何游戏文件。
- 汉化采用“借字”方案（受游戏内置子集字体限制），存在日文汉字字形、生硬措辞等已知限制；
  未完整通关测试，不保证全流程无 bug。详见 `docs/15-final-report.md`。
