"""Read Xiaohongshu pages in one tab. Never send comments or modify favorites."""
import re
import time
from urllib.parse import urlsplit

from agent_reach.backends.opencli import opencli_call
from agent_reach.runtime import browser, browser_binding, tools
from agent_reach.runtime.dispatch import cooldown
from agent_reach.runtime.result import ReachError
from archive import picture_groups
from browser_session import new_page
from playwright.sync_api import Error, TimeoutError as PlaywrightTimeout

SITE = "https://www.xiaohongshu.com"
STOP = {"login", "verification", "rate_limit"}
DETAIL = """id => {
    const ref = window.__INITIAL_STATE__?.note?.noteDetailMap
    const row = (ref?._value ?? ref)?.[id]
    if (row?.note?.noteId !== id) return null
    const comments = row.comments
    return JSON.parse(JSON.stringify({note:row.note, comments:comments?.list ?? [],
        hasMore:comments?.hasMore, loaded:comments?.firstRequestFinish},
        (k,v) => /token|cookie|signature/i.test(k) ? undefined : v))
}"""
STATUS = r"""() => {
    const text = document.body?.innerText || ''
    if (/website-login\/error|captcha|verify\/center/.test(location.pathname)
        || document.querySelector('#captcha-container, .verify-modal')
        || /安全验证|访问链接异常|安全限制/.test(text.slice(0,150))) return 'verification'
    if (/访问过于频繁|操作过于频繁/.test(text.slice(0,150))) return 'rate_limit'
    if (/^\/login/.test(location.pathname)) return 'login'
    const login = /登录后查看评论|请先登录后查看/
    if (login.test(text)) {
        // Text quoted by a commenter is not a site notice. Real dialogs still stop the run.
        const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
        const parts = []
        while (walker.nextNode()) {
            const node = walker.currentNode
            const el = node.parentElement
            if (!el || !el.getClientRects().length) continue
            if (el.closest('.comment-item .content, .note-content .desc') &&
                !el.closest('.login-container, .login-modal, .login-tip, [role="dialog"]')) continue
            parts.push(node.nodeValue)
        }
        if (login.test(parts.join(''))) return 'login'
    }
    return ''
}"""


def favorites(limit):
    """Use OpenCLI's existing read-only saved-list command."""
    tools.extend_path()
    with browser_binding.query_slot("xiaohongshu"):
        rows = opencli_call("xiaohongshu", ["saved", "--limit", str(limit)], timeout=100)
    if isinstance(rows, dict):
        rows = rows.get("data") or rows.get("items")
    if not rows or not isinstance(rows, list):
        raise ReachError("EMPTY", "未能确认收藏列表")
    return [row["url"] for row in rows]


def visit(page, url, diagnostics=None):
    browser.touch()
    response = page.goto(url, wait_until="domcontentloaded", timeout=35000)
    if response and response.status in (403, 429, 401):
        if diagnostics is not None:
            diagnostics["signal"] = f"http_{response.status}"
        return {403: "verification", 429: "rate_limit", 401: "login"}[response.status]
    page.wait_for_timeout(2500)
    reason = page.evaluate(STATUS)
    if reason and diagnostics is not None:
        diagnostics["signal"] = "arrival_notice"
    return reason


def merge_comments(previous, current):
    """Union successive page states, retaining order and media from recycled rows."""
    merged = {}
    for row in [*previous, *current]:
        cid = row["id"]
        old = merged.get(cid, {})
        item = {**old, **row}
        if len(old.get("pictures") or []) > len(row.get("pictures") or []):
            item["pictures"] = old["pictures"]
        if old.get("subComments") or row.get("subComments"):
            item["subComments"] = merge_comments(old.get("subComments") or [],
                                                row.get("subComments") or [])
        merged[cid] = item
    return list(merged.values())


