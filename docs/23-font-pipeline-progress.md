# 23 字库改造：内存补丁路线确认 + 图集工具链打通（等待实机截图验证）

日期：2026-12-13 ｜ 未改动原始 ISO 与 v4 镜像；测试镜像 `data/patch2/test-atlas.iso`（12.9GB，验证后可删）

## 1. RPCS3 内存补丁路线：**确认可行**

上一轮截图证明：把字符 `設` 的码表项改为 `Z` 后，设置界面显示为「環境※定」——**patch.yml 内存补丁已生效**。

上一轮未能生效的根因：`patch_config.yml` 的启用键是 **`Enabled`（首字母大写）**，我们之前写成了小写 `enabled`。
用户用 GUI Patch Manager 启用后，RPCS3 写入的正确格式为：

```yaml
PPU-556694bcddad07785e1dfde5d68b8905955bb1f9:
  FontTableTest:
    "Shin Sangoku Musou: Eiketsuden":
      BLJM61347:
        All:
          Enabled: true
```

→ 以后可以**直接预生成** patch 文件 + `Enabled: true` 配置，无需人工启用。

## 2. 字体图集工具链（本轮新实现）

### 2.1 只改 alpha 通道的 DXT5 重绘

- 图集 = LINKDATA 条目 #7（2048×2048 DXT5，字形在 **alpha 通道**）；
- `tools/font_build.py`：
  - 解析 G1T/图集、按字体表的矩形定位字形槽；
  - 用 TTF（默认微软雅黑 `msyh.ttc`）渲染 32px 字形；
  - **只重写 DXT5 的 alpha 块（每 16B 块前 8B），保留原 RGB 块**，避免整图重编码失真；
  - 输出新的条目 payload，并解码回读验证。
- 已验证：把 `設` 的槽位重绘成简体 `设` 的字形，alpha 预览与原字形明显不同（见 `data/font/research/orig_設_alpha.png` / `new_設_alpha.png`）。

### 2.2 压缩条目重打包与 ISO 原位替换

- 条目 #7 实际是 **chunked zlib 压缩**（stored=696,960 / inflated=4,194,360），不是 raw；
- `tools/research/build_atlas_test_iso.py`：
  - `tools/repack.py` 按原 chunk 布局重压缩新 payload（新 stored=**695,424** ≤ 原槽位 697,088）；
  - 复制 v4 ISO → 原位写 LINKDATA.BIN 的条目区 → 更新 LINKDATA.IDX 该条目记录（offset/inflated 不变、stored/compressed 更新）；
  - 回读解压验证 = 新 payload。
- 产出：`data/patch2/test-atlas.iso`，RPCS3 headless 启动正常（log ~51k 行，无崩溃）。

## 3. 数据可行性分析（字库容量足够）

- v4 译文用字 T：**2,296** 个不同字符；
- 用 OpenCC 的 JPShinjitaiCharacters/Phrases + TSCharacters 字典做「日文新字体/繁体 → 简体」转换后：
  - 转换后译文用字 T2：**2,286** 个，其中 **687 个是现字库没有的新字**；
- 原字库槽位（2,721 个，去重 2,703）；剩余未翻译有效文本（排除占位表 #1 path(0,5) 与两张 cp932 表）只有 **128 行 / 136 个字符**（大部分是假名）；
- 计划保留集合 = T2 ∪ U；空闲槽位 **995 个**，其中 32px 宽槽 **944 个** → 687 个新字全部有位置，
  还有余量可扩充常用字。

→ 方案可行：**转换译文为简体 + 为 687 个新字分配空闲槽位（重绘 alpha 字形 + patch.yml 改写码表）+ 更新文本表**。

## 4. 下一步

1. **本轮先验证图集管线**：请人工启动 `data/patch2/test-atlas.iso`，进入设置界面截图；
   预期「環境設定」中（非标题贴图部分）的 `設` 字形变成简体 `设` 的外观（其余内容不变）。
2. 验证通过后：
   - 用 OpenCC 字典把 v4 译文批量转简体（含人工修正少量生僻映射，如 鬭→斗）；
   - 按计划把 687 个新字分配到空闲槽位：重绘图集 + 生成 patch.yml（字符码表）+ 更新 patch_config（`Enabled: true`）；
   - 用现有 `build_patch.py` 管线把转换后的文本表写进 ISO，再叠加条目 #7 图集补丁；
   - 产出 v5 测试镜像（保留 v4），RPCS3 回归 + 人工截图核对。
3. 后续可选：替换更多常用字、用 PSV 官方繁中字形提升风格一致性。

## 5. 新增/修改文件

- `tools/font_build.py`（图集解析/字形渲染/DXT5 alpha 重绘）
- `tools/jp2simp.py`（日文新字体→简体转换，基于 OpenCC 字典；字典文件在 `data/font/research/`，不入库）
- `tools/research/build_atlas_test_iso.py`（压缩条目重打包 + ISO 原位替换测试镜像）
- 数据：`data/font/research/atlas_patched.bin`（条目 #7 新 payload）、`data/patch2/test-atlas.iso`（测试镜像）
