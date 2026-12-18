"""Local, model-free favorite archiver."""
import argparse
import re
from datetime import datetime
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


def run(args):
    from collect import STOP, Error, comment_images, cooldown, favorites, new_page, read_note, save_images
    if cooldown("xiaohongshu"):
        print("小红书渠道仍在限流，已停止。")
        return 2
    if args.action == "sync":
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
        if nid in index and not args.refresh and complete(snapshot(index[nid])[1]):
            if args.export:
                export(index[nid])
            continue
        pending[nid] = url
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    report = dict(source=args.action, skipped=len(targets) - len(pending),
                  remaining=list(pending), results={})
    log = DATA / "runs" / f"{stamp}.json"
    write_json(log, report)
    print(f'跳过已核对 {report["skipped"]} 篇，本次待采 {len(pending)} 篇。')
    if not pending:
        return 0
    failed = False
    with new_page() as page:
        for number, (nid, url) in enumerate(pending.items(), 1):
            print(f"[{number}/{len(pending)}] 正在加载笔记和评论…", flush=True)
            try:
                raw, reason, clicks = read_note(page, url, nid, args.seconds)
            except Error as exc:
                raw, reason = None, type(exc).__name__
            result = {"stop": reason}
            if raw:
                folder = DATA / "history" / nid / stamp
                raw.update(stop=reason, clicks=clicks)
                write_json(folder / "raw.json", raw)
                files = save_images(raw["note"].get("imageList", []), folder / "images")
                pictures = comment_images(raw["comments"], folder / "images")
                result = coverage(raw, files, pictures)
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
                return 2
    return 1 if failed else 0


def main():
    parser = argparse.ArgumentParser(description="小红书本地采集，不调用模型")
    commands = parser.add_subparsers(dest="action", required=True)
    links = commands.add_parser("links", help="采集文本文件里的链接")
    links.add_argument("file", nargs="?", type=Path, default=ROOT / "待采集.txt")
    sync = commands.add_parser("sync", help="读取登录账号收藏列表，跳过已核对的笔记")
    sync.add_argument("--limit", type=int, default=30, help="最近多少篇，1 至 100")
    for cmd in (links, sync):
        cmd.add_argument("--export", action="store_true", help="同时生成 input.md 和本地 HTML 索引")
        cmd.add_argument("--refresh", action="store_true", help="也重新采集已核对的笔记")
        cmd.add_argument("--seconds", type=int, default=600, help="每篇评论加载时间上限，默认 600 秒")
    commands.add_parser("status", help="离线查看上次采集数量")
    commands.add_parser("export", help="离线生成各篇的 input.md，保留原始记录")
    importer = commands.add_parser("import-archiver", help="离线导入 xhs-archiver 单篇目录")
    importer.add_argument("folder", type=Path, help="含 note.json 和 images/ 的目录")
    args = parser.parse_args()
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
    if not 1 <= getattr(args, "limit", 30) <= 100 or args.seconds < 1:
        parser.error("--limit 应在 1 到 100 之间，--seconds 应大于 0。")
    from agent_reach.runtime.result import ReachError
    try:
        result = run(args)
        if args.export and (index := snapshots()):
            print("全部本地笔记见", export_index(index.values()))
        return result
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
