# 17 字库修复/扩展方案调研（目标：正常显示绝大多数中文汉字）

日期：2026-12-13 ｜ 性质：**只读调研**，本轮未改动任何游戏文件 ｜ 结论先行、方案分级见 §5

> **勘误（2026-12-13）**：初稿曾误记「本作已有 PS3 民间汉化（tomas1985）」——经复核，所引贴吧链接
> 实为《调查局：幽浮解密》PS3 汉化帖，与本作无关；公开渠道（A9VG/gmerago 的 PS3 中文游戏全集、
> 专项搜索）均**未发现本作 PS3 民间汉化**。因此「参考现有 PS3 汉化」路线不成立，详见 §3.4、§5。

## 1. 目标与当前状态

- 现状（v4 定稿）：汉化文本已用「借字方案」控制在游戏可渲染的 **2,657 字**（= 游戏原文用字集）内，
  因此不存在「※」，但译文中会出现日文汉字/异体字、被删的语气词、近义/形近替换，读起来偏生硬。
- 目标：修复/扩展游戏字库，使译文能直接用 **现代汉语常用字（约 3,500～4,000 字）** 正常显示，
  从根本上消除「借字」带来的显示与文法问题。
- 约束：现有 v4 补丁镜像 `data/patch2/game.zh-v4.iso`（SHA-256 `F00CF9F0…2E85`）**不得删除/覆盖**，
  它是唯一可直接回归的基线；新方案必须另存新版本并保留回退能力。

## 2. 已确认的事实（本项目此前多轮验证）

1. **游戏可渲染字符集 = 游戏原文用字集（2,657 字 + ASCII）**：
   实机录像逐帧比对显示，凡是原文用字集中的字都能显示，之外的（哪怕在 JIS X 0208/0213 内，
   如 些/但/也/，）都被显示为「※」。→ 游戏用的是**按游戏文本子集化的内置字体/字形集**，
   而不是 PS3 固件系统字体的完整字表（见 docs/12、docs/14）。
2. **静态扫描未找到常见字体资源**（docs/04 + 本轮复核）：
   - LINKDATA 全部 12,462 个非空条目：**G1N 字体（PS3 大端 `G1N_0000` / 小端 `_N1G0000`）0 个**；
     TTF/OTF（`OTTO`/`glyf`/`cmap`/`ttcf`）0 个；UTF8TBL 反序 UTF-8 字符表 0 个。
   - 用 RPCS3 `--decrypt` 解密后的 `EBOOT.elf`（11.45 MB）：同样没有 G1N/G1T/TTF 字体资源与字体相关字符串。
   - LINKDATA 中 3,185 个 G1T 纹理组：类型只有 RGBA8 / DXT1 / DXT5，没有单通道 A8 字形图集；
     本轮抽查了最大的候选纹理（2048×2048 DXT5、2048×4096 DXT1、1024×1024 DXT1/RGBA8 等），
     均为关卡贴图/特效/图标，**不是字形图集**（PNG 证据在 `data/font/research/texture-candidates/`）。
   - 游戏未导入 `cellFont`（RPCS3 日志 0 条 cellFont 记录）→ 基本排除「直接用 PS3 系统字体渲染」。
3. **字符→字形映射表也不在常见位置**：对全部 LINKDATA 条目做了「CJK 码位密集窗口」扫描
   （u16/u32 大端，128 窗口、≥80% 命中），仅发现 20 个文件含 UTF-16 日文文本片段（脚本/消息），
   没有找到 2,657 字规模的 Unicode→glyph 映射表；EBOOT 中同样没有。→ 映射可能是**引擎内暗含规则**
   （按编码页/固定槽位计算），或位于**尚未覆盖的容器层**（如条目内层 zlib 子流）。
4. 可疑但未证实的线索：EBOOT 数据区存在若干「小整数密集」的结构化表（如 0x801c00 附近 16 字节周期记录、
   0x89ac00 附近的索引表），可能是字体度量/排版表，也可能只是 RSX/UI 参数，需动态分析确认。
