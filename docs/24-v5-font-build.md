# 24 v5 字体扩充版构建完成（等待实机验证）

日期：2026-12-13 ｜ v4 镜像保持不动；新产物：`data/patch2/game.zh-v5.iso`（12,891,914,240 B）

## 1. 本轮成果

### 1.1 译文简体化

- 用 OpenCC 的 JPShinjitaiCharacters/Phrases + TSCharacters 字典（Apache-2.0，放在 `data/font/research/`，不入库）
  把 v4 译文中的日文新字体/繁体字形批量转成简体中文；
- 另加人工修正表（24 处已知误转换，如 擧→举、鬭→斗、竝→并、衞→卫、鄕→乡 等），
  并对“目标字不在 GB2312 且在游戏字体里已有原字形”的生僻名用字（禕/颺/闓/諝/磾/綝）保留原字，避免无谓新增字形；
- 转换后译文用字：**2,299 个不同字符**；加上仍未翻译的有效原文用字（136 个，主要为假名），目标字符集 **2,414 个**。

### 1.2 字形槽位分配

- 现字体共 2,721 个槽位（2,703 个不同字符）；目标字符集中 **680 个是现字体没有的新字**；
- 未被目标字符集使用的 32px 槽位有 **926 个** → 680 个新字全部分配到空闲槽位（优先假名/生僻字槽），剩余 246 个备用；
- 每个分配：`glyph_index`（图集矩形）→ `table_index = glyph_index + 7`（字符码表项）。

### 1.3 字体图集重绘

- 使用 **Noto Sans SC**（`C:\Windows\Fonts\NotoSansSC-VF.ttf`，29px）渲染 680 个简体字形；
- 只改 DXT5 alpha 通道、保留 RGB；
- 解码回读验证：680 个槽位全部有字形、无空白（见 `data/font/research/atlas_v5_montage_alpha.png`）。

### 1.4 版本构建

1. 用 `build_patch.py` 批量模式，以**原始 ISO** 为源、`data/translation_v5/patch_map_*.json`（628 条目 / 34,242 行）
   重建文本 → `data/patch2/game.zh-v5.iso`，验证通过（回滚/挂载/直读全 OK），耗时 78.8s；
2. 再把条目 #7 的图集替换为新 payload（chunked-zlib stored **681,344** ≤ 槽位 697,088，原位写 BIN + 更新 IDX），
   回读解压 = 新 payload；
3. **最终 v5 镜像**：`game.zh-v5.iso`，size 12,891,914,240，**SHA-256 `941264daf444094baafff987cfbf3c1b30a64688cb5915ce328135a091f14fdb`**。

### 1.5 RPCS3 内存补丁（字符码表）

- 生成 `data/patch2/v5-patches/BLJM61347_patch.yml`：**680 条 `be32`**，将空闲槽位的字符码改成新字；
- 生成 `patch_config.yml`（`Enabled: true`）；
- headless 验证日志：
  `PAT: Applied patch (... description='Chinese font v5' ...) (<- 680)` → **补丁已应用**；
  游戏正常启动（52,725 行日志，无崩溃）。

## 1.6 实机反馈与修复（重要）

首次 v5 实机截图显示：设置界面只有少量已有字和 NPC 正常，新字全部 `※`。

**原因**：EBOOT 字符码表里 UTF-8 字节是**右对齐**存放在 u32 中
（例：`设` = `00 E8 AE BE` → `0x00E8AEBE`；ASCII 'A' = `0x00000041`），
而 `build_font_plan.py` 错误地做了**左对齐**（补零在右，如 `0xE8AEBE00`），
导致 680 个新字的码表值全部对不上文本，只有未改动的老字正常。

**修复**：改为 `val = int.from_bytes(utf8_bytes, "big")`，重新生成 patch.yml 并已重新安装到 RPCS3；
headless 日志确认 `PAT: Applied patch ... (<- 680)`，等待实机复核。

> 若修复后仍有部分新字 `※`，下一步会考虑字符表可能被引擎用于**二分查找**
>（原表除前 7 个控制码外基本按码位升序），需要把目标字符集按序重新分配到槽位并整表改写（2,721 条 patch）。

## 2. 下一步：实机验证

请用 RPCS3 启动 `data/patch2/game.zh-v5.iso`（补丁文件已放入 RPCS3 的 `patches/` 与 `config/patch_config.yml`），检查：
1. 设置/菜单：中文是否全部为简体、无 `※`；
2. 剧情对话/教程：新字（如 说、让、边、战、总、获 等）是否正常显示；
3. 若出现 `※` 或错字，请截图，以便定位缺失字符或转换问题。

## 3. 风险与回退

- **v4 镜像与原始 ISO 完全未动**；若 v5 有任何问题，直接回到 v4（唯一可直接回归版本）。
- 新字形使用 Noto Sans SC，与原游戏字体的笔画风格会有轻微差异（新字与已有字风格不完全一致），后续可替换为更接近的字形或 PSV 官方字形。
- 译文为“字符级简体化”，个别词语可能需要人工润色；不影响显示层验证。

## 4. 产物清单

- `data/patch2/game.zh-v5.iso`（v5 测试镜像）
- `data/patch2/v5-patches/BLJM61347_patch.yml`、`patch_config.yml`（RPCS3 内存补丁）
- `data/translation_v5/`（简体化后的覆盖表，628 个 JSON）
- `tools/research/build_font_plan.py`、`paint_atlas_v5.py`（字体规划/图集重绘）
- `data/font/research/font_plan.json`、`atlas_v5.bin`、`atlas_v5_montage_alpha.png`（本地，不入库）
