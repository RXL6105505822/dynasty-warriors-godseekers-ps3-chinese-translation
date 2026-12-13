# 《真·三国无双：英杰传》PS3 版汉化项目

目标：为 PS3 游戏 **真・三國無双 英傑伝**（Shin Sangoku Musou - Eiketsuden，日版，BLJM61347）
制作中文补丁：把游戏内可解析文本（系统 UI、教程/事典、剧情、战斗对话、战场情报、播报等）
日译中；图片/影片/奖杯等按约定不处理。

> **状态（2026-12-13，项目完结）**：汉化工作按用户决定完成。
> - **最终版 v6.2**：`data/patch2/game.zh-v6.iso`（12,891,914,240 B）
>   SHA-256 `13d98ffd422509ec4bbf83278bdb9cb19f53e313c7ef2f1d1dfd281b474f5f1b`
>   —— 基于**第一次翻译的自然中文底稿**重译整合 + 扩展游戏内嵌字库；文本可读性明显优于 v4。
> - **稳定回退版 v4**：`data/patch2/game.zh-v4.iso`（12,891,914,240 B）
>   SHA-256 `F00CF9F012288113821765BE21EF2E8B7356604C4BC0C4D03584C4639DAE2E85`
>   —— 只改文本、不改字库，风险最低。
> - **原始 ISO 未被修改**（`4EC35F9D…9310D`）；所有补丁只改 ISO 副本。
> - **v6 不需要任何 RPCS3 内存补丁**：请确保 `patches/` 为空、`config/patch_config.yml` 不存在。
>   （v5 时期的 patch 试验已废弃，旧文件勿再启用。）
> - **未完整通关测试**，不保证全流程零 bug；v6 改动字库，恶性问题风险理论上高于 v4。
>   如遇异常，直接启动 v4 回退。
> - 最终交付说明见 **[docs/32-project-completion-final.md](docs/32-project-completion-final.md)**；
>   v6 替换清单见 [docs/31-v6-substitutions.md](docs/31-v6-substitutions.md)；
>   维护/交接必读 [docs/16-maintainer-notes.md](docs/16-maintainer-notes.md)。

## 快速开始（RPCS3，测试版本 v0.0.44-20769）

1. 启动 `data/patch2/game.zh-v6.iso`（推荐）或 `data/patch2/game.zh-v4.iso`（回退）；
2. 启动前建议对游戏执行「删除全部缓存」；
3. 若曾启用过补丁，请清空 RPCS3 `patches/` 并删除 `config/patch_config.yml`；
4. 回退：直接启动 v4 镜像即可（两个版本无需额外配置）。

## 复现 v6（约 2~3 分钟）

```powershell
cd C:\Users\ranxi\Documents\deepseek-harness\ps3trans

# 1) 生成 v6 文本映射 + 字库图集
py -3 tools/build_v6.py

# 2) 以原始 ISO 为源重建文本 ISO
py -3 tools/build_patch.py --overrides "data/translation_v6/patch_map_*.json" `
  --out-iso "data/patch2/game.zh-v6.iso" --work-dir "data/patch2/work-v6" --recreate-iso

# 3) 原位替换字体图集（LINKDATA #7）
py -3 tools/research/build_atlas_test_iso.py `
  --payload "data/font/research/atlas_v6.bin" `
  --source-iso "data/patch2/game.zh-v6.iso" --inplace

# 4) RPCS3 回归
py -3 tools/rpcs3_test.py --iso "data/patch2/game.zh-v6.iso" --wait 30 --tag verify-v6
```

前提：`data/extracted`（原始 LINKDATA 全条目解压）与 `data/translation/out/*.zh.jsonl`
（自然译文底稿）必须存在；字体依赖 `C:\Windows\Fonts\NotoSansSC-VF.ttf`，图像处理用 Pillow。

v4 重建流程（借字汉化，不碰字库）见 [docs/15-final-report.md](docs/15-final-report.md)。

## 项目结构

```
ps3trans/
├─ README.md                 本文件
├─ backup/original/          原始文件备份（LINKDATA.IDX、PARAM.SFO、EBOOT.BIN）
├─ docs/                     全部文档
│   ├─ 01~07                 格式/文本/字库/补丁方案/重建原理
│   ├─ 08~14                 v1~v4 各轮进度、cp932 鉴定
│   ├─ 15 / 16               v4 最终报告（历史）/ 维护者备忘
│   ├─ 17~30                 字体扩展、PSV 资源、EBOOT patch 试验、v5c/v6/v6.1/v6.2
│   ├─ 31                    v6 全部 412 条字级替换清单
│   └─ 32                    **最终交付/交接说明**
├─ tools/                    完整工具链（解析/重建/补丁/校验/RPCS3 回归/字库分析）
├─ data/
│   ├─ extracted/            LINKDATA 全条目解压（约 10.8GB，不入 git）
│   ├─ text/                 全量文本解析（all_rows.jsonl 45,701 行）
│   ├─ translation/          自然译文底稿、批次、v4 patch_map、校验报告
│   ├─ translation_v6/       v6 映射（自然译文 + 必要字级替换 + 载体编码）
│   ├─ font/                 字库分析、替换表、字体图集（research/ 本机）
│   └─ patch2/               v4/v6 镜像、journal、构建与校验产物
└─ Shin Sangoku Musou - Eiketsuden (Japan)/   原始 ISO（只读）
```

## 技术要点（详见 docs/）

- **LINKDATA**：IDX 23,745 条 × 32B `{offset, inflated, stored, compressed}`；条目 raw 或分块 zlib；
  文本为 wrapper → DataTable → XL19（StringPointer + ESC 控制码）。
- **原位补丁**：只改 `LINKDATA.BIN/IDX` 副本字节，UDF 文件大小不变；journal 可回滚；
  raw 条目不能改成压缩存储（会启动崩溃，docs/09）。
- **v4 借字汉化**：译文用字限制在游戏内嵌子集字体可渲染的 2,657 字集合内，否则显示「※」（docs/10/12/14）。
- **v6 字库扩展**：字符码表 + 32px 字形矩形表 + LINKDATA #7 图集（2048² DXT5，字形在 alpha）；
  用"载体槽位"方案（空闲槽重绘为简体字、文本编码为载体字符），全部槽位 2,721，
  并只取 32px 宽 CJK/假名槽；详见 docs/19~30。

## 已知限制（交付说明）

1. **未完整通关**，不保证全流程汉化效果与零 bug；
2. v6 改动字库（LINKDATA #7），未知风险高于 v4；异常时回退 v4；
3. 部分文本仍为日文/占位（path(0,5) 未识别显示行、部分大字号系统提示、story2 #22197 的 v4 回退）；
4. 自然译文自身存在少量早期错字/病句，未逐行润色；v6 另有 412 条字级同义/字形替换（docs/31）；
5. 图片/影片/奖杯/EBOOT/PARAM.SFO 内文字、BGM/语音未汉化；
6. RPCS3/PS3 系统自身中文提示缺字属模拟器字体回退问题，与本汉化无关；
7. 兼容性仅验证 RPCS3 v0.0.44-20769。

## 免责声明

非官方汉化研究，仅供学习交流；原始 ISO 未被修改，请自行承担使用风险。
