"""Local snapshots and optional text export. No browser or AI dependencies."""
import json
import re
from html import escape
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
NOTES = DATA / "notes"


def title_path(title, nid):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', ' ', title or "")
    name = " ".join(name.split())[:70].strip(" .") or "无标题"
    if re.match(r'^(con|prn|aux|nul|com\d|lpt\d)(\.|$)', name, re.I):
        name = "_" + name
    path = NOTES / name
    if path.exists():
        path = NOTES / f"{name}（{nid[-8:]}）"
    return path


def publish(folder, previous=None):
    """Keep the current note directly under its title. Archive prior versions by ID."""
    raw, stats = snapshot(folder)
    nid = raw["note"]["noteId"]
    if not re.fullmatch("[0-9a-f]{24}", nid):
        raise ValueError("无效笔记编号")
    stats.update(note_id=nid, captured_at=folder.name)
    write_json(folder / "coverage.json", stats)
    NOTES.mkdir(exist_ok=True)
    dest = previous or title_path(stats["title"], nid)
    if previous:
        old_raw, old = snapshot(previous)
        if old["note_id"] != nid or not re.fullmatch(r"\d{8}-\d{6}", old["captured_at"]):
            raise ValueError("历史笔记编号或时间异常")
        backup = DATA / "history" / nid / old["captured_at"]
        backup.parent.mkdir(parents=True, exist_ok=True)
        def ids(detail):
            return {row["id"] for root, replies in comment_threads(detail["comments"])
                    for row in [root, *replies]}

        if (old.get("comments_verified") and not stats["comments_verified"]
                or ids(old_raw) - ids(raw) and not stats["comments_verified"]
                or stats["images_downloaded"] < old["images_downloaded"]
                or saved_slots(old["comment_images"]) - saved_slots(stats["comment_images"])):
            print("本次内容有缺失，已存入历史，保留原来的主目录。")
            return False
        previous.rename(backup)
    try:
        folder.rename(dest)
    except OSError:
        if previous:
            backup.rename(previous)
        raise
    return True


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), "utf-8")
    temp.replace(path)


def read_json(path):
    return json.loads(path.read_text("utf-8"))


def comment_threads(rows):
    """Keep replies from earlier pages even if a repeated root has no replies."""
    roots = {}
    replies = {}
    for row in rows:
        cid = row["id"]
        roots[cid] = row
        for reply in row.get("subComments") or []:
            replies[reply["id"]] = (cid, reply)
    threads = {cid: (root, []) for cid, root in roots.items()}
    for cid, reply in replies.values():
        threads[cid][1].append(reply)
    return list(threads.values())


def picture_groups(roots):
    """One ordered list per comment ID, including replies seen on multiple pages."""
    groups = {}
    for root in roots:
        for row in [root, *(root.get("subComments") or [])]:
            pics = row.get("pictures") or []
            if len(pics) > len(groups.get(row["id"], [])):
                groups[row["id"]] = pics
    return groups


def saved_slots(groups):
    return {(cid, i) for cid, files in groups.items()
            for i, name in enumerate(files) if name}


def snapshot(folder):
    """Recheck local attachments without modifying the captured records."""
    raw = read_json(folder / "raw.json")
    stats = read_json(folder / "coverage.json")
    images = []
    for name in stats["images"]:
        if (name and re.fullmatch(r"images/[\w.-]+", name)
                and (folder / name).is_file() and (folder / name).stat().st_size):
            images.append(name)
        else:
            images.append(None)
    stats.update(images=images, images_downloaded=sum(bool(f) for f in images))
    groups = {}
    for cid, pics in picture_groups(raw["comments"]).items():
        saved = stats.get("comment_images", {}).get(cid, [])
        files = []
        for i in range(len(pics)):
            name = saved[i] if i < len(saved) else None
            if (name and re.fullmatch(r"images/comment-[\w.-]+", name)
                    and (folder / name).is_file() and (folder / name).stat().st_size):
                files.append(name)
            else:
                files.append(None)
        groups[cid] = files
    stats.update(comment_images=groups, comment_images_expected=sum(map(len, groups.values())),
                 comment_images_downloaded=len(saved_slots(groups)))
    return raw, stats


