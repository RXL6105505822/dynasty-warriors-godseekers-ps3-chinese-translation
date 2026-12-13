# 21 字体方案验证：EBOOT 修改途径实验（ELF 替换失败 / RPCS3 内存补丁路线）

日期：2026-12-13 ｜ 只读分析 + 一次性测试镜像（已删除） ｜ 未改动 v4 镜像与原始 ISO

## 1. 本轮目标与结果速览

| 事项 | 结果 |
| --- | --- |
| 用户手动 savestate（世界地图，Ctrl+S） | **成功**，`BLJM61347_1_0.SAVESTAT.zst`（32MB，解压 91MB）；已在其中找到游戏文本与 5 个 G1T 纹理 |
| 字体系统定位（EBOOT 码表+矩形表、LINKDATA #7 alpha 图集） | **完成**（docs/20） |
| PSV 官方繁中字体表解析（3,221 chars / 3,214 glyphs） | **完成**（`data/font/research/psv_font_table.json`） |
| PSV 图集解码（DXT5 / ETC2 / ETC2A8 尝试） | **失败：仍为 tiled/swizzled**，需 Morton/PSV tiling 去 swizzle（未解决） |
| **EBOOT ELF 替换测试**（把解密 ELF 填零到 SELF 同尺寸后替换 EBOOT.BIN） | **失败**：RPCS3 在 "Loading ISO" 后立即退出（12s，日志 99 行）；控制组 v4 正常（62s，日志 54k 行） |
| **RPCS3 patch.yml 内存补丁路线**（不改 EBOOT 文件，运行时改写 PPU 内存中的字符表） | **已找到可行接口**，但测试补丁未被 RPCS3 应用（缺 patch 启用状态）——见 §3 |

## 2. 关键新数据

- EBOOT ELF 段映射（ELF64 BE，ph0 off=0, vaddr=0x10000, filesz=0xABA748）：
  - 字符码表 VA = **0x008045C8**（文件偏移 0x7F45C8 + 0x10000）
  - 字形矩形表 VA = **0x00807068**
- PPU 可执行文件哈希（RPCS3 patch 用）：**`PPU-556694bcddad07785e1dfde5d68b8905955bb1f9`**
- 测试 patch.yml（be32 改一个字符码表项）已写入 RPCS3 patches 目录并启动测试：
  - RPCS3 日志只有 `PAT: Loading patch config file .../config/patch_config.yml`，**没有补丁应用记录**；
  - 去掉文件后已清理（RPCS3 patches 目录恢复为空、root patch.yml 已删除）。
- 结论：RPCS3 0.0.44 的 patch 需要 **Patch Manager 里启用**（或用 `patch_config.yml` 预置启用状态），
  否则不会应用。启用后即可对 **字体字符表所在的 PPU 内存** 做运行时改写，无需修改 SELF。

## 3. 两条路线评估

### 路线 A（推荐）：ISO 只改图集 + RPCS3 patch.yml 改字符表

补充（本轮后续从 RPCS3 源码确认）：
- patch 文件搜索路径 = get_config_dir()/patches/（即 emulator/config/patches/）：
  - 全局：config/patches/patch.yml + config/patches/imported_patch.yml
  - 按游戏：config/patches/<TITLEID>_patch.yml（如 BLJM61347_patch.yml）
- 启用状态存于 config/patch_config.yml，YAML 结构（源码 save_config 确认）：
  PPU-<hash> → <patch 描述> → <Games 里的标题字符串> → <SERIAL> → <APP_VER> → enabled: true
- 实测：放入 config/patches/BLJM61347_patch.yml 与对应 patch_config.yml 后，RPCS3 只记录
  PAT: Loading patch config file，日志中没有补丁加载/应用记录（可能成功加载但不打印，也可能未启用），
  需下一轮用 GUI Patch Manager 或内存校验确认；测试文件已清理。

- ISO 内 `LINKDATA #7` 图集：alpha 通道重绘 + DXT5 重编码（同尺寸原位）→ 可随 ISO 分发；
- 字符表映射：RPCS3 `patch.yml` 内存补丁（每个字符项一条 `be32`，约 2,700 条，或只改需要变更的 ~几百条）；
- 需要确认 patch 启用机制：patch_config.yml 格式未解析（RPCS3 源码/文档待查），或由用户在 Patch Manager 一次性启用；
- 优点：不改 EBOOT 文件、风险低、v4 可回滚；缺点：补丁需随项目分发并启用。

### 路线 B：EBOOT 文件替换（已否定）
- 把解密 ELF 补零后替换 ISO 内 EBOOT.BIN：RPCS3 在 ISO 加载阶段直接退出 → 不可行。
- 其他 EBOOT 文件修改（SELF 重加密/重签名）需密钥与工具链，难度高，暂缓。

### 图集字形来源
- PSV 官方繁中图集：需解决 PSV tiling/swizzle（fmt_g1m 记录类型 0x12 的 mortonWidth=8；PSV 实际布局待定）；
- **TTF 栅格化（备用且更简单）**：32px 渲染思源黑体/微软雅黑等，按原图集 ASCII 字形校准尺寸；
  先用于打通"重绘槽位 → 显示新字"的端到端验证。

## 4. 下一步（按优先级）

1. 解决 **RPCS3 patch 启用**：
   - 方案 a：查 RPCS3 源码/文档中 `patch_config.yml` 格式，直接预置启用；
   - 方案 b：请用户在 RPCS3「Manage Game Patches」中启用测试补丁（一次操作），并截图验证；
2. 用 TTF 字形先做一个**最小端到端验证**：选 3–5 个新汉字，重绘到图集空余槽位，
   用 patch.yml 把对应字符码映射过去，游戏里显示出来（用户截图确认）；
3. 验证通过后，再统计全量用字/槽位并批量生成 v5 字体补丁；
4. 并行研究 PSV 图集去 swizzle（作为官方字形来源，可选）。

## 5. 清理与安全

- 测试 ISO `data/patch2/test-eboot-elf.iso`（12.9GB）已删除，磁盘剩余约 57.4GB；
- RPCS3 测试补丁文件已删除，patches 目录恢复为空；`Compatible Savestate Mode=false`、全屏=true 已还原；
- 用户 savestate 保留：`emulator/savestates/BLJM61347/BLJM61347_1_0.SAVESTAT.zst`（后续分析用）。
