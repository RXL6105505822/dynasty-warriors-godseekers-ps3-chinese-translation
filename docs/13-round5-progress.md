# 13 第 5 轮进度：战场情报/关卡目标/教程/战斗播报汉化 + 译文顺句优化（补丁 v4）

日期：2026-12-13 ｜ 补丁镜像：`data/patch2/game.zh-v4.iso`（SHA-256 `F00CF9F0…2E85`）

## 1. 用户反馈

- v3 实机：初始关卡文本除**战场情报提示**（如「赵云击败了敌方部队」）外已全部替换，**且不再出现「※」**。
- 允许借字汉化带来的生硬，但希望尽量符合汉语语法和习惯。

→ 本轮处理：① 战场情报等剩余文本全部汉化；② 对译文做顺句/词语级优化。

## 2. 本轮新增汉化（4 个 scope）

| scope | 内容 | 条目 | 唯一文本 | 回写行数 |
| --- | --- | --- | --- | --- |
| sysmsg | **战场情报提示**（#16732：击破/压制/败走/军团崩溃/士气/奇袭/火计/攻城兵器…） | 1 | 208 | 208 |
| objective | 关卡任务目标/战场目标提示（17107–17313） | 100 | 287（重复「未定」等去重） | 12,600 |
| tutorial | 新手教程/战斗提示（17037–17077） | 41 | 680 | 5,214 |
| barks | **战斗播报/武将语音字幕**（#3） | 1 | 1,809 | 1,958 |

合计新增 **143 个 LINKDATA 条目、34,242 行回写文本**（含前面轮次共 628 个条目）。
翻译要求：尽量接近中文游戏播报/提示习惯（如「[A0]赵云[R]、击破！」→「赵云、击破！」，
「[A0]%s[R]军团陷入苦战！　请火速救援！」），token/占位符/`\n` 全部自动校验一致。

## 3. 译文顺句优化

在字符替换表基础上增加**词语级替换**（`data/font/game_text_map_extra.json`），例如：
- 顯示/显示→表示、你→君、這/这→此、說→説、們→（删）、呢/嗎/吧/啊→（删）、，→、、
- 什麼→何、怎麼→如何、這個→此、那麼→那、但是→不過、應該→応、已經→既
- 已經足夠了→十分、一下子→少、尽量→極力、立刻→直、之类→等
- 标题统一：「真正的三国无双／真·三国无双／真三国无双」→「真・三国無双」

校验：628 个 patch_map、307,448 个译文字符 → **0 个超出游戏可渲染字符集**（不会再出「※」）。

## 4. 补丁 v4

| 项目 | 值 |
| --- | --- |
| 镜像 | `data/patch2/game.zh-v4.iso`（12,891,914,240 B） |
| SHA-256 | `F00CF9F012288113821765BE21EF2E8B7356604C4BC0C4D03584C4639DAE2E85` |
| 修改 | **628 个 LINKDATA 条目、34,242 行**；payload 2,060,768 → 1,905,432 B |
| 存储形态 | 全部保持原 raw 存储（compressed=0）；全部放得下（最小余量 116 B）；#3（战斗播报）46,604→42,252 B 仍放得下 |
| 校验 | 回写自检、挂载、ISO 直读逐行比对（34,242/34,242）、undo 回滚确定性 全部通过 |
| RPCS3 回归 | 同版本（v0.0.44-20769）、清缓存、headless 170 s：无崩溃/无 frozen（Intro 级通过） |
| 原始 ISO | 未修改（`4EC35F9D…9310D`） |

## 5. 当前覆盖范围（v4）

- **战场情报提示**（本轮新增）：击破敌部队/武将、据点压制、败走、军团崩溃、士气升降、奇袭、火计、攻城兵器、宝物库、秘藏武器等播报。
- **战斗播报/语音字幕**（本轮新增）：各武将战斗语音、开场/胜利/败走/死亡台词。
- **关卡任务目标与教程提示**（本轮新增）：击破目标、守住目标、限时任务、教程步骤等。
- 此前已有的：系统 UI/教程/事典（#1）、序章与章节回顾、ADV 主线剧情、战斗事件对白。

## 6. 尚未汉化 / 待确认

1. **cp932 编码的 2 张表**：#17336（154 行，战场消息，其中 28 行与关卡目标重复）、
   #17636（144 行，战斗对白）。它们以 Shift-JIS 存储（其余文本都是 UTF-8），需要
   rebuild 支持按表编码回写 cp932 才能安全汉化；且需先确认游戏是否实际显示它们。
2. TROPHY.TRP 奖杯、图片内文字、影片字幕。
3. 借字汉化的文风仍会偏直译（如 你→君、部分语气词删除）；用户已确认本阶段不要求 100% 可读。

## 7. 复现

```powershell
cd C:\Users\ranxi\Documents\deepseek-harness\ps3trans
py -3 tools/zh_finalize.py --scope entry1
py -3 tools/zh_finalize.py --scope story1
py -3 tools/zh_finalize.py --scope story2
py -3 tools/zh_finalize.py --scope battle
py -3 tools/zh_finalize.py --scope sysmsg
py -3 tools/zh_finalize.py --scope objective
py -3 tools/zh_finalize.py --scope tutorial
py -3 tools/zh_finalize.py --scope barks
py -3 tools/build_patch.py --overrides "data/translation/patch_map_entry1_entry1.json" "data/translation/patch_map_story1_entry*.json" "data/translation/patch_map_story2_entry*.json" "data/translation/patch_map_battle_entry*.json" "data/translation/patch_map_sysmsg_entry*.json" "data/translation/patch_map_objective_entry*.json" "data/translation/patch_map_tutorial_entry*.json" "data/translation/patch_map_barks_entry*.json" --out-iso data/patch2/game.zh-v4.iso --recreate-iso
py -3 tools/rpcs3_test.py --iso data/patch2/game.zh-v4.iso --wait 170 --clear-cache --tag verify
```