5. PS3 文件校验/签名：社区汉化资料提到部分 PS3 游戏「修改文件后若不同步修改校验值会死机」。
   我们目前只做 LINKDATA 的**同尺寸原位改写**（已验证可用），若未来改动 EBOOT 或改变文件尺寸，
   需重新评估校验问题（RPCS3 环境相对宽松，但实机/CFW 需注意）。

## 3. 成熟工具/生态（联网调研结果）

> 原则：优先用现成工具/借鉴成熟流程，避免从零自研字体格式。

### 3.1 Koei Tecmo 的 G1N 字库格式与编辑器（重点）

- **G1N-Font-Editor**（lehieugch68）：Koei Tecmo `.g1n` 字体格式编辑器。
  - 功能：新建/打开 `.g1n`、多页（subfont/pages）、**从 TrueType 字体自动导入字形位图与度量**、
    导出/导入 glyph 位图、手动修改 metrics。
  - 用途：若本作字库是 G1N（或可转换为 G1N），可用它做「TTF（如思源黑体/Noto Sans CJK）→ 扩展字库」，
    这是最匹配我们目标的成熟工具。
  - https://github.com/lehieugch68/G1N-Font-Editor
- **P5SFontEditor**（TekkaGB）：面向 Persona 5 Strikers 等 Koei Tecmo 游戏的 `.g1n` 编辑器，
  支持贴图导入、UTF-16 glyph index 编辑；可作为第二个参考实现。
  - https://github.com/TekkaGB/P5SFontEditor
- 说明：G1N 在 PS3 大端上签名为 `G1N_0000`，PC/Switch 小端为 `_N1G0000`（见本项目 `tools/find_font.py` 注释）；
  **我们在本作 LINKDATA/EBOOT 中没有找到该签名**，所以「是否 G1N」仍待动态分析确认。
  但这些工具证明：Koei 系游戏的位图字库有成熟编辑链，**创建/扩展字体本身不是难题**，难点在「定位本作字体资源」。

### 3.2 KTGL / Soft Engine 数据工具

- **Cethleann**（yretenai）：KTGL（Soft Engine）数据研究/解包工具，含 G1T/G1M、DataTable、
  chunked-zlib、文本格式等；社区也用它处理 Koei 游戏资源。
  - https://github.com/yretenai/Cethleann
- **Noesis fmt_g1m 插件**（Joschuka）：G1T（纹理）/G1M（模型）查看/导出，适合确认纹理内容。
  - https://github.com/Joschuka/fmt_g1m
- **kvs-tools**（Hairo）：Koei Tecmo `.ktsl2stbin` 文本容器解包/打包工具（本作未发现该格式，但可交叉验证）。
  - https://github.com/Hairo/kvs-tools
- 其他：`gust_tools`、`fdata_dump` 等 Koei 系 PC 游戏工具（本作不直接适用，作参考）。

### 3.3 官方中文版资源提取（字库/译文参考的重要来源）

- 本作**官方繁中版只发行于 PS4 / PS Vita**（PS3 无官方中文版，已查证，见 docs/14 相关结论）。
- 已知流出的资源：
  - PS4 中文版 PKG（CUSA06349）资源帖：https://www.jqagri.com/36976.html
  - PS Vita 亚版中文 dump 帖：https://bbs.3dmgame.com/forum.php?mod=viewthread&tid=5755908
- 成熟解包工具：
  - PS4 PKG/PFS：`pkg_pfs_tool`（flatz）https://github.com/flatz/pkg_pfs_tool
  - PS Vita：NoNpDrm dump + `psvpfstools` / `pkg2zip`
- 价值：官方中文版很可能包含**覆盖中文的字库资源**（字形图集或 G1N），以及可参考的译文/术语；
  若与 PS3 日版资源格式同构（KTGL 跨平台资源常同构，如 G1T/G1M），可提取后转换/移植。