def coverage(raw, files, pictures=None):
    note = raw["note"]
    threads = comment_threads(raw["comments"])
    reply_count = sum(len(replies) for _, replies in threads)
    count = str(note.get("interactInfo", {}).get("commentCount", ""))
    pending = []
    for c, replies in threads:
        n = len(replies)
        expected = str(c.get("subCommentCount", ""))
        missing = (expected.isdigit() and int(expected) > n) or (
            expected.endswith("+") and expected[:-1].isdigit() and n <= int(expected[:-1]))
        # The initial flag can stay true after the last expansion.
        expanded = (c.get("expended") and c.get("hasMore") is False
                    and expected.isdigit() and int(expected) == n)
        if missing or (c.get("subCommentHasMore") and not expanded):
            pending.append(c["id"])
    total = len(threads) + reply_count
    matched = total == int(count) if count.isdigit() else None
    verified = (raw["stop"] == "end" and raw.get("hasMore") is False
                and matched is True and not pending)
    pictures = pictures or {}
    return dict(title=note.get("title"), type=note.get("type"), displayed=count,
                first_screen=raw.get("firstScreen"), comment_images=pictures,
                comment_images_expected=sum(map(len, picture_groups(raw["comments"]).values())),
                comment_images_downloaded=len(saved_slots(pictures)),
                roots=len(threads), replies=reply_count, total=total, count_matches=matched,
                more_roots=raw.get("hasMore"), pending_threads=pending,
                stop=raw["stop"], clicks=raw.get("clicks", 0), comments_verified=verified,
                images=files, images_downloaded=sum(bool(f) for f in files),
                images_expected=len(note.get("imageList", [])))


def comment_rows(raw, stats):
    """Use the same comment numbers and reply targets in both offline views."""
    people = {raw["note"]["user"]["userId"]: "作者"}
    threads = comment_threads(raw["comments"])
    rows = [c for root, replies in threads for c in [root, *replies]]
    ids = {c["id"]: i for i, c in enumerate(rows, 1)}
    for root, replies in threads:
        for c in [root, *replies]:
            uid = c.get("userInfo", {}).get("userId")
            person = people.setdefault(uid, f"U{len(people)}") if uid else "未知"
            target = (c.get("targetComment") or {}).get("id") or root["id"]
            reply = "" if c is root else f' → #{ids.get(target, "未采到")}'
            pictures = stats.get("comment_images", {}).get(c["id"], [])
            yield ids[c["id"]], reply, f'{person} ♥{c.get("likeCount", "?")}', c.get("content") or "", pictures


def export(folder):
    raw, stats = snapshot(folder)
    note = raw["note"]
    label = "数量核对相符" if stats["comments_verified"] else "覆盖未核实"
    lines = [f'# {note.get("title", "")}', f'https://www.xiaohongshu.com/explore/{note["noteId"]}',
             f'评论{label}，已采 {stats["total"]} / 页面显示 {stats["displayed"] or "未知"}，'
             f'其中回复 {stats["replies"]}。停止原因 {stats["stop"]}。',
             "", "## 正文", note.get("desc") or "（空）", "", "## 图片（按页码）"]
    for i, name in enumerate(stats["images"], 1):
        lines.append(f'{i}. {name or "未下载"}')
    if note.get("type") == "video":
        lines.append("视频未转写，图片可能仅为封面。")
    lines += ["", "## 评论（编号、发言者、赞数、回复对象）"]
    for number, reply, person, text, pictures in comment_rows(raw, stats):
        if not reply:
            lines.append("")
        lines.append(f'#{number} {person}{reply} ' + text.replace("\n", "\n  "))
        for i, pic in enumerate(pictures, 1):
            lines.append(f'  ![#{number} 配图 {i}]({quote(pic)})' if pic else f'  [配图 {i} 未下载]')
        if pictures:
            lines.append("")
    if raw.get("source") == "xhs-archiver":
        lines += ["", "来源：xhs-archiver 的本地归档。配图数只覆盖归档中列出的文件；"
                   "不能据此确认原帖或评论区所有图都已保存。子回复的具体回复对象若未保存，只显示所属一级评论。"]
    (folder / "input.md").write_text("\n".join(lines) + "\n", "utf-8")


