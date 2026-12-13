# 22 RPCS3 内存补丁路线调试：补丁已能加载，但启用状态未生效（需一次 GUI 验证）

日期：2026-12-13 ｜ 未改动 v4 镜像与游戏文件

## 1. 背景

字体扩充需要改写 EBOOT 里的字符码表。直接替换 EBOOT.BIN 为 ELF 已证明会让 RPCS3 在 ISO 加载阶段退出（docs/21），
因此转向 **RPCS3 patch.yml 内存补丁**（在 PPU 内存中改写字符码表，不动 EBOOT 文件）。

## 2. 从 RPCS3 源码确认的事实

- PPU 可执行文件哈希：`PPU-556694bcddad07785e1dfde5d68b8905955bb1f9`
- 字体字符码表虚拟地址：`0x008045C8`（第 i 项地址 = `0x008045C8 + i*4`）
- patch 文件搜索位置（实测 RPCS3 启动时会创建/读取）：`emulator/patches/`
  - 全局：`patches/patch.yml`、`patches/imported_patch.yml`
  - 按游戏：`patches/<TITLEID>_patch.yml`（如 `BLJM61347_patch.yml`）
- 启用状态：`emulator/config/patch_config.yml`，结构为
  `PPU-<hash> → <patch 描述> → <Games 标题> → "<SERIAL>" → "<APP_VER>" → enabled: true`
  （源码 `patch_engine::load_config` / `save_config` 确认）
- 应用日志：成功时打印 `PAT: Applied patch (hash=..., description=..., author=..., patch_version=...)`；
  失败/跳过也有 warning。**我们所有测试都没有出现该日志**，而 `PPU executable hash` 行是 warning（无 `(<- N)`），
  说明 patch 数据没有被 apply。

## 3. 本轮实测

| 测试 | 结果 |
| --- | --- |
| 全局 patch.yml + PPU hash key + 精确 Games/version + enabled | 无错误，但无 `Applied patch` |
| 标题 patch `<BLJM61347>_patch.yml` + 约定 key 变体 `BLJM61347-PPU-...` | 同上 |
| imported_patch.yml | 同上 |
| All/All（title/serial/version 全 All） | 同上 |
| 版本列表 [01.00, 01.02] 与 [All] | 同上 |
| 故意写坏 YAML | RPCS3 报 `Failed to load patch file ...` → 证明文件路径/读取逻辑正常 |
| 全局与标题两份同描述补丁 | 出现 `A higher or equal patch version already exists` → 证明两份文件都被解析 |

结论：**patch 文件加载链路是通的，但 enabled 状态没有生效**（patch_config.yml 的结构/键值可能与
实际 GUI 保存格式仍有差异，或需要 Gui 初始化 Patch Manager 后才能启用）。测试补丁文件已清理。

## 4. 已准备好的可见测试补丁（等待一次 GUI 启用）

为验证“一行内存补丁能否真正改变游戏文字”，已在 RPCS3 中放置：

- `emulator/patches/BLJM61347_patch.yml`：
  - `PPU-556694...` → `FontTableTest` → Games `BLJM61347`（version All）
  - Patch: `[ be32, 0x008067a0, 0x0000005A ]`
  - 含义：把字符 **`設`** 的码表项改为 `Z`（`設` 的字形槽仍保留，但 `設` 不再映射）
  - 若生效：设置界面标题 “環境設定” 会变成 **“環境※定”**（`設` 变成缺字 ※），一眼可辨
- `emulator/config/patch_config.yml`：已按源码格式预置 `enabled: true`

## 5. 需要人工做的 GUI 操作（一次）

1. 打开 RPCS3（不要先启动游戏）；
2. 在游戏列表中 **右键 v4 ISO → Manage Game Patches（管理游戏补丁）**；
3. 确认列表里出现补丁 **FontTableTest**，勾选/启用它，点 OK/Apply；
   - 这一步会由 RPCS3 官方写入正确的 `patch_config.yml`；
4. 启动游戏，进入设置界面（如上次的「環境設定」页面），截图；
5. 告知“已启用/截图已给”即可。

如果设置界面显示 **環境※定** → 内存补丁路线成立，随后即可批量生成字库补丁；
如果仍显示 **環境設定** → 说明补丁未生效，我会改走其它方案（例如 GUI 导出的配置格式差异、或研究 SELF 重打包）。

## 6. 清理状态

- 测试 ISO、临时 patch 文件已删除；RPCS3 配置 `Compatible Savestate Mode=false`、全屏=true；
- 仅保留上述“可见测试补丁”两份文件，供本轮人工验证使用；用户验证后可随时删除。
