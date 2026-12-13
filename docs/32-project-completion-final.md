# 32 项目完结报告（最终版：v6.2 + v4 稳定回退）

日期：2026-12-13 ｜ 状态：**汉化工作按用户决定完结**

> 本文件取代 [docs/15-final-report.md](15-final-report.md) 作为**最终交付说明**；
> docs/15 保留为 v4 时期的历史记录。后续接手/维护请先读本文件与
> [docs/16-maintainer-notes.md](16-maintainer-notes.md)。

## 1. 最终结论

- **最终推荐版本：v6.2** —— 基于"第一次翻译的自然中文底稿"重译整合，并扩展了游戏内嵌字库；
- **稳定回退版本：v4** —— 未改字库、仅借字汉化，风险最低；
- **原始 ISO 从未修改**（哈希与补丁前一致）；
- 两个版本都**不需要任何 RPCS3 patch 文件**（v5 时期的内存补丁试验已废弃并清理）。

用户确认：v6.2 已解决目前能定位到的全部问题；文本可读性明显强于 v4。
但 v6 改动了 LINKDATA #7 字体图集，**恶性 bug/未知风险理论上高于 v4**，且测试仍不充分。

## 2. 最终交付物

### 2.1 v6.2（最终版）

| 项目 | 值 |
| --- | --- |
| 文件 | `data/patch2/game.zh-v6.iso` |
| 大小 | 12,891,914,240 B |
| SHA-256 | `13d98ffd422509ec4bbf83278bdb9cb19f53e313c7ef2f1d1dfd281b474f5f1b` |
| RPCS3 patch | **不需要**（`patches/` 应为空，`patch_config.yml` 不应存在） |
| 文本 | 628 条目 / 34,370 行（自然译文 15,624 条 + 补译 128 行） |
| 字体 | LINKDATA #7 已重绘：925 个新字载体 + 1,512 个原字统一为 Noto Sans SC Medium |
| 最终不同字符 | 2,569（≤2,721 槽位） |

### 2.2 v4（稳定回退）

| 项目 | 值 |
| --- | --- |
| 文件 | `data/patch2/game.zh-v4.iso` |
| 大小 | 12,891,914,240 B |
| SHA-256 | `F00CF9F012288113821765BE21EF2E8B7356604C4BC0C4D03584C4639DAE2E85` |
| 特点 | 只改文本、不改字库；借字汉化，可读性较弱但风险最低 |

### 2.3 原始 ISO（只读，未修改）

`Shin Sangoku Musou - Eiketsuden (Japan)/Shin Sangoku Musou - Eiketsuden (Japan).iso`
SHA-256 `4EC35F9DE78D0CFBE9171D6CEA692F3C7748C46B173F9EACB70E80692089310D`（12,891,914,240 B）

## 3. v4 与 v6 对比

| 维度 | v4 | v6.2（最终） |
| --- | --- | --- |
| 译文底本 | 自然译文经"借字"改写，受 2,657 原字符集限制 | **第一次翻译的自然中文**（`data/translation/out/*.zh.jsonl`），仅做必要字级替换 |
| 字库 | 不改 | 重绘 LINKDATA #7 图集（DXT5 alpha）+ 载体重映射 |
| 可读性 | 日文字形多、语法生硬 | 明显更自然、简体化、风格统一 |
| 风险 | 低 | 中（改字库；未完整通关测试） |
| 系统提示/大字号文字 | 借字风格 | 仍保持借字/C-only 风格（不经过 32px 字体路径） |

## 4. v6 技术摘要

1. **自然译文整合**：直接使用 `data/translation/out/*.zh.jsonl`（15,624 条），未重新翻译整句；
2. **容量规划**：
   - 原字体 C=2,703 字符；自然译文 Z=2,950；新增字形 1,004 → 实际使用 925；
   - 331 个字库外低频字做替换（PREF_SUB 146 + MANUAL_SUB 163 + 旧繁体映射 22）；
   - 为精确占满 2,721 槽位，另对 81 个最低频"已选字"做同义替换（DROP_SUB）；
   - 全量替换清单：[docs/31-v6-substitutions.md](31-v6-substitutions.md)；
3. **载体槽位**：新字以空闲 32px 宽槽承载，文本中把新字编码为载体的原字符；
   载体仅限 CJK/假名，**排除 `± ― ※ → ① 々 『』` 等 UI 硬编码符号槽**；
4. **显示文本保护**：entry1 path (0,5) 中约 2,181 行"非占位"显示行（物品/技能/UI 名）的 121 个原字符纳入保护；
5. **系统提示**：entry1 path (0,0)/(0,1)/(0,2) 的大字号系统消息保持 C-only 借字译文；
6. **例外**：story2 条目 #22197（5 行）因 raw payload 不能增长，回退 v4 文本；
7. **补译**：此前未翻译的 128 行（设置标签、战斗死亡台词、系统提示）已补齐。

## 5. 验证情况

- `build_patch.py` 全量 628 条目回写/挂载/直读/undo 校验通过；
- RPCS3 v0.0.44-20769 headless 启动回归通过（无崩溃）；
- 用户实机确认：设置界面、剧情、战斗对话、道具/技能空栏、听说/语气词、符号槽等均正常；
- **未完整通关**：不保证全流程零 bug/零缺字。

