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
    stats = read_json(folder / "coverage.json")
    nid = read_json(folder / "raw.json")["note"]["noteId"]
    if not re.fullmatch("[0-9a-f]{24}", nid):
        raise ValueError("无效笔记编号")
    stats.update(note_id=nid, captured_at=folder.name)
    write_json(folder / "coverage.json", stats)
    NOTES.mkdir(exist_ok=True)
    dest = previous or title_path(stats["title"], nid)
    if previous:
        old = read_json(previous / "coverage.json")
        if old["note_id"] != nid or not re.fullmatch(r"\d{8}-\d{6}", old["captured_at"]):
            raise ValueError("历史笔记编号或时间异常")
        backup = DATA / "history" / nid / old["captured_at"]
        backup.parent.mkdir(parents=True, exist_ok=True)
        if (old.get("comments_verified") and not stats["comments_verified"]
                or stats["images_downloaded"] < old["images_downloaded"]):
            print("本次内容有缺失，已存入历史，保留原来的主目录。")
            return
        previous.rename(backup)
    try:
        folder.rename(dest)
    except OSError:
        if previous:
            backup.rename(previous)
        raise


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), "utf-8")
    temp.replace(path)


def read_json(path):
    return json.loads(path.read_text("utf-8"))


def unique(rows):
    return list({row["id"]: row for row in rows}.values())


def coverage(raw, files, pictures=None):
    note = raw["note"]
    roots = unique(raw["comments"])
    replies = unique([s for c in roots for s in c.get("subComments", [])])
    count = str(note.get("interactInfo", {}).get("commentCount", ""))
    pending = []
    for c in roots:
        n = len(unique(c.get("subComments", [])))
        expected = str(c.get("subCommentCount", ""))
        missing = (expected.isdigit() and int(expected) > n) or (
            expected.endswith("+") and expected[:-1].isdigit() and n <= int(expected[:-1]))
        # The initial flag can stay true after the last expansion.
        expanded = (c.get("expended") and c.get("hasMore") is False
                    and expected.isdigit() and int(expected) == n)
        if missing or (c.get("subCommentHasMore") and not expanded):
            pending.append(c["id"])
    total = len(roots) + len(replies)
    matched = total == int(count) if count.isdigit() else None
    verified = (raw["stop"] == "end" and raw.get("hasMore") is False
                and matched is True and not pending)
    pictures = pictures or {}
    return dict(title=note.get("title"), type=note.get("type"), displayed=count,
                first_screen=raw.get("firstScreen"), comment_images=pictures,
                comment_images_expected=sum(len(c.get("pictures", [])) for c in roots + replies),
                comment_images_downloaded=sum(bool(f) for group in pictures.values() for f in group),
                roots=len(roots), replies=len(replies), total=total, count_matches=matched,
                more_roots=raw.get("hasMore"), pending_threads=pending,
                stop=raw["stop"], clicks=raw.get("clicks", 0), comments_verified=verified,
                images=files, images_downloaded=sum(bool(f) for f in files),
                images_expected=len(note.get("imageList", [])))


def export(folder):
    raw = read_json(folder / "raw.json")
    stats = read_json(folder / "coverage.json")
    note = raw["note"]
    people = {note["user"]["userId"]: "作者"}
    roots = unique(raw["comments"])
    rows = [c for root in roots for c in [root, *unique(root.get("subComments", []))]]
    ids = {c["id"]: i for i, c in enumerate(rows, 1)}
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
    for root in roots:
        lines.append("")
        for c in [root, *unique(root.get("subComments", []))]:
            uid = c.get("userInfo", {}).get("userId")
            person = people.setdefault(uid, f"U{len(people)}") if uid else "未知"
            target = (c.get("targetComment") or {}).get("id") or root["id"]
            reply = "" if c is root else f' → #{ids.get(target, "未采到")}'
            pictures = stats.get("comment_images", {}).get(c["id"], [])
            extra = "".join(f' [配图 {pic or "未下载"}]' for pic in pictures)
            if c.get("pictures") and not pictures:
                extra = " [有配图，见原始记录]"
            lines.append(f'#{ids[c["id"]]} {person} ♥{c.get("likeCount", "?")}{reply} '
                         + c.get("content", "").replace("\n", "\n  ") + extra)
    (folder / "input.md").write_text("\n".join(lines) + "\n", "utf-8")


def export_index(folders):
    """A local file with relative links, no web server or external resources."""
    path = ROOT / "采集结果.html"
    rows = []
    for folder in sorted(folders, key=lambda p: p.stat().st_mtime, reverse=True):
        stats = read_json(folder / "coverage.json")
        base = quote(folder.relative_to(ROOT).as_posix(), safe="/")
        title = escape(stats["title"] or folder.parent.name)
        label = "已核对" if stats["comments_verified"] else "未核实"
        rows.append(f'<tr><td><a href="{base}/input.md">{title}</a></td>'
                    f'<td>{stats["total"]} / {escape(stats["displayed"] or "?")} · {label}</td>'
                    f'<td><a href="{base}/images/">笔记 {stats["images_downloaded"]}/{stats["images_expected"]} · '
                    f'评论 {stats.get("comment_images_downloaded", 0)}/{stats.get("comment_images_expected", 0)}</a></td>'
                    f'<td><a href="{base}/">打开目录</a></td></tr>')
    path.write_text("""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<title>小红书采集结果</title><style>
body{font:16px/1.6 "Microsoft YaHei",sans-serif;margin:6vh auto;max-width:960px;padding:0 24px;color:#253437}
table{width:100%;border-collapse:collapse;text-align:left}th,td{padding:14px;border-bottom:1px solid #ddd}
a{color:#08695d}p,th{color:#647176;font-size:14px}</style><h1>本地笔记</h1>
<p>每篇只列出最新快照。点击标题查看正文和评论，点击图片数量浏览配图。问号表示网页未提供总数。</p>
<table><tr><th>笔记</th><th>评论（已采 / 页面显示）</th><th>图片</th><th>文件</th></tr>
""" + "\n".join(rows) + "</table></html>", "utf-8")
    return path
