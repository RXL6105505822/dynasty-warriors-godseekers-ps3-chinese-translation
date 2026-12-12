# 09 RPCS3 启动崩溃修复：不要把 raw 条目改成压缩存储

日期：2026-12-13 ｜ 影响版本：game.zh-v1.iso（旧）→ **已修复，新镜像 `B9198CF5…6F8A`**

## 1. 现象（用户反馈 + 日志）

RPCS3（v0.0.44-20769，GUI）启动 `data/patch2/game.zh-v1.iso` 时崩溃：

```
F {PPU[0x1000000] Thread (main_thread) [0x007f7078]} VM: Access violation writing location 0xd0041000 (unmapped memory)
```

日志（已备份 `data/rpcs3-debug/RPCS3-crash-v1.log`）显示崩溃发生在：

- `KtglFsThread_Bdvd` 线程刚打开 `/dev_bdvd/PS3_GAME/USRDIR/LINKDATA.BIN`（fd=3）并做 fstat 后；
- `main_thread` 在 PPU 地址 `0x007f7078` 访问 `0xd0041000`：该地址正好在 **主线程栈顶 0xd0040fff 之上**，属于 **栈溢出/越界写**；
- 崩溃前打开的无一例外都是 `LINKDATA.BIN`，说明与 LINKDATA 数据解析有关。

## 2. 定位过程（用同一份 RPCS3 复现）

本机 RPCS3 位于 `C:\MYFILES\rpcs3-v0.0.40-19295-b6ed4201_win64_msvc\emulator`（实际版本 v0.0.44-20769），
用 `--no-gui --headless` 运行，配合"删除全部缓存"（删除 `cache/BLJM61347`、`dev_hdd1/caches`）复现，
日志读取/判定脚本：`tools/rpcs3_test.py`。

| 测试 | 用的 ISO | 结果 | 日志 |
| --- | --- | --- | --- |
| 基线 | **原始 ISO**（未打补丁） | 无崩溃，正常加载 LINKDATA/开始加载 BGM | `RPCS3-orig-test.log` |
| A | 只打 **23 个剧情条目**（不含 #1） | 无崩溃，进展到 0:03:09 加载 bgm（标题/菜单阶段） | `RPCS3-story-only.log` |
| B | **只打 #1，但保持原样存储（raw）** | 无崩溃，同样到 0:03:09+ | `RPCS3-v-raw1.log` |
| C | **只打 #1，且改成分块 zlib 存储** | **复现崩溃**：`[0x007f7078] VM: Access violation writing location 0xd0041000`，与用户日志完全一致 | `RPCS3-bug-compressed.log` |
| D | 修复后的完整补丁 ISO（#1 + 23 剧情条目，全部保持原样存储） | 无崩溃，进展到 0:03:19（超过旧版崩溃点 0:01:48） | `RPCS3-v1b.log` |

结论：**崩溃与译文内容无关**（同样译文 raw 存储不崩；内容为空的压缩存储也崩），
是"**把原本 raw（`compressed=0`）的 LINKDATA 条目 #1 改成分块 zlib（`compressed=1`）**"导致的。
旧补丁为了"省空间"把 #1 从 raw 转 zlib（782,448→172,672 B），但游戏在启动早期读取 #1 的代码路径
对压缩条目处理有缺陷（PPU 栈溢出）。原始游戏里 #1 是 raw 存储；与 #1 同类的早期系统/UI 数据都保持 raw 即可。

## 3. 修复

1. 本轮译文使 #1 从 782,448 B **缩短**到 752,100 B，而原槽位是 782,592 B → **raw 存储完全放得下**，无需压缩。
2. 修改 `tools/build_patch.py` 存储策略：**优先保持原条目的存储形态**
   - 原 `compressed=0` 的条目：新 payload 放得进槽位就继续 raw；只有放不下时才转 zlib；
   - 原 `compressed=1` 的条目：继续压缩存储；
   - 不再"取更小者"。
3. 用新策略重打补丁，得到修复镜像 **`data/patch2/game.zh-v1.iso`**：
   - SHA-256：`B9198CF5E5683532F483B4FC19A035FE3DDD417D9F8F4DE036151E72C6B56F8A`
   - 大小：12,891,914,240 B（与原始 ISO 一致）
   - 24 个条目全部 `compressed=0`（原样存储），`#1`：offset `438,016`，inflated/stored = `752,100`（槽位 782,592，余量 30,492 B）
   - 原始 ISO 未被修改（SHA-256 仍 `4EC35F9D…9310D`）

## 4. 修复后验证

- **文本完整性（独立脚本）**：从 ISO 按 IDX 直读 24 个条目→解压→解析→与 patch_map 比对：**9,927/9,927 行一致，0 不符**；未覆盖行保持原文。
- **挂载**：可挂载为 `PS3VOLUME`/UDF，`LINKDATA.BIN/IDX` 大小不变。
- **RPCS3 实测**：同一份 RPCS3（v0.0.44-20769）headless 跑 200 s，**无 Access violation、无 frozen**，日志显示正常读取 LINKDATA、加载 BGM/ATRAC、进入标题/菜单阶段（模拟时间 0:03:19，远超旧版崩溃点 0:01:48）。
- **IDX**：24 个目标条目的记录被更新（offset 不变；inflated/stored 变化；compressed 保持 0），其余记录不变。

## 5. 复现/回归方式

```powershell
cd C:\Users\ranxi\Documents\deepseek-harness\ps3trans
# 重新构建（自动:原 raw 保持 raw）
py -3 tools/build_patch.py --overrides "data/translation/patch_map_entry1_entry1.json" "data/translation/patch_map_story1_entry*.json" ^
    --out-iso data/patch2/game.zh-v1.iso --recreate-iso
# RPCS3 自动回归（用本机 RPCS3 headless；会清缓存，约 3 分钟）
py -3 tools/rpcs3_test.py --iso data/patch2/game.zh-v1.iso --wait 200 --clear-cache --tag verify
# 期望输出: crash=false, frozen=false
```

## 6. 遗留风险

1. 游戏后续是否会因其他"原始 raw 文本条目"的译文过长而必须转压缩，仍需在扩展补丁时注意：
   **raw 文本条目一旦放不下，优先考虑压缩前先验证 RPCS3 启动/加载是否正常**（或压缩后在该条目加载时机做快速回归）。
2. 本修复只解决启动崩溃；显示效果（缺字/排版）仍需人工进游戏确认。
3. 若 RPCS3 升级，历史行为可能变化；当前修复对原始存储形态的保持是更保守、更接近原盘的策略。