## 6. 已知问题与风险（v6.2）

1. **未完整通关**，未覆盖全部 141 关与所有 UI；
2. **字库改动风险**：v6 修改了 LINKDATA #7 图集并用载体编码，理论上可能出现未知显示问题；
   如有异常，优先回退 v4；
3. 部分文本仍是日文/占位：path(0,5) 未识别的显示行、部分大字号系统提示、v4 回退条目；
4. 自然译文自身存在少量早期错字/病句（如「验咐」应为「吩咐」），本次未逐行润色；
5. 图片/贴图文字、过场影片、奖杯、EBOOT/PARAM.SFO 内文字、BGM/语音**未汉化**（按此前约定）；
6. RPCS3/PS3 系统自身提示（"编译PPU模块"等）在中文界面下缺字，属模拟器字体回退问题，与本汉化无关；
7. v6 的 Noto 字形与原游戏字体风格仍有轻微差异；
8. 兼容性仅验证 RPCS3 v0.0.44-20769；其他版本/实机未验证。

## 7. 使用与回退

1. 推荐启动 `data/patch2/game.zh-v6.iso`；
2. 确保 RPCS3 `config/patch_config.yml` 不存在、`patches/` 为空（本版不需要任何内存补丁）；
3. 如遇异常，直接启动 v4 `game.zh-v4.iso` 回退；
4. 建议启动前"删除全部缓存"；
5. v6 若需回滚文字（保留 v6 字库图集没有意义），请直接用 v4。

## 8. 复现 v6（在本机环境）

```powershell
cd C:\Users\ranxi\Documents\deepseek-harness\ps3trans

# 1) 生成 v6 文本映射 + 图集（读取 data/translation/out/*.zh.jsonl 与 data/extracted）
py -3 tools/build_v6.py
# 产物：data/translation_v6/patch_map_*.json、data/font/research/atlas_v6.bin

# 2) 重建文本 ISO（以原始 ISO 为源）
py -3 tools/build_patch.py --overrides "data/translation_v6/patch_map_*.json" `
  --out-iso "data/patch2/game.zh-v6.iso" --work-dir "data/patch2/work-v6" --recreate-iso

# 3) 原位替换字体图集
py -3 tools/research/build_atlas_test_iso.py `
  --payload "data/font/research/atlas_v6.bin" `
  --source-iso "data/patch2/game.zh-v6.iso" --inplace

# 4) RPCS3 回归
py -3 tools/rpcs3_test.py --iso "data/patch2/game.zh-v6.iso" --wait 30 --tag verify-v6
```

依赖/前提：
- Python 3（`py -3`），Pillow；`data/extracted` 需为原始 LINKDATA 全条目解压数据；
- Noto Sans SC 变量字体：`C:\Windows\Fonts\NotoSansSC-VF.ttf`；
- OpenCC 字典已放在 `data/font/research/`（本机，不入库）；
- 自然译文底稿：`data/translation/out/*.zh.jsonl`（15,624 条，**请务必保留**）。

v4 重建流程见 README 旧章节或 docs/15。

## 9. 仓库内容索引

- `docs/01~07`：格式、文本、字库、补丁方案、重建原理；
- `docs/08~14`：v1~v4 各轮进度与 cp932 鉴定；
- `docs/15`：v4 最终报告（历史）；`docs/16`：维护者备忘；
- `docs/17~30`：字体扩展/v5/v6 全过程（研究、PSV 资源、EBOOT patch 试验、载体方案、v6.1/v6.2 修复）；
- `docs/31`：v6 全部 412 条字级替换清单；
- `docs/32`：本文件；
- `tools/`：完整工具链（解析/重建/patch/校验/RPCS3 回归/字库分析）；
- `data/translation/`：自然译文底稿、批次、v4 patch_map；`data/translation_v6/`：v6 映射；
- `data/font/`：字库分析数据与替换表；`data/patch2/`：v4/v6 ISO 与 journal/work 产物。

本机未入库（体积/环境相关）：
- 原始 ISO、v4/v6 ISO、`data/extracted`（约 10.8GB）、`data/font/research` 下字体表/图集/PSV 资源、
  RPCS3 savestate/录像、`data/patch2/work-*`。

## 10. 交接备忘

- **不要删除** `data/translation/out/*.zh.jsonl`（自然译文是最有价值的资产）；
- **不要删除** v4 镜像；它是最终回退；
- 修改 v6 文本前先备份 `data/translation_v6` 与 `atlas_v6.bin`；
- 字库相关改动请先读 docs/19~30，尤其 DXT5 像素对齐与 path(0,5) 显示行保护；
- 任何新问题请先判断是"文本/编码问题"还是"字体/载体问题"，再决定是否回退 v4；
- RPCS3 内存补丁路线**已废弃**：不要再启用 v5 时期的 patch.yml / patch_config.yml。

## 11. 免责声明

非官方汉化研究，仅供学习交流；原始 ISO 未修改。请自行承担使用与分发风险。
