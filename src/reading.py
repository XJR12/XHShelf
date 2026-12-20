"""Rebuild the private reading shelf from per-snapshot Markdown, without a model."""
import re
from html import escape
from urllib.parse import quote

import archive

REFERENCE = re.compile(r"(图\s*|#)(\d{1,5})(?:[–—-](\d{1,5}))?")


def read_summary(folder):
    path = folder / "summary.md"
    if not path.is_file():
        return "", ""
    text = path.read_text("utf-8-sig").strip()
    title = ""
    if text.startswith("# "):
        heading, _, text = text.partition("\n")
        title = heading[2:].strip()
    return title, text.split("\n---\n", 1)[0].strip()


def build_shelf(folders):
    archive.DATA.mkdir(parents=True, exist_ok=True)
    cards, documents = [], []
    finished = 0
    for folder in sorted(folders, key=lambda p: (archive.read_json(p / "coverage.json")
                                               .get("captured_at", ""), p.name), reverse=True):
        raw, stats = archive.snapshot(folder)
        key = raw["note"]["noteId"]
        base = quote(folder.relative_to(archive.DATA).as_posix())
        heading, summary = read_summary(folder)
        title = stats.get("title") or heading or "无标题"
        finished += bool(summary)
        status = "已精读" if summary else "待整理"
        check = "数量已核对" if stats["comments_verified"] else "未核实"
        coverage = (f'评论 {stats["total"]}/{stats["displayed"] or "?"} · {check} · '
                    f'笔记图 {stats["images_downloaded"]}/{stats["images_expected"]} · '
                    f'评论图 {stats["comment_images_downloaded"]}/{stats["comment_images_expected"]}')
        if not stats["comments_verified"]:
            reasons = {"time_limit": "达到时限", "login": "提示登录", "verification": "需验证",
                       "rate_limit": "访问受限", "stalled": "加载停滞", "end": "已到底",
                       "archiver_partial": "导入不完整", "archiver_no_comments": "未提供评论"}
            coverage += " · " + reasons.get(stats["stop"], stats["stop"])
        if raw.get("source") == "xhs-archiver":
            coverage += " · 图片仅统计导入清单"
        if stats.get("media_stop"):
            coverage += " · 图片访问暂停"
        if raw["note"].get("type") == "video":
            coverage += " · 视频未转写"

        docs = [f"## {title}", f"{status} · {coverage}"]
        links = []
        for file, label in [("summary.md", "精读原文"), ("input.md", "正文与评论"), ("images", "配图")]:
            if (folder / file).exists():
                links.append(f"[{label}]({base}/{file})")
        docs.append(" · ".join(links))
        if summary:
            docs.append(re.sub(r"^## ", "### ", summary, flags=re.M))
        documents.append("\n\n".join(docs))

        rows = list(archive.comment_rows(raw, stats))
        images = stats["images"]

        def cite(match):
            marker, first, last = match.groups()
            start, end = int(first), int(last or first)
            pics = marker.startswith("图")
            if not 1 <= start <= end <= (len(images) if pics else len(rows)):
                return match[0]
            refs = []
            for n in range(start, end + 1):
                if pics:
                    path = images[n - 1]
                    refs.append(f'<a href="{base}/{quote(path)}">图 {n}</a>' if path else f"图 {n} 缺失")
                else:
                    refs.append(f'<a href="#c{key}-{n}">#{n}</a>')
            return "、".join(refs)

        def picture(path, label):
            if not path:
                return f"<span>{label} 缺失</span>"
            url = f"{base}/{quote(path)}"
            return (f'<a href="{url}"><img src="{url}" loading="lazy" alt="{label}">'
                    f'<small>{label}</small></a>')

        body = []
        for line in summary.splitlines():
            if not line.strip():
                continue
            tag = "h3" if line.startswith("## ") else "p"
            safe = escape(line.removeprefix("## ").removeprefix("- "))
            safe = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", safe)
            body.append(f"<{tag}>{REFERENCE.sub(cite, safe)}</{tag}>")

        context = [f'<p>{escape(raw["note"].get("desc") or "无正文")}</p><div class="pics">']
        context.extend(picture(pic, f"图 {n}") for n, pic in enumerate(images, 1))
        context.append("</div>")
        for n, reply, person, text, pics in rows:
            context.append(f'<div class="row" id="c{key}-{n}"><b>#{n} {REFERENCE.sub(cite, escape(reply))}'
                           f' · {escape(person)}</b> {escape(text)}')
            if pics:
                context.append('<div class="pics">' + "".join(
                    picture(pic, f"配图 {i}") for i, pic in enumerate(pics, 1)) + "</div>")
            context.append("</div>")
        cards.append(f'<article data-pending="{int(not summary)}"><header><small>{status}</small>'
                     f'<h2>{escape(title)}</h2><div class="meta">{escape(coverage)}</div>'
                     f'{"".join(body)}</header><details><summary>查看正文、图片与 {len(rows)} 条留言</summary>'
                     f'{"".join(context)}</details></article>')

    heading = f"{len(cards)} 篇收藏 · 已精读 {finished} 篇 · 待整理 {len(cards)-finished} 篇"
    markdown = "# 收藏精读\n\n" + heading + "\n\n" + "\n\n---\n\n".join(documents) + "\n"
    html = PAGE.replace("@heading", heading).replace("@articles", "\n".join(cards))
    for name, text in [("精读汇总.md", markdown), ("精读书架.html", html)]:
        path = archive.DATA / name
        temp = path.with_suffix(path.suffix + ".tmp")
        temp.write_text(text, "utf-8")
        temp.replace(path)
    return path


PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>收藏精读 · XHShelf</title>
<style>
*{box-sizing:border-box}body{margin:auto;max-width:850px;padding:32px 16px 70px;background:#f5f4ef;
color:#232e2b;font:16px/1.85 system-ui,"Microsoft YaHei",sans-serif;overflow-wrap:anywhere}
small,a,b,h3,summary{color:#176455}a{text-underline-offset:4px;white-space:nowrap}
h1,h2,h3,p{margin:0 0 12px}h1,h2{font-family:serif;line-height:1.4}h2{font-size:23px}
h3{margin-top:18px;font-size:16px}article{margin:20px 0;padding:clamp(16px,4vw,34px);background:#fff;
border:1px solid #e4e2da;border-radius:14px}input[type=search]{padding:12px;width:100%;border:1px solid #c8cec6;
border-radius:8px;margin:14px 0;font-size:16px}summary{cursor:pointer;font-weight:bold}
details{padding-top:12px;border-top:1px solid #eee}details p,.row{white-space:pre-wrap}
.row{padding:10px;border-bottom:1px solid #eee;scroll-margin:30px}.row:target{background:#fff1bb}
.pics{display:flex;gap:10px;flex-wrap:wrap}.pics a{text-align:center}
img{display:block;width:100px;height:104px;object-fit:contain}.meta,label,output{color:#57665f;font-size:14px}
</style><body><small>XHShelf　/　本地阅读</small><h1>收藏精读</h1>
<div>@heading　<a href="精读汇总.md">文档</a></div>
<input type="search" placeholder="搜索标题、摘要和评论精华" aria-label="搜索精读">
<label><input type="checkbox"> 只看待整理</label>　<output></output>
<main>@articles</main>
<script>
const [query,pending]=document.querySelectorAll('input'), cards=[...document.querySelectorAll('article')];
function filter(){
 let count=0;
 for(const card of cards){
  card.hidden=pending.checked && card.dataset.pending==='0' ||
    !card.querySelector('header').textContent.toLowerCase().includes(query.value.trim().toLowerCase());
  if(!card.hidden) count++;
 }
 document.querySelector('output').textContent='显示 '+count+' 篇';
}
function reveal(){
 const row=document.getElementById(location.hash.slice(1));
 if(row){ row.closest('details').open=true; row.scrollIntoView(); }
}
query.oninput=pending.onchange=filter;window.onhashchange=reveal;filter();reveal();
</script></body></html>"""
