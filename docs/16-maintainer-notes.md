# 16 维护者备忘（后续接手/继续汉化必读）

本文件记录本项目后续维护需要知道的规则、坑与流程。最终状态见 `docs/15-final-report.md`。

## 1. 目录与关键文件

```
ps3trans/
├─ tools/                     # 工具链
│  ├─ ktgl.py                 # LINKDATA.IDX/BIN + 分块 zlib 读写
│  ├─ parse_text_container.py # wrapper/DataTable/XL19 解析（含控制码 clean/annotate）
│  ├─ xl19.py / repack.py     # XL 表 / 分块 zlib 重打包
│  ├─ rebuild.py              # 按 patch_map 重建条目 payload
│  ├─ iso_patch.py            # UDF 镜像原位补丁 / undo
│  ├─ build_patch.py          # 端到端：重建→重压缩(保持原形态)→打补丁→挂载/直读/undo 校验
│  ├─ prep_batches.py         # 从 all_rows.jsonl 生成唯一文本 worklist + 翻译批次
│  ├─ verify_zh_batches.py    # 批次级校验（id/token/占位符/换行/假名/空行）
│  ├─ zh_finalize.py          # 最终校验 + 用字限制(字形替换) + token→ESC + 生成 patch_map
│  └─ rpcs3_test.py           # RPCS3 headless 启动回归（清缓存、读日志判定崩溃）
├─ data/
│  ├─ extracted/NNNNN.bin     # LINKDATA 全部条目（解压后内容，约 10.8GB）
│  ├─ text/all_rows.jsonl     # 全量文本行（45,701 行，含 clean/encoding）
│  ├─ translation/            # worklist/batches/out/patch_map_*/manifest/rows_map
│  ├─ font/                   # game_text_charset.json（可渲染字符集）、game_text_map*.json（替换表）
│  ├─ patch2/                 # 补丁镜像、verify 报告、work-v4（journal 等）
│  └─ analysis/               # 盘点/校验/字形/cp932 等分析产物
└─ docs/01~16                 # 文档（16 为本文件）
```

## 2. 必须遵守的规则（踩过的坑）

1. **存储形态不可变**：原 `compressed=0` 的条目，补丁时若新 payload 放得下槽位就**保持 raw**；
   原压缩条目保持压缩。**绝不能为了省空间把 raw 条目改成分块 zlib**——会触发游戏启动崩溃
   （`Access violation writing location 0xd0041000`，见 docs/09）。`build_patch.py` 已强制该策略。
2. **译文用字必须 ⊆ 游戏内置字体可渲染字符集**：`data/font/game_text_charset.json`
   （= 游戏原文 UTF-8 文本用字 2,657 字 + ASCII + 换行/制表）。超出会显示「※」（docs/10/12）。
   `zh_finalize.py` 会自动按 `game_text_map.json` + `game_text_map_extra.json` 替换/删除；
   新增译文后若报 `unresolved chars`，把对应字加进替换表（`chars` / `words` / `words2` 段）。
3. **控制 token 不可改**：`[C1]`~`[C5]` 颜色、`[R]` 复位、`[A0]`~`[A6]` 势力、`[btn:...]` 按键图标，
   回写时由 `zh_finalize.py` 转成 ESC 字节。翻译批次里必须**原样保留**（token 内部文字也不改）。
4. **占位符与换行**：`%s`/`%d` 数量与顺序必须一致；`\n` 数量必须一致（每条都校验）。
5. **人名/地名**：统一用中文常见写法（赵云/张飞/吕布/洛阳…）；token 内部的日文名由翻译时替换。
6. **假名残留**：译文中不允许出现日文假名（`verify_zh_batches.py` 会拦截）。
7. **cp932 表**：目前只有 #17336/#17636 两张旧数据表是 Shift-JIS（**已鉴定为未使用的旧版合体关卡**，
   见 docs/14，用户已确认汜水関章节中文 → 无需翻译）。若将来确实需要翻译它们：
   `rebuild.py` 目前按 UTF-8 写回，必须先把这两个表改成 cp932 编码回写（且译文用字需 cp932 可编码）。
8. **编码/工具坑**：
   - Python 一律 `py -3`（`python` 是 Store 坏别名）。
   - 不要用 PowerShell `Get-Content|Set-Content` 处理 UTF-8 中文（默认 ANSI 会毁文件）；用 write 工具或 Python 读写。
   - 大数据文件（ISO/extracted）不入 git；磁盘余量需 > 25 GB 才能安全重建（ISO 副本 12.9 GB ×2）。

## 3. 新增/修改翻译的标准流程

```powershell
# 0) 确定条目的 scope（参考 docs/15 第 3 节；或按条目号直接指定）
# 1) 生成 worklist + 批次（例如自由模式某批条目）
py -3 tools/prep_batches.py --scope mynew --entries "17107,17108,..." --batch-chars 6000
#     → data/translation/worklist_mynew.jsonl / batches/mynew_000.jsonl / manifest_mynew.json

# 2) 翻译：每个批次产出 data/translation/out/<batch>.zh.jsonl（每行 {"id","zh"}）
#    完成后批量校验：
py -3 tools/verify_zh_batches.py mynew

# 3) 最终化（字形替换/token→ESC/生成 patch_map）：
py -3 tools/zh_finalize.py --scope mynew
#    检查输出：missing_ids=0 errors=0 unresolved=0；patch_map_mynew_entry*.json 生成

# 4) 重建补丁并全流程校验：
py -3 tools/build_patch.py --overrides "data/translation/patch_map_*.json" `
   --out-iso data/patch2/game.zh-v5.iso --recreate-iso