def gallery(raw, stats, base):
    if not stats["comment_images_expected"]:
        return ""
    items = []
    for number, reply, person, text, pictures in comment_rows(raw, stats):
        if not pictures:
            continue
        items.append(f'<p><b>#{number}{reply}</b> · {escape(person)}<br>{escape(text)}</p>')
        for i, pic in enumerate(pictures, 1):
            if pic:
                url = f'{base}/{quote(pic)}'
                items.append(f'<a href="{url}"><img loading="lazy" src="{url}" '
                             f'alt="#{number} 配图 {i}"></a>')
            else:
                items.append(f'<span>配图 {i} 未下载</span>')
    if not items:
        return ""
    return (f'<details class="comment-images"><summary>评论配图 {stats["comment_images_downloaded"]}/'
            f'{stats["comment_images_expected"]}</summary>{"".join(items)}</details>')


def refresh_digest(versions):
    """Only replace opt-in galleries for the exact snapshot used by the editor."""
    path = DATA / "收藏精读.html"
    if not path.is_file():
        return
    html = path.read_bytes().decode("utf-8")

    def render(match):
        folder = versions.get((match["id"], match["stamp"]))
        if not folder:
            return match[0]
        raw, stats = snapshot(folder)
        base = quote(folder.relative_to(DATA).as_posix())
        return match["start"] + gallery(raw, stats, base) + "<!-- /comment-images -->"

    updated = re.sub(r"(?P<start><!-- comment-images (?P<id>[0-9a-f]{24}) (?P<stamp>\d{8}-\d{6}) -->)"
                     r".*?<!-- /comment-images -->", render, html, flags=re.S)
    if updated != html:
        temp = path.with_suffix(".html.tmp")
        temp.write_bytes(updated.encode("utf-8"))
        temp.replace(path)


def export_index(folders):
    """A local file with relative links, no web server or external resources."""
    from reading import build_shelf
    folders = list(folders)
    path = ROOT / "采集结果.html"
    rows = []
    versions = {}
    for folder in sorted(folders, key=lambda p: p.stat().st_mtime, reverse=True):
        raw, stats = snapshot(folder)
        versions[raw["note"]["noteId"], stats.get("captured_at")] = folder
        base = quote(folder.relative_to(ROOT).as_posix(), safe="/")
        title = escape(stats["title"] or folder.parent.name)
        label = "已核对" if stats["comments_verified"] else "未核实"
        pictures = gallery(raw, stats, base)
        rows.append(f'<tr><td><a href="{base}/input.md">{title}</a>{pictures}</td>'
                    f'<td>{stats["total"]} / {escape(stats["displayed"] or "?")} · {label}</td>'
                    f'<td><a href="{base}/images/">笔记图 {stats["images_downloaded"]}/{stats["images_expected"]}</a></td>'
                    f'<td><a href="{base}/">打开目录</a></td></tr>')
    path.write_text("""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>小红书采集结果</title><style>
body{font:16px/1.6 "Microsoft YaHei",sans-serif;margin:6vh auto;max-width:960px;padding:0 24px;color:#253437}
table{width:100%;border-collapse:collapse;text-align:left}th,td{padding:14px;border-bottom:1px solid #ddd}
a,summary{color:#08695d}p,th{color:#647176;font-size:14px}
td{vertical-align:top;white-space:nowrap}td:first-child{width:52%;white-space:normal;overflow-wrap:anywhere}
summary{cursor:pointer;font-size:14px;margin-top:6px}details p{white-space:pre-wrap;color:#253437;margin:12px 0 6px}
img{width:112px;height:112px;object-fit:contain;background:#f2f5f5;border-radius:6px;margin-right:6px;vertical-align:middle}
span{color:#99461b;font-size:14px}
@media(max-width:760px){body{margin:24px auto;padding:0 16px}tr:first-child{display:none}tr{display:block;border-bottom:1px solid #ddd;padding:14px 0}
td{display:inline-block;border:0;padding:4px 12px 4px 0;font-size:14px}td:first-child{display:block;width:auto;font-size:16px}
td:nth-child(2):before{content:"评论 "}}</style><h1>本地笔记</h1>
<p><a href="data/精读书架.html">打开精读书架</a> · 点击标题查看正文和评论。问号表示网页未提供总数。</p>
<table><tr><th>笔记与评论配图</th><th>评论（已采 / 页面显示）</th><th>图片</th><th>文件</th></tr>
""" + "\n".join(rows) + "</table></html>", "utf-8")
    refresh_digest(versions)
    build_shelf(folders)
    return path
