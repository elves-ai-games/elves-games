# 精灵游戏厅 · Elves Games

[打开游戏大厅](https://games.kenshi.top/) · [GitHub 组织首页](https://github.com/elves-ai-games) · [查看部署](https://github.com/elves-ai-games/elves-games/actions/workflows/deploy.yml)

[![精灵游戏厅](assets/arcade.webp)](https://games.kenshi.top/)

点击卡片即可在新标签页打开游戏，右下角的 GitHub 图标链接到对应仓库。收藏和最近玩过的游戏只保存在当前浏览器中。关闭 JavaScript 也能打开游戏。

页脚显示今日和累计访问次数。每次打开或刷新大厅计一次，切换栏目不重复计数。今日次数按北京时间零点重置。直接打开本地文件、关闭 JavaScript 或统计服务不可用时，页面会隐藏统计。

## 更新游戏列表

1. 在 `games.json` 中填写组织内仓库名、中文标题、类型、标签颜色、介绍和公网 HTTPS 地址。
2. 在 `assets` 中添加同名的 16∶9 WebP 封面，例如 `assets/popkart.webp`。
3. 运行 `node scripts/render.mjs`，生成 `index.html` 内的卡片和 `profile/README.md`。浏览器可直接打开 `index.html`。
4. 将更新提交到 `main`。GitHub 组织介绍由独立仓库 [elves-ai-games/.github](https://github.com/elves-ai-games/.github) 展示，需要把生成的 `profile/README.md` 同步到该仓库的同一路径。

[插画与提示词](ARTWORK.md)

## 检查

使用 Node.js 20+ 和 Python 3.11+，无需安装项目依赖。

```bash
node --check app.js
node scripts/render.mjs --check
python3 -B -m unittest discover -s tests
```

## 部署

GitHub Actions 在推送 `main` 或手动运行时检查清单和测试。通过后，工作流只把当前提交的 `index.html`、`style.css`、`app.js` 与 `assets/` 打包发送给 Jenkins 的 `elves-games` 任务。Jenkins 调用主机上预先安装的发布脚本，校验文件及提交号，原子切换版本，并在源站检查失败时回退。工作流等待本次队列任务结束，再核对公网 [版本号](https://games.kenshi.top/revision.txt)、HTML、CSS 和 JavaScript。

源站通过 systemd 用户服务 `elves-games.service` 在本机回环地址监听。独立的 `elves-games-cloudflared.service` 负责公网访问。常规更新只需推送主分支，不需要重启 Jenkins。

### 已部署站点启用访问统计

Jenkins 只发布静态文件。首次启用统计时，站点所有者需将新版 `deploy/release.py` 同步到服务器的 `~/services/elves-games/deploy/release.py`，保留 Jenkins 的读取权限，然后执行 `systemctl --user restart elves-games.service`。源站会自动创建 `~/services/elves-games/visits.sqlite3`，仅保存日期和每日访问次数。发布和回滚都不会清空数据。

### 首次安装

需要服务器已配置同组织其他游戏使用的 Jenkins 项目权限矩阵、GitHub CLI、Cloudflare Tunnel 与持久化的 systemd 用户服务。安装脚本用于站点维护者的一次性初始化，不能从上传的站点包中执行。

1. 将 `deploy/` 放到服务器 `~/services/elves-games/deploy/`。在仓库中用 `git archive --format=tar.gz HEAD -- index.html app.js style.css assets` 生成首次部署包，传到服务器的 `~/services/elves-games/setup/site.tar.gz`。
2. 在服务器部署目录执行 `bash install.sh <完整提交号>` 启动站点和隧道。此脚本也负责设置 Jenkins 的发布目录权限。
3. 执行 `bash enable-jenkins.sh --check` 预检。确定 Jenkins 空闲且允许重启时，由服务器登录用户在终端执行 `bash enable-jenkins.sh`。它会通过 sudo 启用一次性初始化脚本，创建专用任务与账号，设置仓库密钥 `JENKINS_API_TOKEN` 和变量 `JENKINS_READY`，随后移除临时令牌。
4. 推送 `main` 或在 Actions 手动运行一次 `Deploy Elves Games`，检查工作流摘要中的 Jenkins 构建和公网版本。
