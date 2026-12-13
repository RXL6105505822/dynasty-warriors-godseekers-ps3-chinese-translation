# 19 字体定位进展（第二轮）：纹理/EBOOT/码表扫描 + RPCS3 savestate 尝试

日期：2026-12-13 ｜ 只读调研，未改动任何游戏文件

## 1. 本轮做了什么

在 docs/18（PSV 官方繁中版资源已解包、官方繁中文本确认）基础上，继续定位字体资源：

### 1.1 PS3 G1T 纹理全量扫描（两轮启发式）

- 第一轮（`tools/research/glyph_atlas_scan.py`）：解码全部 G1T 纹理，按"单色/前景比例/边缘密度"打分，
  3352 个候选；抽查前若干为特效/烟雾/贴图，不是字形图集。
- 第二轮（`tools/research/glyph_atlas_scan2.py`）：加入**网格周期性**（FFT）评分 + 尺寸≥128 过滤；
  1222 个候选，Top 候选经人工看图全部为**烟尘/粒子/贴图**（如入口 16391-16649 系列为烟雾粒子图集），
  仍不是字库。
- 结论：**PS3 的字体不在 G1T 纹理里**（至少不是常规 RGBA/DXT 纹理）。

### 1.2 PS3 EBOOT 数据段分析

- EBOOT.elf（RPCS3 解密）中未发现 G1N/TTF/font/glyph 字符串；数据区 0x801cd0 处的 16 字节周期表
  仅约 70 条记录（远小于 2,657 字），不是全量字形度量表。
- 对整份 EBOOT 做了 SJIS/Big5 双字节码表密度扫描（`tools/research/sjis_big5_scan.py`）：
  未发现 2,657 字规模的 SJIS 码表（唯一命中为一段 UTF-8 日文字符串）。

### 1.3 PSV eboot 结构确认

- PSV `eboot.bin` 是 **SELF 包装 + 内部明文 ELF32 ARM**（ELF 头在 0xA0，5 个 program header），
  与 PS3 解密后的 EBOOT 一样可静态分析；SELF/ELF 的 program header 与 SELF 头部字段仍需精确解析
  （本轮尝试解析时发现 SELF 头的 phdr_offset 与内嵌 ELF 的 e_phoff 存在偏移关系，待下一轮修正）。

### 1.4 RPCS3 savestate 自动化尝试（未成功）

目的：在游戏运行到文字界面时创建 savestate，从**运行时内存**中定位字体（若字体由 LINKDATA 载入，
内存中会出现其原始字节/格式；若是静态内嵌，内存中也会有字形位图与码表），再反查游戏文件。

尝试方式：
1. `rpcs3.exe --no-gui <v4 ISO>` 启动成功（窗口标题显示 50-60 FPS、Vulkan、BLJM61347），
   用 SendInput 发送 Ctrl+S → 未生成 savestate。
2. GUI 模式（临时把 config.yml 的 `Start games in fullscreen mode` 改为 false，测完已还原），
   分别对主窗口/游戏窗口 SetForegroundWindow + SendInput + PostMessage(WM_KEYDOWN) + keybd_event
   发送 Ctrl+S → 仍未生成 savestate（`emulator\savestates\` 为空）。
3. 每次测试后 RPCS3 进程已终止，config 已还原；未改动游戏文件与 v4 镜像。

结论：**RPCS3 的 Ctrl+S 快捷键无法通过合成输入触发**（可能只接受真实键盘焦点/窗口消息）。

## 2. 下一步（需要一次人工 GUI 操作）

请在 **RPCS3 已运行游戏并显示文字界面**（标题画面/主菜单/教程均可）时，按 **Ctrl+S**
（或 RPCS3 菜单里的"保存状态/Save State"）创建一次 savestate。
生成的文件在 `C:\MYFILES\rpcs3-v0.0.40-19295-b6ed4201_win64_msvc\emulator\savestates\` 下
（文件名类似 `BLJM61347_*.SAVESTAT`）。

之后我会：
1. 解析 savestate（zip/内存镜像格式），提取 PRX/PPU/RSX 内存；
2. 在内存中搜索已知文本与字体特征（G1N/G1T/TTF/字形位图/码表），定位字体在内存中的形态；
3. 用内存中的字体字节反查 LINKDATA 条目，找到对应字体资源；
4. 对 PSV 官方繁中版重复思路（其 eboot 为明文 ELF，也可直接分析），提取中文字形数据。

若不想操作 GUI，也可继续纯静态深挖（PSV ELF 结构、PSV 纹理 ETC1 解码），但会明显更慢。

## 3. 产物与状态

- 新增只读脚本：`tools/research/glyph_atlas_scan.py`、`glyph_atlas_scan2.py`、`sjis_big5_scan.py`、
  `rpcs3_savestate_try.py`、`rpcs3_savestate_gui.py`
- 候选纹理 PNG 存于 `data/font/research/glyph-candidates*`（本地，不入 git）
- 游戏文件、v4 镜像、RPCS3 配置均未被永久修改
