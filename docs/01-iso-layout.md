# 01 ISO / UDF 布局与文件清单

## 镜像信息

| 项目 | 值 |
| --- | --- |
| 文件名 | `Shin Sangoku Musou - Eiketsuden (Japan).iso` |
| 大小 | 12,891,914,240 字节（约 12.01 GiB） |
| 文件系统 | UDF（卷标 `PS3VOLUME`，扇区 2048 B） |
| 加密状态 | 已去除加密（可直接被 RPCS3 读取） |
| 游戏 ID | `BLJM61347`（来自 `PS3_GAME/PARAM.SFO`） |
| 版本 | APP_VER 01.00 / VERSION 01.02（SFO 记录） |
| 来源说明 | ISO 内附 `readme.txt` 内容为 `ROMSFUN.COM` |

挂载验证：Windows `Mount-DiskImage` 后以 UDF 只读卷 `D:` 出现，`Get-Volume` 显示 `FileSystem=UDF, DriveType=CD-ROM, Size=12891912192`。

## 目录清单

```
D:\
├─ PS3_DISC.SFB                      1,536 B
├─ PS3_GAME\
│  ├─ PARAM.SFO                      1,040 B
│  ├─ ICON0.PNG / ICON1.PAM / PIC0.PNG / PIC1.PNG / PIC2.PNG / PS3LOGO.DAT
│  ├─ LICDIR\  TROPDIR\
│  └─ USRDIR\
│     ├─ EBOOT.BIN                   11,454,176 B   （SELF 格式，未解密为 ELF；RPCS3 内部处理）
│     ├─ LINKDATA.BIN             7,120,169,216 B   ← 全部游戏数据
│     ├─ LINKDATA.IDX                   759,840 B   ← 23,745 条索引（格式见 02 文档）
│     ├─ bgm\       ~30 个 .g1l（背景音乐）
│     ├─ contents\  ICON0.PNG / ICON1.pam / PIC0-2.PNG（XMB 用图）
│     └─ movie\     000–010、020–032、064–069 等 .pam（过场/事件视频）
├─ PS3_UPDATE\     系统更新包目录（无研究价值）
└─ ...
```

## 文件哈希（原始基准，用于回滚校验）

| 文件 | SHA-256 |
| --- | --- |
| `LINKDATA.IDX` | `2028F2DF9BA58BF6C9CE0F83915E9FE64F56064E6023815047B99825CAD8542C` |
| `PARAM.SFO` | `B2A9AC80EC2CB1EDA3C5BE58E60018B41E4AED4F05F17720A73690D59A8795F7` |
| `EBOOT.BIN` | `2D169834E83910C074AFB0F8B2BA78D4F685EE7F156C961DD1E9B4E806FFB891` |

`backup/original/` 保存了以上三个文件的副本。

## 补丁时的影响面

- 文本全部位于 `LINKDATA.BIN`（个别系统文案可能在 `EBOOT.BIN`，但 EBOOT 为 SELF，本轮不动）。
- 因此汉化补丁**只需替换 `LINKDATA.BIN` 与（可能）`LINKDATA.IDX` 两个文件**；`PARAM.SFO`、`EBOOT.BIN`、`movie/`、`bgm/` 均不需要改动。
- ISO 为 UDF，`LINKDATA.BIN` 很大（7.1GB），重建整个 ISO 成本高；优先研究"原位覆盖 + 保持文件大小不变"的补丁方式（见 `05-patch-plan.md`）。
