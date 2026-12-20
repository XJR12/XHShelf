"""Local favorite archiver with optional summary generation."""
import argparse
import re
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from archive import DATA, NOTES, ROOT, coverage, export, export_index, publish, read_json, snapshot, write_json


def note_id(url):
    u = urlsplit(url)
    if u.scheme == "https" and u.netloc in {"www.xiaohongshu.com", "xiaohongshu.com"}:
        m = re.fullmatch(r"/(?:explore|search_result|discovery/item|user/profile/[0-9a-f]+)/([0-9a-f]{24})/?", u.path)
        if m:
            return m[1]
    raise ValueError("请每行放一条完整的小红书网页版笔记链接。")


def read_links(path):
    import requests
    from agent_reach.runtime.result import ReachError
    if not path.is_file():
        raise ValueError(f"未找到 {path.name}，请先保存链接文件。")
    targets = {}
    seen = set()
    for number, line in enumerate(path.read_text("utf-8-sig").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        urls = re.findall(r'https?://[^\s<>"，。；、【】]+', line)
        if not urls:
            print(f"第 {number} 行未找到链接，已跳过。")
        for url in urls:
            url = url.rstrip("）)].,;！")
            if url in seen:
                continue
            seen.add(url)
            try:
                u = urlsplit(url)
                if u.netloc in {"xhslink.com", "www.xhslink.com"}:
                    # Only resolve the official short link. Validate its destination before opening.
                    with requests.get(u._replace(scheme="https").geturl(), timeout=10,
                                      allow_redirects=False, stream=True) as response:
                        if response.status_code in (403, 429):
                            raise ReachError("RATE_LIMITED", "短链接访问受限")
                        url = response.headers.get("Location", "")
                        u = urlsplit(url)
                nid = note_id(url)
                if u.path.startswith("/discovery/item/"):
                    url = u._replace(netloc="www.xiaohongshu.com", path=f"/explore/{nid}").geturl()
                if nid not in targets or "xsec_token=" in url:
                    targets[nid] = url
            except (ValueError, requests.RequestException):
                print(f"第 {number} 行有链接无法识别，请换成浏览器地址栏里的完整笔记链接。已跳过。")
    return targets


def snapshots():
    index = {}
    for file in NOTES.glob("*/coverage.json"):
        index[read_json(file)["note_id"]] = file.parent
    return index


def complete(stats):
    return (stats.get("source") != "xhs-archiver" and stats["comments_verified"] and stats["images_downloaded"] == stats["images_expected"]
            and stats.get("comment_images_downloaded") == stats.get("comment_images_expected"))


def describe(stats):
    state = "已核对" if complete(stats) else "部分采集"
    return (f'{state}  图片 {stats["images_downloaded"]}/{stats["images_expected"]}  '
            f'评论配图 {stats.get("comment_images_downloaded", 0)}/{stats.get("comment_images_expected", 0)}  '
            f'评论 {stats["total"]}/{stats["displayed"] or "?"} '
            f'（一级 {stats["roots"]}，回复 {stats["replies"]}，'
            f'待展开 {len(stats["pending_threads"])} 串） {stats["stop"]}')


def progress():
    """Reconcile only the active list against local files, without printing URLs or titles."""
    from reading import read_summary
    path = DATA / "private" / "collection-links.json"
    if not path.exists():
        print("尚无收藏链接，请先运行「保存收藏链接.bat」。")
        return
    state = read_json(path)
    current = list(dict.fromkeys(state["current"]))
    articles = [nid for nid in current if not state["links"][nid]["video"]]
    index = snapshots()
    saved = [index[nid] for nid in articles if nid in index]
    stats = [snapshot(folder)[1] for folder in saved]
    summarized = sum(bool(read_summary(folder)[1]) for folder in saved)
    displayed = state.get("displayed")
    print(f'清单 {len(current)}/{displayed if displayed is not None else "未知"} 篇，'
          f'含视频 {len(current) - len(articles)} 篇。目录停止原因 {state["stop"]}。')
    print(f'图文已入库 {len(saved)}/{len(articles)} 篇，待采 {len(articles) - len(saved)} 篇。'
          f'已有摘要 {summarized} 篇，待整理 {len(saved) - summarized} 篇。')
    print(f'评论及回复 {sum(s["total"] for s in stats)} 条，'
          f'数量核对相符 {sum(bool(s["comments_verified"]) for s in stats)} 篇，'
          f'待展开 {sum(len(s["pending_threads"]) for s in stats)} 串。')
    for label, key in (("正文图片", "images"), ("评论配图", "comment_images")):
        print(f'{label} {sum(s[key+"_downloaded"] for s in stats)}/'
              f'{sum(s[key+"_expected"] for s in stats)} 张。')


def public_targets(args):
    from collection_page import profile_url, read_collection
    from collect import Error, new_page
    from link_queue import load_links, save_links
    url = profile_url(args.profile.read_text("utf-8-sig"))
    private = DATA / "private"
    if args.from_list:
        rows, displayed, stop = load_links(private, url, note_id)
        print(f"使用本地链接清单，共 {len(rows)} 篇。本次不会访问收藏页。")
        return {note_id(u): u for _, u, v in rows if not (args.skip_videos and v)}, stop

    def checkpoint(rows, count):
        save_links(private, url, rows, count, "interrupted", note_id)

    try:
        with new_page() as page:
            rows, displayed, stop = read_collection(page, url, note_id, None if args.all_visible else args.limit,
                                                    progress=checkpoint if args.all_visible else None)
    except Error:
        raise ValueError("无法打开公开收藏页，检查专用浏览器、主页和登录状态。") from None
    print(f'收藏目录 {len(rows)}/{displayed if displayed is not None else "?"}，停止原因 {stop}。')
    if stop in {"login_dialog", "login"}:
        raise ValueError("主页出现登录提示，请本人检查专用窗口。已保存的链接仍在本机。")
    if not rows or stop not in {"limit", "count_matched", "stalled", "scroll_limit"}:
        raise ValueError("未能确认收藏列表或访问已暂停。不会切换到当前账号收藏。")
    if args.all_visible:
        save_links(private, url, rows, displayed, stop, note_id)
        print("已保存完整网址至 data/private/收藏链接.txt，包含访问参数，请勿分享。")
    notes = [dict(note_id=note_id(u), index=i, video=v) for i, u, v in rows]
    filename = "collection.json" if args.all_visible else "collection-preview.json"
    write_json(DATA / "private" / filename,
               dict(displayed=displayed, stop=stop, notes=notes))
    targets = {note_id(u): u for _, u, video in rows if not (args.skip_videos and video)}
    print(f"筛选后 {len(targets)} 篇，目录中标有视频 {sum(n['video'] for n in notes)} 篇。")
    return targets, stop


def run_folders(stamp, index):
    """Only use current versions actually published by this run."""
    if not re.fullmatch(r"[0-9]{8}-[0-9]{6}", stamp):
        raise ValueError("请输入批次编号，例如 20260101-120000。")
    report = read_json(DATA / "runs" / f"{stamp}.json")
    for nid, result in report["results"].items():
        if not result.get("published"):
            continue
        folder = index.get(nid)
        if not folder or read_json(folder / "coverage.json").get("captured_at") != stamp:
            print("一篇已替换或移走的快照已跳过。")
            continue
        yield folder


def run(args):
    from collect import STOP, Error, comment_images, cooldown, favorites, new_page, read_note, save_images
    if cooldown("xiaohongshu"):
        print("小红书渠道仍在限流，已停止。")
        return 2
    if args.summarize:
        from summarize import settings
        settings()
    partial_list = False
    if args.action == "sync" and args.profile:
        targets, reason = public_targets(args)
        partial_list = reason in {"stalled", "scroll_limit", "interrupted"}
        if args.list_only or not targets:
            return int(partial_list)
    elif args.action == "sync":
        urls = favorites(args.limit)
        print(f"收藏页本次返回 {len(urls)} 条，最多查 {args.limit} 条，无法据此确认全量。")
        targets = {note_id(u): u for u in urls}
    else:
        targets = read_links(args.file)
    if not targets:
        raise ValueError("没有可采集的链接。请在文本文件中粘贴链接，按 Ctrl+S 保存再运行。")
    index = snapshots()
    pending = {}
    for nid, url in targets.items():
        if nid in index and not args.refresh and (args.new_only or complete(snapshot(index[nid])[1])):
            if args.export:
                export(index[nid])
            continue
        pending[nid] = url
    skipped = len(targets) - len(pending)
    deferred = []
    if args.batch and len(pending) > args.batch:
        deferred = list(pending)[args.batch:]
        pending = dict(list(pending.items())[:args.batch])
        print(f"本批限 {args.batch} 篇，另有 {len(deferred)} 篇暂缓。")
    now = datetime.now()
    while True:
        stamp = now.strftime("%Y%m%d-%H%M%S")
        log = DATA / "runs" / f"{stamp}.json"
        if not log.exists() and not any((DATA / "history" / nid / stamp).exists() or
                nid in index and read_json(index[nid] / "coverage.json").get("captured_at") == stamp
                for nid in pending):
            break
        now += timedelta(seconds=1)
    report = dict(source="profile" if getattr(args, "profile", None) else args.action,
                  skipped=skipped, deferred=deferred,
                  remaining=list(pending), results={})
    write_json(log, report)
    print(f'批次 {stamp}，跳过已有 {report["skipped"]} 篇，本次待采 {len(pending)} 篇。')
    if not pending:
        return int(partial_list)
    failed = partial_list
    with new_page() as page:
        for number, (nid, url) in enumerate(pending.items(), 1):
            print(f"[{number}/{len(pending)}] 正在加载笔记和评论…", flush=True)
            diagnostics = {}
            try:
                raw, reason, clicks = read_note(page, url, nid, args.seconds, diagnostics=diagnostics)
            except Error as exc:
                raw, reason = None, type(exc).__name__
            result = {"stop": reason, **diagnostics}
            if raw:
                folder = DATA / "history" / nid / stamp
                raw.update(stop=reason, clicks=clicks)
                write_json(folder / "raw.json", raw)
                media_stop = [reason] if reason in STOP else []
                files = save_images(raw["note"].get("imageList", []), folder / "images", stop=media_stop)
                pictures = comment_images(raw["comments"], folder / "images", media_stop)
                result = coverage(raw, files, pictures)
                if media_stop and reason not in STOP:
                    reason = result["media_stop"] = media_stop[0]
                    diagnostics["signal"] = "media_response"
                    print("图片访问受限，停止下载并保留本次进度。")
                result.update(diagnostics)
                write_json(folder / "coverage.json", result)
                if args.export:
                    export(folder)
                result["published"] = publish(folder, index.get(nid))
                print(result["title"] or nid, describe(result))
                failed |= not result["published"] or not complete(result)
            else:
                failed = True
                print(f"本篇未获取，原因 {reason}")
            report["results"][nid] = result
            report["remaining"].remove(nid)
            write_json(log, report)
            if reason in STOP:
                print("请本人运行 agent-reach login xiaohongshu 登录后重新采集。"
                      if reason == "login" else "请等待限流结束或在官方页面完成验证。")
                print(f'已暂停，还有 {len(report["remaining"])} 篇未尝试。')
                if args.summarize:
                    print(f"未发送给模型。可单独整理本批已入库材料：scripts\\xhs.cmd summarize --run {stamp}")
                return 2
    if args.summarize:
        from summarize import process
        process(run_folders(stamp, snapshots()))
    return 1 if failed else 0


def main():
    parser = argparse.ArgumentParser(description="小红书本地采集，默认不调用模型")
    commands = parser.add_subparsers(dest="action", required=True)
    links = commands.add_parser("links", help="采集文本文件里的链接")
    links.add_argument("file", nargs="?", type=Path, default=ROOT / "待采集.txt")
    sync = commands.add_parser("sync", help="读取登录账号收藏列表，跳过已核对的笔记")
    sync.add_argument("--limit", type=int, default=30, help="最近多少篇，1 至 100")
    sync.add_argument("--profile", type=Path, help="保存公开主页网址的本地文本文件")
    sync.add_argument("--all-visible", action="store_true", help="分段滚动查看公开收藏目录")
    sync.add_argument("--list-only", action="store_true", help="仅保存公开收藏目录")
    sync.add_argument("--from-list", action="store_true", help="只从本机已保存的公开收藏链接采集详情")
    sync.add_argument("--skip-videos", action="store_true", help="跳过带视频标记的公开收藏")
    for cmd in (links, sync):
        cmd.add_argument("--summarize", action="store_true", help="向配置的模型发送本批新入库材料并精读")
        cmd.add_argument("--export", action="store_true", help="同时生成 input.md 和本地 HTML 索引")
        mode = cmd.add_mutually_exclusive_group()
        mode.add_argument("--refresh", action="store_true", help="也重新采集已核对的笔记")
        mode.add_argument("--new-only", action="store_true", help="只处理未入库的笔记")
        cmd.add_argument("--batch", type=int, help="本次最多处理的待采篇数")
        cmd.add_argument("--seconds", type=int, default=600, help="每篇评论加载时间上限，默认 600 秒")
    commands.add_parser("status", help="离线查看上次采集数量")
    commands.add_parser("progress", help="离线核对公开收藏清单的图文采集和精读进度")
    commands.add_parser("digest", help="从已有摘要重建精读书架和 Markdown 汇总")
    summarize = commands.add_parser("summarize", help="将待整理图文发送给已配置的模型")
    summarize.add_argument("--run", help="只整理此批次发布且仍是当前版本的材料")
    summarize.add_argument("--batch", type=int, default=1, help="最多生成几篇，默认 1")
    commands.add_parser("export", help="离线生成各篇的 input.md，保留原始记录")
    importer = commands.add_parser("import-archiver", help="离线导入 xhs-archiver 单篇目录")
    importer.add_argument("folder", type=Path, help="含 note.json 和 images/ 的目录")
    args = parser.parse_args()
    if args.action == "progress":
        try:
            progress()
            return 0
        except (KeyError, ValueError, OSError, TypeError):
            print("无法核对收藏进度，请检查本地清单和笔记文件是否齐全。")
            return 2
    if args.action == "summarize":
        from reading import build_shelf
        from summarize import process
        if args.batch < 1:
            parser.error("--batch 必须大于零")
        index = snapshots()
        folders = sorted(index.values(), key=lambda p: read_json(p / "coverage.json")["captured_at"],
                         reverse=True)
        try:
            selected = list(run_folders(args.run, index)) if args.run is not None else folders
            if not process(selected, args.batch):
                print("没有可处理的待整理图文。")
            return 0
        except (ValueError, OSError) as exc:
            print(f"精读停止：{exc}")
            return 2
        finally:
            print(build_shelf(folders))
    if args.action == "digest":
        from reading import build_shelf
        print(build_shelf(snapshots().values()))
        return 0
    if args.action == "import-archiver":
        from import_archiver import import_note
        try:
            folder, published = import_note(args.folder, snapshots())
            print(("已导入当前笔记：" if published else "现有笔记未覆盖，另存快照：") + str(folder))
            print(export_index(snapshots().values()))
            return 0
        except (AttributeError, TypeError, ValueError, OSError) as exc:
            print(f"导入错误：{exc}")
            return 2
    if args.action in ("status", "export"):
        index = snapshots()
        if not index:
            print("尚无已保存的笔记。")
        for nid, folder in index.items():
            _, stats = snapshot(folder)
            print(nid, stats["title"], describe(stats))
            if args.action == "export":
                export(folder)
                print(folder / "input.md")
        if args.action == "export" and index:
            print(export_index(index.values()))
        return 0
    if args.action == "sync" and args.from_list and (args.all_visible or args.list_only):
        parser.error("--from-list 不与 --all-visible 或 --list-only 同时使用")
    if args.action == "sync" and not args.profile and (args.all_visible or args.list_only or args.skip_videos or args.from_list):
        parser.error("公开收藏选项需要 --profile")
    if args.summarize:
        if getattr(args, "list_only", False):
            parser.error("--list-only 不能与 --summarize 同时使用")
        args.export = True
    if args.batch is not None and args.batch < 1:
        parser.error("--batch 必须大于零")
    if not 1 <= getattr(args, "limit", 30) <= 100 or args.seconds < 1:
        parser.error("--limit 应在 1 到 100 之间，--seconds 应大于 0。")
    from agent_reach.runtime.result import ReachError
    try:
        try:
            return run(args)
        finally:
            if args.export and not getattr(args, "list_only", False) and (index := snapshots()):
                print("全部本地笔记见", export_index(index.values()))
    except ReachError as exc:
        print(f"小红书采集已暂停（{exc.code}）。")
        if exc.code == "NEED_LOGIN":
            print("请本人运行 agent-reach login xiaohongshu 登录后重试。")
        if exc.code == "RATE_LIMITED":
            print("当前访问受限，已停止。请稍后再试。")
        return 2
    except (ValueError, OSError) as exc:
        print(f"输入或文件错误：{exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
