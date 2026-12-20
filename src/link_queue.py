"""Private, incremental snapshot of links as they appeared on a public profile."""
from datetime import datetime

from archive import read_json, write_json


def save_links(private, profile, rows, displayed, stop, note_id):
    path = private / "collection-links.json"
    old = read_json(path) if path.exists() else {}
    if old and old["profile"] != profile:
        raise ValueError("本机链接清单属于另一个主页，请先移走旧清单和 collection-links.json。")
    current = {}
    for index, url, video in rows:
        if "\n" in url or "\r" in url:
            raise ValueError("收藏卡片的地址含换行，停止保存。")
        current[note_id(url)] = dict(index=index, url=url, video=video)
    if not current:
        return
    # Retain links missing from a later, shorter scan without scheduling stale notes.
    previous = old.get("links", {})
    combined = {**current, **{k: v for k, v in previous.items() if k not in current}}
    state = dict(profile=profile, saved_at=datetime.now().isoformat(timespec="seconds"),
                 displayed=displayed, stop=stop, current=list(current), links=combined)
    write_json(path, state)
    text_path = private / "收藏链接.txt"
    temp = text_path.with_suffix(".tmp")
    temp.write_text("".join(item["url"] + "\n" for item in combined.values()), "utf-8")
    temp.replace(text_path)


def load_links(private, profile, note_id):
    path = private / "collection-links.json"
    if not path.is_file():
        raise ValueError("尚无收藏链接，请先运行「保存收藏链接.bat」。")
    state = read_json(path)
    if state["profile"] != profile:
        raise ValueError("指定主页和已保存的链接清单不一致，已停止。")
    rows = []
    for nid in state["current"]:
        item = state["links"][nid]
        if note_id(item["url"]) != nid:
            raise ValueError("清单中的笔记编号与链接不一致，请刷新清单。")
        rows.append((item["index"], item["url"], item["video"]))
    return rows, state["displayed"], state["stop"]
