# XHShelf · 小红书架

把小红书笔记链接放进一个文本文件，双击 `开始采集.bat`。程序会把正文、图片、评论和楼中楼保存到 Windows 本机，并生成一份可以按标题浏览的离线目录。

**默认只存本机，无需模型密钥。** 可手工写摘要，或主动配置模型生成精读初稿。每篇图文摘要不超过 300 字，评论精华另列。

| 目的 | 入口 |
| --- | --- |
| 手动给几篇链接 | 双击 `开始采集.bat` |
| 保存指定主页的收藏链接 | 先[设置主页](docs/usage.md#公开收藏)，再双击 `保存收藏链接.bat`。只看目录，网址留在本机 |
| 从已保存的清单采集详情 | 双击 `同步收藏.bat`，默认每次最多新增 5 篇图文。下次直接继续，不重刷收藏页 |
| 阅读和检索 | 打开 `data/精读书架.html`，搜索标题和摘要，点图号、评论编号核对原文 |
| 让 Agent 跨篇查找 | 从 `data/精读汇总.md` 开始，按需查看对应目录下的原始材料 |
| 根据已有材料自动写摘要 | 阅读[可选模型说明](docs/usage.md#可选模型)。启用后材料会发送给你配置的服务 |

## 第一次用

这个版本需要 Windows、[uv](https://docs.astral.sh/uv/getting-started/installation/) 和 [Agent Reach](https://github.com/Panniantong/Agent-Reach/blob/main/docs/install.md)。请把 ZIP 完整解压到可写目录。每个人使用自己电脑上的专用浏览器登录。

1. 已经在用 Agent Reach 的朋友可以直接检查小红书渠道。首次安装请在 PowerShell 运行下列命令，按提示完成配置。

   ```powershell
   uv tool install https://github.com/Panniantong/Agent-Reach/releases/latest/download/agent-reach.zip
   uv tool update-shell
   ```

   重新打开 PowerShell，运行以下命令。

   ```powershell
   agent-reach setup
   agent-reach add xiaohongshu
   agent-reach doctor --text
   ```

2. 双击 [scripts/登录小红书.cmd](scripts/登录小红书.cmd)，在专用浏览器里自行登录。无需提供密码或导出 Cookie。
3. 双击 [开始采集.bat](开始采集.bat)。如果没有清单，脚本会先生成空白的 `待采集.txt`。粘贴一两条链接，每行一条，保存后再次双击。也可以把已有的 UTF-8 文本文件拖到 BAT 上。
4. 打开根目录生成的 `采集结果.html`，或直接进入 `data/notes/笔记标题/`。看 `input.md` 和 `images/` 即可。

已验证的本机环境为 Windows、Python 3.12、Agent Reach 1.6.1 和 OpenCLI 1.8.7。脚本依赖 uv 默认安装路径及 Agent Reach 的专用浏览器环境。上游版本变化时请先看[使用说明与排错](docs/usage.md)。

## 项目地图

| 路径 | 用途 | 随项目分享 |
| --- | --- | --- |
| [开始采集.bat](开始采集.bat) | 日常双击入口，只处理给定的链接 | 是 |
| [src/](src/) | 采集、存档、去重、导出的 Python 实现 | 是 |
| [scripts/](scripts/) | 登录、命令行入口及可选的每周任务 | 是 |
| [docs/](docs/README.md) | 使用说明、开发决策、已知问题、摘要模板 | 是 |
| `待采集.txt`、`采集结果.html` | 自己的输入和结果目录 | 否 |
| `data/notes/` | 当前版本，每篇一个标题目录，配图在其 `images/` 下 | 否 |
| `data/精读书架.html`、`data/精读汇总.md` | 从当前版本的摘要和材料重新生成 | 否 |
| `data/history/` | 旧版本或未替换当前版本的快照，按笔记 ID 和时间归档 | 否 |
| `data/runs/` | 每批次的处理记录、停止原因和未尝试的笔记 | 否 |
| `data/private/` | 自己的示例链接、私人排查记录，可选 | 否 |
| `dist/` | 本地生成的分发包，可选 | 否 |

## 使用与分享

- 页面可能要求登录、验证或限制访问。浏览器自动化存在账号风险。请遵守平台规则，采集有权保存的内容。遇到限制应停止。默认没有启用定时任务。
- 原始数据、链接参数、评论和图片可能含个人信息。分享程序请使用 Git 导出的 ZIP，勿直接压缩整个工作目录。提交前先检查文件列表。
- 继续开发前请先看[交接说明](docs/handoff.md)和[文档导航](docs/README.md)。想试试摘要，可直接复制[精简摘要提示词](docs/精简摘要.md)。
