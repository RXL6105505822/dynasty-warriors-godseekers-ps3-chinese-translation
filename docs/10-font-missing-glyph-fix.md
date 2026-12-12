# 10 显示为「※」的修复：可用字形集应以固件字体 cmap 为准（9,820 码位）

日期：2026-12-13 ｜ 影响：v1 补丁中的部分译文显示「※」 ｜ 修复后镜像 SHA-256 `54F1A7F3…7A537`

## 1. 现象

用户实测：RPCS3 能进游戏并显示标题、通过初始关卡；系统设置/教程帮助/武器技能文本已变为中文，**但部分文字显示为「※」**，可读性差。

## 2. 根因

第 1 轮的字库分析结论是"游戏用 PS3 系统字体、可用字符集 ≈ JIS X 0213（14,367 码位）"，据此把译文字符转成 JIS X 0213 范围的字形。**该集合过大**：

- 用 RPCS3 随附固件字体 `dev_flash/data/font/SCE-PS3-NR-R-JPN.TTF`（以及 `SCE-PS3-SR-R-JPN.TTF`，二者 cmap 完全相同）解析 cmap：
  **实际覆盖 9,820 个 Unicode 码位**，比 JIS X 0213 少 4,547 个（缺的主要是部分 JIS X 0213 追加汉字、以及中文特有字）。
- RPCS3 的 `cellFont` HLE（`cellFontOpenFontset`）对日文类型加载的正是上述 TTF（见 RPCS3 源码 `cellFont.cpp` 的映射表：`CELL_FONT_TYPE_NEWRODIN_GOTHIC_JAPANESE → SCE-PS3-NR-R-JPN.TTF`、`SEURAT_MARU_GOTHIC_JAPANESE → SCE-PS3-SR-R-JPN.TTF`）。字体 cmap 之外的字符 → 游戏显示「※」。
- 统计 v1 译文：有 **82 个字符**不在该字体 cmap 内（两/众/关/刘/她/您/呢/嗎/开/达/运/阳/踢/跑/搞/擋…以及 20 个三国人名生僻字 傕/詡/郃/褚/鄴…），这些就是「※」的来源。
  （其中 20 个生僻字在**游戏日文原文里也存在**，说明原版游戏本身对它们也用「※」兜底。）

补充：RPCS3 固件里另有 `SCE-PS3-DH-R-CGB.TTF`（30,724 码位，中文 GB 字体）和 `*-EXT.TTF`（767 码位），但游戏/`cellFont` 日文类型不会加载它们，故不能依赖。

## 3. 修复

1. **以固件字体 cmap 作为唯一可用字形集**：`data/font/jpn_font_charset.json`（9,820 码位，来自 `SCE-PS3-NR-R-JPN.TTF`）。
2. `tools/zh_finalize.py` 改为：
   - 允许字符集 = 该字体 cmap ∪ ASCII ∪ `\n/\t`；
   - 任何不在字体 cmap 的字符，依次尝试：OpenCC/常用字替代表 → 日文新字体/异体写法 → 人工映射表（含"删除语气词"如 呢/嗎→空）→ 仍无解则报告；
   - 新增人工映射（节选）：晚→晩、俱→倶、吞→呑、沉→沈、毗→毘、鱉→鼈、賬→帳、她→他、您→你、哪→何、扭→捻、拖→曳、搞→為、跑→走、踢→蹴、蹭→擦、傕→催、詡→語、郃→部、磾→碑、禕→緯、闓→開…
3. 重新生成 #1 + 23 个剧情条目的 patch_map 并重打补丁，校验结果：**译文用字 0 个超出字体 cmap**（`unresolved chars: 0`）。

## 4. 修复后镜像与验证

- 镜像：`data/patch2/game.zh-v1.iso`
  - SHA-256：`54F1A7F3B806CCEF19878AED246F7E5495A19FC2EDC621287AB3292E3977A537`
  - 24 个条目保持 raw 存储（与原始 ISO 相同形态，避免上一轮启动崩溃问题）；条目 #1：inflated/stored = 752,100 / 槽位 782,592。
- 文本校验：ISO 直读 24 条目 → 解压 → 解析 → 与 patch_map 逐行比对：**9,927/9,927 行一致**；且字形集校验 100% 落在字体 cmap 内。
- RPCS3 回归：同版本（v0.0.44-20769）、清缓存、headless 运行 170 s：**无崩溃、无 frozen**，正常读取 LINKDATA，加载 BGM/ATRAC，进入标题/菜单阶段（Intro 级兼容性通过）。
- 原始 ISO 未被修改（SHA-256 仍 `4EC35F9D…9310D`）。

## 5. 仍需人工确认

- 本轮只能从 cmap 层面保证"不再因缺字形出 ※"；实际显示效果（字体风格、换行、个别字替代后的可读性）需用户进游戏复查：重点看系统设置/教程/事典、序章剧情。
- 极端情况：若游戏所用字体并非 `NR-R-JPN/SR-R-JPN` 而是别的固件字体（cmap 可能不同），仍可能出现个别 ※；届时请提供截图/具体文字，可把这些字符加入 `data/font/jpn_font_charset.json` 的排除/替换表。
- 已把该"字体 cmap 为准"的规则固化到翻译流水线：以后新增译文会自动做字形替换，不会再引入 ※。

## 6. 复现

```powershell
cd C:\Users\ranxi\Documents\deepseek-harness\ps3trans
# 1) 重新生成译文回写表（自动做字体字形替换；控制码/占位符校验）
py -3 tools/zh_finalize.py --scope entry1
py -3 tools/zh_finalize.py --scope story1
# 2) 重打补丁（保持原 raw 存储）
py -3 tools/build_patch.py --overrides "data/translation/patch_map_entry1_entry1.json" "data/translation/patch_map_story1_entry*.json" --out-iso data/patch2/game.zh-v1.iso --recreate-iso
# 3) RPCS3 Intro 级回归（清缓存、headless）
py -3 tools/rpcs3_test.py --iso data/patch2/game.zh-v1.iso --wait 170 --clear-cache --tag verify
```


---

## 7. 进一步更正（2026-12-13 第 4 轮）：实际渲染字体是游戏内置子集字体，本文档的"固件字体 cmap"结论作废

用实机录像逐帧比对确认：本作文字渲染**不使用 PS3 固件字体/cellFont**，而是使用游戏自带的
（按游戏原文用字子集化生成的）内置字体；字体里没有的字符一律画成「※」。
因此译文可用字形集 = **游戏原文（UTF-8 文本表）实际用字集合**（2,657 字），
即 `data/font/game_text_charset.json`（不是 `jpn_font_charset.json` 的 9,820 码位）。
`tools/zh_finalize.py` 已按新的字符集与替换表工作，详见 docs/12-round4-progress.md。
