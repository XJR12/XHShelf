"""Offline adapter for the JSON and image files produced by xhs-archiver."""
import re
import shutil
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath

import archive


_MEDIA_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".bmp", ".heic", ".heif"}


def _list(value):
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise ValueError("归档格式错误：预期对象列表")
    return value


def _load(folder, name):
    path = (folder / name).resolve()
    if not path.is_relative_to(folder) or not path.is_file():
        raise ValueError(f"缺少可读取的本地 {name}")
    value = archive.read_json(path)
    if not isinstance(value, dict) or type(value.get("schema_version")) is not int or value["schema_version"] != 1:
        raise ValueError(f"不支持 {name} 的结构或版本")
    return value


def _copy(source, destination, item, stem):
    file = item.get("file")
    if not isinstance(file, str) or "\\" in file or ":" in file:
        return None
    rel = PurePosixPath(file)
    ext = rel.suffix.lower()
    if rel.is_absolute() or ".." in rel.parts or rel.parts[:1] != ("images",) or ext not in _MEDIA_EXTENSIONS:
        return None
    path = (source / file).resolve()
    if not path.is_relative_to(source / "images") or not path.is_file() or not path.stat().st_size:
        return None
    dest = destination / "images" / (stem + ext)
    dest.parent.mkdir(exist_ok=True)
    shutil.copyfile(path, dest)
    return dest.relative_to(destination).as_posix()


def _author(value):
    return {"userId": (value or {}).get("user_id")}


def _comment(row):
    cid = row.get("id")
    if not isinstance(cid, str) or not cid:
        raise ValueError("归档缺少评论编号")
    likes = row.get("liked_count")
    return {"id": cid, "content": row.get("content") or "", "likeCount": likes if likes is not None else "?",
            "userInfo": _author(row.get("author")), "pictures": _list(row.get("images", []))}


def import_note(folder, existing):
    if (folder / "raw.json").exists():
        raise ValueError("这是 XHShelf 自己的存档，无需再导入")
    folder = folder.resolve()
    note = _load(folder, "note.json")
    nid = note.get("note_id")
    if not isinstance(nid, str) or not re.fullmatch("[0-9a-f]{24}", nid):
        raise ValueError("归档缺少有效的笔记编号")
    previous = existing.get(nid)
    source_comments = (_load(folder, "comments.json") if (folder / "comments.json").exists() else None)
    if source_comments is not None and source_comments.get("note_id") != nid:
        raise ValueError("comments.json 和 note.json 的笔记编号不一致")

    body_images = _list(note.get("images", []))
    threads = []
    seen = set()
    for item in _list(source_comments.get("comments", []) if source_comments else []):
        root = _comment(item)
        root["subCommentCount"] = item.get("sub_comment_count")
        root["subComments"] = [_comment(reply) for reply in _list(item.get("sub_comments", []))]
        for row in [root, *root["subComments"]]:
            if row["id"] in seen:
                raise ValueError("归档中存在重复评论编号")
            seen.add(row["id"])
        threads.append(root)

    count = (source_comments.get("declared_total") if source_comments is not None
             else (note.get("interact") or {}).get("comment"))
    has_more = source_comments.get("has_more") if source_comments is not None else None
    verified = source_comments is not None and source_comments.get("complete") is True and has_more is False
    picture_inputs = archive.picture_groups(threads)
    for root in threads:
        for row in [root, *root["subComments"]]:
            row["pictures"] = [{} for _ in row["pictures"]]
    raw = {
        "source": "xhs-archiver",
        "note": {"noteId": nid, "title": note.get("title"), "desc": note.get("content"),
                 "type": note.get("type"), "user": _author(note.get("author")),
                 "interactInfo": {"commentCount": count if count is not None else ""},
                 "imageList": [{} for _ in body_images]},
        "comments": threads, "hasMore": has_more,
        "stop": "end" if verified else ("archiver_partial" if source_comments is not None else "archiver_no_comments"),
    }
    # An imported snapshot has local import time, not the original capture time.
    base = archive.DATA / "history" / nid
    now = datetime.now()
    while True:
        stamp = now.strftime("%Y%m%d-%H%M%S")
        staged = base / stamp
        if previous is not None and archive.read_json(previous / "coverage.json").get("captured_at") == stamp:
            now += timedelta(seconds=1)
            continue
        try:
            staged.mkdir(parents=True)
            break
        except FileExistsError:
            now += timedelta(seconds=1)
    try:
        files = [_copy(folder, staged, item, f"{i:02d}") for i, item in enumerate(body_images, 1)]
        pictures = {}
        for i, (cid, items) in enumerate(picture_inputs.items(), 1):
            pictures[cid] = [_copy(folder, staged, item, f"comment-import-{i}-{j:02d}")
                             for j, item in enumerate(items, 1)]
        archive.write_json(staged / "raw.json", raw)
        stats = archive.coverage(raw, files, pictures)
        stats["source"] = "xhs-archiver"
        archive.write_json(staged / "coverage.json", stats)
        archive.export(staged)
    except Exception:
        shutil.rmtree(staged)
        raise

    # An external capture cannot prove that all original pictures were listed.
    # Keep an existing current snapshot intact, especially its manual summary.
    if previous is not None:
        stats.update(note_id=nid, captured_at=stamp)
        archive.write_json(staged / "coverage.json", stats)
        return staged, False
    archive.publish(staged)
    current = next(p.parent for p in archive.NOTES.glob("*/coverage.json")
                   if archive.read_json(p)["note_id"] == nid)
    return current, True