### 3.4 PS3 汉化社区的先例（可借鉴流程；含勘误）

- **勘误**：初稿曾把贴吧帖 https://tieba.baidu.com/p/8927166705 当作「本作已有 PS3 民间汉化」的依据，
  但该帖实际是**《调查局：幽浮解密》PS3 汉化版**（作者 tomas1985），内容与本作无关
  （「参考 PC 汉化版」「主机独有文本补翻」「字库：tomas1985」等字样都属于该游戏）。
  复核 A9VG《PS3中文游戏全集》清单（含 2026 年更新）、gmerago 合集及专项搜索，均**未发现
  《真·三国无双 英杰传》的 PS3 民间汉化/汉化补丁**。→ 截至调研时，**本作没有公开的 PS3 汉化版可参考**，
  §5 的 R0（原 R1）路线不成立。
- **但 PS3 字库改造在社区是成熟能力**：tomas1985 的其他 PS3 汉化作品普遍署名「字库：tomas1985」
  （调查局：幽浮解密、质量效应3、谋杀灵魂疑犯、生化奇兵无限、失落的星球2 等），并提到过
  「字库根据文本用字数量进行了扩容」「重新针对 PS3 版制作了字库」以及 PS3 文件校验的坑
  （修改文件需同步校验值，否则死机）。→ 证明「重做/扩容 PS3 游戏字库」可行，
  只是本作暂无公开成果可直接借鉴。
  - https://www.bilibili.com/video/BV1kwFnzkEJJ/ （生化奇兵无限：「字库根据文本用字数量进行了扩容」）
  - https://www.wlgooo.com/66171.html （谋杀灵魂疑犯：「重新针对 PS3 版制作了字库…PS3 版有验证限制」）
  - https://www.wlgooo.com/29178.html （调查局：幽浮解密，「字库：tomas1985」）
- PS2 无双系列汉化（巴西之星/宝宝汉化组）：明确采用「**重建游戏字库，按繁体中文 PC 版字库重建并扩充
  剧情必须的常用文字**」的方法。
  - https://www.bilibili.com/video/BV1uzsV6nEaw/ 、https://youxifm.com/ps2-shin-sangoku-musou-4-moushouden.html
- PS3《真三国无双7》曾有**日版升级繁体中文的补丁**（通过转换官方中文版 BLAS50582 的数据实现），
  说明 KTGL 无双系作品的中文资源在社区可打包/移植（本作无官方 PS3 中文版，不能直接照搬）。
  - https://bbs.zhujiyou.com/thread-18351-1-40.html
- 其他 PS3 汉化工具集示例：Imas2ToolS（idolmaster2 PS3 汉化工具，含「Hanzi remap dictionary」机制），
  展示了「汉字→字形重映射表」的通用思路（当字库扩容困难时可作兜底）。
  - https://github.com/Waldenth/Imas2ToolS

## 4. 本作字体可能的形态与对应方案

结合证据，字体最可能属于以下之一（按可能性）：

| 假设 | 依据 | 若成立的对策 |
| --- | --- | --- |
| H1. 字体资源在 **EBOOT** 内的私有结构（位图/度量表） | EBOOT 数据区有可疑结构化小整数表；LINKDATA 中找不到 G1N/TTF | 需要动态确认+逆向 EBOOT 字体结构；用 G1N-Font-Editor 的思路/或自研小工具重建；EBOOT 修改需处理签名/校验（风险高） |
| H2. 字体是 **LINKDATA 内某 G1T 位图图集**（映射规则暗含） | 3,185 个 G1T 中尚未逐一解码；行/列按码位计算的固定槽位字体无需映射表 | 全量解码 G1T（自动检测"白字+透明底+网格"图集）；若找到，按图集/槽位重建并替换，改 LINKDATA 即可（风险较低） |
| H3. 字体藏在 **条目内层 zlib 子流**（我们只对文本条目递归解压过） | 部分条目有内层 chunked-zlib | 对全部条目递归解压所有子流后重扫 G1N/G1T/字形数据（纯只读，下一步可做） |
| H4. 引擎用 **系统字体但按子集页表渲染** | 与「可渲染=原文用字」吻合；但无 cellFont 证据 | 基本排除；若要验证需 RSX 动态抓取字体来源 |