#    校验点：entries 全 fits、compressed_new 全 0、mount/readback/undo 通过

# 5) RPCS3 Intro 级回归：
py -3 tools/rpcs3_test.py --iso data/patch2/game.zh-v5.iso --wait 170 --clear-cache --tag v5
#    期望 crash=false, frozen=false；异常时读 data/rpcs3-debug/RPCS3-v5.log
```

## 4. RPCS3 回归与排错

- RPCS3 路径（用户环境）：`C:\MYFILES\rpcs3-v0.0.40-19295-b6ed4201_win64_msvc\emulator`，实际版本 v0.0.44-20769。
- `tools/rpcs3_test.py`：以 `--no-gui --headless` 启动指定 ISO，等待 N 秒，自动识别日志中
  `Access violation` / `Emulation has been frozen` / `Boot successful`，并把日志复制到 `data/rpcs3-debug/`。
- **启动崩溃典型特征**：`F {PPU[0x1000000] Thread (main_thread) [0x007f7078]} VM: Access violation
  writing location 0xd0041000` → 多半是 raw 条目被改成压缩存储（对照 IDX 记录 compressed 字段）。
- **文字显示「※」**：译文用了游戏字体不含的字 → 检查 `zh_finalize` 是否 0 unresolved，
  以及是否所有 scope 都用最新 `game_text_map*.json` 重新 finalize 过。
- 游戏启动前用户习惯「删除全部缓存」（RPCS3 右键游戏 → 删除全部缓存）；`rpcs3_test.py --clear-cache`
  会删除 `emulator/cache/BLJM61347` 与 `dev_hdd1/caches`。

## 5. 交付前检查清单

- [ ] `zh_finalize.py` 所有 scope：missing_ids=0、errors=0、unresolved=0
- [ ] 全部 patch_map 的译文字符 ⊆ `game_text_charset.json`（可跑 docs/15 里的统计脚本）
- [ ] `build_patch.py`：条目数正确、全部 fits、`compressed_new` 全 0、mount/readback/undo 通过
- [ ] `rpcs3_test.py`：crash=false、frozen=false
- [ ] ISO SHA-256 / 大小记录；原始 ISO hash 未变
- [ ] 更新 `docs/15-final-report.md` 的版本/hash/统计；`README.md` 状态
- [ ] git commit（大文件已 .gitignore）

## 6. 版本历史（补丁镜像）

| 版本 | SHA-256 | 说明 |
| --- | --- | --- |
| v1（初版） | `4F67CD77…80325B` | 24 条目 9,927 行；启动崩溃（#1 被改压缩）|
| v1（修复） | `B9198CF5…6F8A` | 恢复 raw 存储，可启动 |
| v1（字形修复） | `54F1A7F3…7A537` | 修「※」（按固件字体 9,820 字，后被推翻）|
| v2 | `0C7956A7…41A9A` | +ADV 主线剧情（396 条目 12,312 行），按内置字体 2,657 字重做用字 |
| v3 | `EA64D594…A5AC5` | +战斗事件对白（485 条目 14,301 行），修「※」到位 |
| **v4（最终）** | **`F00CF9F0…2E85`** | +战场情报/关卡数据/教程/战斗播报（628 条目 34,242 行）+ 顺句优化 |

## 7. 回滚

```powershell
py -3 tools/iso_patch.py --undo --iso data/patch2/game.zh-v4.iso `
   --journal data/patch2/work-v4/journal-zh-v1.json
```
回滚后副本 SHA-256 应等于原始 ISO（`4EC35F9D…9310D`）。

## 8. 已知未做事项（按优先级）

1. **完美字库**（解决借字/生硬的根本）：需逆向/扩展游戏内置字库（调研与路线见 docs/17-font-expansion-research.md；工具/先例/下一步计划均已列出）。
2. 全流程试玩与 bug 排查（用户尚未完整通关）。
3. 图片/影片/奖杯/ EBOOT 文字汉化（用户此前明确不做）。
4. cp932 旧表（已确认不需要）。
5. 全量润色/术语统一（可在现有 patch_map 上做二次校对）。

---

## 12. v6 完结后的补充（2026-12-13）

- 最终版 **v6.2**：data/patch2/game.zh-v6.iso
  SHA-256 13d98ffd422509ec4bbf83278bdb9cb19f53e313c7ef2f1d1dfd281b474f5f1b
  —— 自然译文 + 字库扩展（载体槽位），可读性优于 v4，但改动 LINKDATA #7 图集，风险高于 v4。
- 稳定回退 **v4**：data/patch2/game.zh-v4.iso
  SHA-256 F00CF9F012288113821765BE21EF2E8B7356604C4BC0C4D03584C4639DAE2E85
  —— 只改文本、不改字库。
- **v6 不需要任何 RPCS3 patch**；如曾启用 v5 试验补丁，请清空 patches/ 并删除
  config/patch_config.yml。
- 最终交付/交接说明见 [docs/32-project-completion-final.md](32-project-completion-final.md)；
  v6 全部 412 条字级替换见 [docs/31-v6-substitutions.md](31-v6-substitutions.md)。
- 自然译文底稿 data/translation/out/*.zh.jsonl（15,624 条）是最有价值的资产，请勿删除；
  改 v6 文本/字库前先备份 data/translation_v6/ 与 data/font/research/atlas_v6.bin。

