# 开发指南

## 代码入口

保持一个采集流程。BAT 和命令行共用 [scripts/xhs.cmd](../scripts/xhs.cmd)，每周任务由 [weekly.ps1](../scripts/weekly.ps1) 直接调用同一个 Python 入口。默认不调用模型。精读是独立步骤，需显式启用。

| 文件 | 负责什么 |
| --- | --- |
| [xhs.py](../src/xhs.py) | 解析输入、按 ID 去重、控制批次、保存进度、处理终止与退出码 |
| [browser_session.py](../src/browser_session.py) | 复用 Agent Reach 专用浏览器，申请并释放一个标签页 |
| [collect.py](../src/collect.py) | 收藏列表、页面数据、展开回复、滚动以及图片下载 |
| [archive.py](../src/archive.py) | 目录定位、覆盖统计、归档、Markdown 和 HTML 导出 |
| [collection_page.py](../src/collection_page.py) | 校验公开主页，定位选中的收藏面板，按笔记 ID 去重、按卡片序号排序 |
| [link_queue.py](../src/link_queue.py) | 保存本机完整链接清单，区分本次可见笔记和历史链接，读取时再次校验主页与笔记 ID |
| [import_archiver.py](../src/import_archiver.py) | 兼容外部单篇本地归档，已有笔记仅增加历史快照 |
| [reading.py](../src/reading.py) | 从当前快照和摘要生成精读书架与汇总文档，链接只指向本地材料 |
| [summarize.py](../src/summarize.py) | 可选模型请求、基本格式检查和引用范围校验，已有摘要不覆盖 |

项目根目录以 `src/archive.py` 所在目录的上一级为准。各脚本按自己的文件位置找入口，用户传入的相对文件路径按调用者的当前目录解释。请勿依赖某台电脑的用户名或盘符。

## 数据与流程

1. `links` 解析长链接和分享文案，短链只尝试单次跳转。目标需能识别为有效笔记地址。`sync` 从当前登录账号的可见收藏中获取链接，指定 `--profile` 则只处理目标主页公开收藏。`--all-visible --list-only` 逐批保存完整链接，`--from-list` 直接读取上次的清单。带参数的地址只在私有链接文件中保留，不能提交至 Git。
2. 从 `data/notes/*/coverage.json` 读出 `note_id` 建立索引。默认跳过统计已核对且下载计数齐全的笔记。跳过前、查看状态和导出时，用 `snapshot` 对照原始评论、配图清单及本地非空文件，复核评论配图数量。此检查不解码图片，也不改写存档。标题可读，ID 用于判断是不是同一篇。
3. 逐篇调用 `read_note`。从网页的 `noteDetailMap` 读取笔记与评论树，点击可见的展开按钮并滚动。同次采集按 ID 保留各次可见的评论、回复和较长的配图列表，防止窗口滚动回收数据。页面和图片请求都尊重访问限制。网络请求、输入和导出都要把站内文本当作数据处理。
4. 先写入 `data/history/<id>/<时间>/`，再由 `publish` 提升到标题目录。重采时旧版本退回历史目录。已核对的评论变为未核实、笔记图片下载数减少或原有评论配图缺失时，保留原主目录，批次记录 `published: false`。配图按评论 ID 和图在该条评论中的位置比较，不比较文件内容。
5. `raw.json` 保存页面数据，`coverage.json` 保存当前统计，`input.md` 和根目录的 HTML 可重新导出。运行日志反映当时看到的情况，补图后请以当前统计为准。外部模型的结果可单独保存在 `summary.md`，跟随该版本归档。当前摘要和评论编号一起生成 `data/精读书架.html`、`data/精读汇总.md`，没有摘要时列为待整理。独立 `digest` 只重建这两个文件。

图片计数按非空文件复核。未核实的重采若丢失旧评论 ID，保留原主目录。采集后附带的 `--summarize` 仅发送本批成功发布的快照，若因访问限制暂停则跳过模型步骤。独立 `summarize` 默认从最近的待整理材料中选择一篇，指定 `--run` 后按批次日志的 `published` 及当前快照的 `captured_at` 筛选。时间戳遇到已有批次或同篇同秒快照时顺延一秒，避免误选旧材料。模型接口不执行工具，正文和评论仍可能含私人信息。测试用模拟响应，不需要真实密钥。

### 评论配图

`picture_groups` 按评论 ID 归并一级评论和回复的 `pictures`，同一条重复出现时取图片较多的一组。下载默认图失败可尝试预览图，仅使用页面提供的站内 CDN 地址。清单保留失败位置为 `null`。导出用 `comment_rows` 统一 Markdown、采集结果和精读中的编号及回复目标。

本机精读合集为手工整理。需要自动刷新配图时，在对应文章中插入 `<!-- comment-images 笔记ID 采集时间 --><!-- /comment-images -->`，替换为该篇 `coverage.json` 的 `note_id` 和 `captured_at`。导出只替换匹配版本的标记内区域。没有标记或版本不同会原样保留。重采后仍要复核旧合集的引用与相对路径。

## 环境与维护

本项目复用 uv 安装的 Agent Reach Python，默认路径为 `%APPDATA%\uv\tools\agent-reach\Scripts\python.exe`。该环境提供 `agent_reach` 和 `requests`。Playwright 来自 `%USERPROFILE%\.agent-reach\tools\cloakbrowser\venv\Lib\site-packages`。因此单独安装一个通用 Python 依赖列表不足以运行。更换路径时同步核对启动脚本、每周任务和浏览器模块。

页面变动时先查笔记 ID、图片列表、评论加载状态与按钮选择器。网页显示总数为空时保持未知。检查 `subCommentHasMore` 时，要同时看展开状态、剩余分页和实际去重条数。遇到登录、验证、限流时按提示停止，勿自动切换账号或绕过验证。

## 验证与分享

在项目根目录的 PowerShell 运行以下离线检查。`export` 会重建可再生的导出文件，请勿把手写内容放进 `input.md`。

```powershell
.\scripts\xhs.cmd --help
& "$env:APPDATA\uv\tools\agent-reach\Scripts\python.exe" -m unittest discover -s tests -v
.\scripts\xhs.cmd status
.\scripts\xhs.cmd export
git diff --check
git status --short
git -c core.quotepath=false ls-files
```

确认文件列表不含个人内容后，使用已提交版本打包。不会包含工作区里尚未提交的改动。

```powershell
New-Item -ItemType Directory -Force -Path dist | Out-Null
git archive --format=zip --prefix=xhs-collector/ -o dist/xhs-collector.zip HEAD
```

在一个空目录解压验证。双击 BAT 应只生成带说明的空白清单，离线状态应没有笔记。再用自己的账号做小样本测试，观察图片数量、楼中楼和重跑去重。个人测试输入不要提交。