## 5. 推荐路线（按"成熟度 × 成本"排序）

### R0（已排除，原 R1）：参考现有 PS3 汉化补丁

- 原计划：拿到 tomas1985 的《英杰传》PS3 汉化补丁做二进制 diff，直接定位字体资源。
- **复核结论：不存在**——该贴吧帖实为《调查局：幽浮解密》汉化（见 §3.4 勘误）；PS3 中文游戏合集清单
  与专项搜索中均无本作 PS3 汉化版。→ 此路线取消（若后续发现确有非公开的汉化补丁，可再启用该方案）。

### R1（首选）：官方 PS4/PS Vita 中文版字体资源提取/移植

> **状态（2026-12-13）**：字体系统已完整定位（EBOOT 字码表+矩形表 + LINKDATA #7 DXT5 alpha 图集），
> 详见 docs/20-font-system-located.md；PSV 官方繁中版字体表（3,214 字形）也已解析。以下为原始调研记录。
>
> PSV 官方繁中版已成功解包（普通 ZIP，无需 Vita3K），LINKDATA 为小端 KTGL、
> 官方繁中文本已确认可提取；字体资源定位进行中，详见 docs/18-psv-official-assets.md。

- 目标：解包官方中文版（PS4 CUSA06349 或 PSV 亚版中文），用成熟工具（pkg_pfs_tool / psvpfstools）
  提取资源，定位其中字体（G1N/位图图集），与 PS3 日版对比。
- 若格式同构（KTGL 跨平台资源同构概率较高）→ 直接移植官方中文字体资源（可能需大小端/页表适配），
  即可获得"官方级"中文字形；同时官方译文可作参考。
- 成本：中（下载/解密/解包）；风险：跨平台格式差异、版权/授权、下载渠道。

### R2（自研兜底）：静态定位本作字体 + 用成熟编辑器重建/扩容

- 步骤：① 对全部 LINKDATA 条目做内层 zlib 递归解压并重扫 G1N/G1T/字形数据（纯只读，可立即做）；
  ② 全量解码 3,185 个 G1T，自动检测字形图集（白字+透明底+规则网格/等距码位槽位）；
  ③ 若字体是 G1N：用 G1N-Font-Editor 把思源黑体/Noto Sans CJK 转成扩展 G1N（覆盖约 4,000 常用字）；
     若为私有位图格式：编写小工具按同格式重建（工作量中等）；
  ④ 注入并验证：新版本另存（如 v5），保留 v4 回退；跑 `build_patch.py` 全流程 + RPCS3 headless，
     再请用户实机确认字形/排版。
- 成本：中高（定位格式为主要不确定性）；风险：若字体在 EBOOT，涉及签名/校验与 EBOOT 修改。

### R3（兜底）：动态分析定位字体（GUI 部分交人工）

- 在 RPCS3 里用 **RSX Capture / 调试器/纹理查看** 抓取标题画面或菜单的文字渲染：
  观察字体纹理来源（guest 内存地址→对应 LINKDATA 条目或 EBOOT 数据段），以及字形槽位/UV。
- 这一步能直接回答"字体到底是什么、在哪里、怎么映射"，之后回到 R2 的工具链实施。
- 需要人工 GUI 操作（用户可协助录制/截图/抓 capture 文件），非 GUI 部分由我们解析。

### 不推荐