def read_note(page, url, note_id, seconds, diagnostics=None):
    if diagnostics is None:
        diagnostics = {}
    reason = visit(page, url, diagnostics)
    if reason:
        return None, reason, 0
    # Some public notes show a dismissible sign-in suggestion on arrival.
    modal = page.locator(".login-container:visible, .login-modal:visible").first
    if modal.count():
        close = modal.locator(".close-button:visible, .close:visible, [aria-label='关闭']:visible").first
        if close.count():
            try:
                close.click(timeout=2000)
                page.wait_for_timeout(600)
            except PlaywrightTimeout:
                pass
    latest = page.evaluate(DETAIL, note_id)
    if not latest:
        if modal.count():
            diagnostics["signal"] = "login_dialog"
            return None, "login", 0
        return None, "note_unavailable", 0
    def size(detail):
        return sum(1 + len(c.get("subComments") or []) for c in detail["comments"])

    latest["comments"] = merge_comments([], latest["comments"])
    latest["firstScreen"] = size(latest)
    deadline = time.monotonic() + seconds
    stalled = 0
    clicks = 0
    skipped = set()
    deferred = set()
    expanded = {}
    since_scroll = 0
    while True:
        reason = page.evaluate(STATUS)
        if reason or modal.count():
            diagnostics["signal"] = "page_notice" if reason else "login_dialog"
            return latest, reason or "login", clicks
        # A broken thread must not prevent scrolling or opening other threads.
        more = page.locator(".parent-comment .show-more:visible").filter(
            has_text=re.compile(r"展开.*回复|查看更多回复|更多回复"))
        keys = more.evaluate_all("""els => els.map((e,i) =>
            e.closest('.parent-comment').querySelector('.comment-item')?.id || String(i))""")
        # A single busy thread can otherwise consume the entire time budget.
        index = min((i for i, key in enumerate(keys) if key not in skipped),
                    key=lambda i: expanded.get(keys[i], 0), default=None)
        at_end = latest.get("hasMore") is False and latest.get("loaded") is not False
        if index is None and at_end:
            # Revisit a still-visible, unresponsive button once, after other threads.
            # Never issue another click while a reply request is still pending.
            if not any(c.get("loading") for c in latest["comments"]):
                index = next((i for i, key in enumerate(keys) if key in deferred), None)
            if index is None:
                return latest, "stalled" if skipped.intersection(keys) else "end", clicks
            deferred.remove(keys[index])
        if (stalled >= 4 and index is None) or time.monotonic() >= deadline:
            return latest, "stalled" if stalled >= 4 else "time_limit", clicks
        if not at_end and since_scroll >= 2 and stalled < 4:
            index = None
        browser.touch()
        try:
            if index is not None:
                more.nth(index).click(timeout=2500)
                clicks += 1
                expanded[keys[index]] = expanded.get(keys[index], 0) + 1
                since_scroll += 1
            else:
                since_scroll = 0
                page.evaluate("""() => {
                    const last = [...document.querySelectorAll('.parent-comment')].at(-1)
                    last?.scrollIntoView({block:'end'})
                    const box = document.querySelector('.note-scroller')
                    if (box) box.scrollTop = box.scrollHeight
                }""")
            # Wait for slow replies without clicking repeatedly or losing recycled rows.
            current = latest
            for delay in ((1500, 1200, 2400) if index is not None else (1500, 1200)):
                if time.monotonic() >= deadline:
                    break
                page.wait_for_timeout(delay)
                reason = page.evaluate(STATUS)
                if reason or modal.count():
                    diagnostics["signal"] = "page_notice" if reason else "login_dialog"
                    current["firstScreen"] = latest["firstScreen"]
                    return current, reason or "login", clicks
                previous = current
                current = page.evaluate(DETAIL, note_id)
                if not current:
                    break
                current["comments"] = merge_comments(previous["comments"], current["comments"])
                if size(current) > size(latest):
                    break
        except PlaywrightTimeout:
            if index is None:
                return latest, "stalled", clicks
            skipped.add(keys[index])
            continue
        except Error:
            return latest, "page_changed", clicks
        if not current:
            return latest, "page_changed", clicks
        if size(current) > size(latest):
            if index is not None:
                skipped.discard(keys[index])
            stalled = 0
            print(f'已读 {size(current)} 条评论及回复，展开 {clicks} 次。', flush=True)
        elif index is not None:
            if keys[index] not in skipped:
                deferred.add(keys[index])
            skipped.add(keys[index])
        else:
            stalled += 1
        current["firstScreen"] = latest["firstScreen"]
        latest = current


def image_sources(item):
    """Prefer the page's default resolution, falling back to its preview."""
    if not isinstance(item, dict):
        return
    scenes = {v.get("imageScene"): v.get("url") for v in item.get("infoList") or []
              if isinstance(v, dict)}
    seen = set()
    for src in (item.get("urlDefault"), scenes.get("WB_DFT"), item.get("url"),
                item.get("urlPre"), scenes.get("WB_PRV")):
        if not isinstance(src, str):
            continue
        try:
            parsed = urlsplit(src)
        except ValueError:
            continue
        if parsed.scheme not in ("https", "http") or not re.fullmatch(r"[a-z0-9.-]+\.xhscdn\.com", parsed.netloc):
            continue
        url = parsed._replace(scheme="https", fragment="").geturl()
        if url not in seen:
            seen.add(url)
            yield url


class MediaStop(Exception):
    """An image response explicitly required the batch to pause."""


def download_image(item, folder, stem):
    """Download public CDN images without forwarding browser cookies."""
    import requests
    for url in image_sources(item):
        for attempt in range(2):
            try:
                response = requests.get(url, headers={"Referer": SITE + "/", "Accept-Encoding": "identity"},
                                        timeout=20, allow_redirects=False)
                if response.status_code in (401, 403, 429):
                    raise MediaStop({401: "login", 403: "verification", 429: "rate_limit"}[response.status_code])
                kind = response.headers.get("Content-Type", "").split(";")[0].lower()
                ext = {"image/webp":"webp", "image/jpeg":"jpg", "image/png":"png",
                       "image/avif":"avif", "image/gif":"gif"}.get(kind)
                if response.status_code == 200 and ext and response.content:
                    name = f"{stem}.{ext}"
                    (folder / name).write_bytes(response.content)
                    return f"images/{name}"
                break
            except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError):
                if not attempt:
                    time.sleep(1)
            except requests.RequestException:
                break


def save_images(items, folder, prefix="", stop=None):
    folder.mkdir(exist_ok=True)
    files = []
    for i, item in enumerate(items, 1):
        if stop:
            files.append(None)
            continue
        try:
            name = download_image(item, folder, f"{prefix}{i:02}")
        except MediaStop as exc:
            if stop is None:
                raise
            stop.append(str(exc))
            name = None
        if not name:
            print(f"图片 {prefix}{i:02} 未下载，请检查本篇图片数量。")
        files.append(name)
    return files


def comment_images(roots, folder, stop=None):
    return {cid: save_images(pics, folder, f"comment-{i}-", stop)
            for i, (cid, pics) in enumerate(picture_groups(roots).items(), 1)}
