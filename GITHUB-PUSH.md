# 推送到 GitHub 的说明（交接给仓库所有者）

本目录（`ps3trans-gh`）是整理好的**待推送仓库**：已 `git init`、已提交（分支 `main`）、
已配置 `origin` 指向：

```
https://github.com/RXL6105505822/dynasty-warriors-godseekers-ps3-chinese-translation.git
```

只差**身份认证**就能推送。当前环境没有保存 GitHub 凭据（Git Credential Manager 无已登录账号），
且没有 `GITHUB_TOKEN` 等环境变量，因此自动推送被 Git 拒绝（`could not read Username`）。

## 方式一：浏览器登录后推送（推荐）

在本机打开终端（PowerShell 或 Git Bash）：

```powershell
cd C:\Users\ranxi\Documents\deepseek-harness\ps3trans-gh
git push -u origin main
```

Git Credential Manager 会弹出/打开 GitHub 登录窗口（或浏览器），用账号
**RXL6105505822** 登录并授权后，推送会自动完成。

## 方式二：使用个人访问令牌（PAT）

先在 GitHub 网页创建 PAT（Settings → Developer settings → Personal access tokens，
勾选 `repo` 权限），然后：

```powershell
cd C:\Users\ranxi\Documents\deepseek-harness\ps3trans-gh
git push https://RXL6105505822:<你的PAT>@github.com/RXL6105505822/dynasty-warriors-godseekers-ps3-chinese-translation.git main
```

（令牌只用于本次命令，不要保存到文件/截图外传。）

## 方式三：SSH

```powershell
cd C:\Users\ranxi\Documents\deepseek-harness\ps3trans-gh
git remote set-url origin git@github.com:RXL6105505822/dynasty-warriors-godseekers-ps3-chinese-translation.git
git push -u origin main
```

需要本机已配置 GitHub SSH key。

## 推送后确认

```powershell
cd C:\Users\ranxi\Documents\deepseek-harness\ps3trans-gh
git ls-remote origin     # 应看到 main 的 commit hash
git log --oneline -1
```

## 仓库内容

- 不含任何游戏文件：原始/补丁 ISO、`data/extracted/`、`data/text/` 原文 dump、
  解密 EBOOT、RPCS3 日志、`backup/original/` 均排除（原因见 `REPO-NOTES.md`、`.gitignore`）。
- 包含：`README.md`、`REPO-NOTES.md`、`SHA256SUMS.txt`、`docs/`、`tools/`、
  `data/translation/`、`data/font/`、`data/analysis/`、`data/patch2/verify-v4.json` 等约 12.7 MB。

## 如果推送失败

- 检查仓库名/账号是否有写权限；
- 若仓库不是空仓库（已有 commit/README），先 `git pull --rebase origin main` 再 push，
  或告知需要以哪种方式合并；
- 认证问题解决后重新执行上述 push 即可（本地提交已就绪，不需要重新生成）。