- **R4 引擎层替换为 PS3 系统字体（cellFont）**：需要改 EBOOT 代码并解决签名/校验，且绕过游戏自有的文本布局，
  风险高、不成熟，不建议。
- **RPCS3 纹理替换（texture replacement）**：只能替换已有字形的贴图，无法增加字符映射/字形槽位，
  最多用于"美化字形"，不能解决缺字问题。

## 6. 下一步建议（本轮不做）

1. （纯只读，可立即做）对 12,462 个 LINKDATA 条目递归解析所有内层 chunked-zlib 子流，重扫
   `G1N_`/`G1T`/字形图集/字符表 → 排除 H3。
2. （纯只读）全量解码 G1T 纹理并做"字形图集"自动检测（白/透明比例、规则网格、槽位尺寸），
   输出候选条目清单；可顺带对照官方中文版资源（若有）。
3. （低风险自动化）准备参考文件：请用户协助获取官方 PS4/PS Vita 中文版 dump（R1），
   然后用成熟工具解包、提取字体资源并与日版对比（现有 PS3 汉化补丁已确认不存在，不再等待）。
4. （需人工 GUI，一次即可）在 RPCS3 菜单/标题画面抓一次 RSX capture（或按 RPCS3 的纹理 dump 功能抓文本纹理），
   交由我们解析，确认字体资源位置与映射方式。
5. 确定格式后，用 G1N-Font-Editor / 自建小工具生成扩展字库，新版本另存为 v5，完整验证、保留 v4 回退。

## 7. 参考链接汇总

- G1N-Font-Editor（Koei Tecmo .g1n 编辑器，TTF→G1N、字形导入导出）：
  https://github.com/lehieugch68/G1N-Font-Editor
- P5SFontEditor（G1N 贴图/UTF-16 glyph index 编辑）：
  https://github.com/TekkaGB/P5SFontEditor
- Cethleann（KTGL/Soft Engine 数据研究）：
  https://github.com/yretenai/Cethleann
- Noesis G1T/G1M 插件：https://github.com/Joschuka/fmt_g1m
- kvs-tools（.ktsl2stbin 文本容器）：https://github.com/Hairo/kvs-tools
- PS4 PKG/PFS 解包：https://github.com/flatz/pkg_pfs_tool
- tomas1985 的 PS3 汉化示例（**注意：贴吧帖为《调查局：幽浮解密》，并非本作**）：
  https://www.wlgooo.com/29178.html 、 https://www.wlgooo.com/66171.html
- 官方 PS4 中文版资源帖：https://www.jqagri.com/36976.html
- 官方 PS Vita 亚版中文 dump：https://bbs.3dmgame.com/forum.php?mod=viewthread&tid=5755908
- PS3《真三国无双7》繁中转换补丁（官方中文数据移植先例）：https://bbs.zhujiyou.com/thread-18351-1-40.html
- PS2 无双字库重建/扩容案例：https://www.bilibili.com/video/BV1uzsV6nEaw/
- tomas1985 其他 PS3 汉化（字库扩容/PS3 校验说明）：https://www.bilibili.com/video/BV1kwFnzkEJJ/ 、
  https://www.wlgooo.com/66171.html
- Imas2ToolS（PS3 汉化工具集，Hanzi remap 思路）：https://github.com/Waldenth/Imas2ToolS

## 8. 本项目本轮产生的调研产物（只读，未改游戏文件）

- `tools/research/font_scan.py`：EBOOT + LINKDATA 全量 G1N/G1T/TTF/font 字符串扫描
- `tools/research/charmap_scan.py` / `charmap_full.py`：字符集码位密集窗口扫描（找映射表）
- `tools/research/export_textures.py`：G1T 候选纹理导出为 DDS/PNG（供人工确认是否字形图集）
- `data/font/research/texture-candidates/`：抽查的候选纹理 PNG（**游戏素材派生，仅本地保存，不提交仓库**）
- 结论记录：本文件
