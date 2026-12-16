"""Read Xiaohongshu pages in one tab. Never send comments or modify favorites."""
import re
import time
from urllib.parse import urlsplit

from agent_reach.backends.opencli import opencli_call
from agent_reach.runtime import browser, browser_binding, tools
from agent_reach.runtime.dispatch import cooldown
from agent_reach.runtime.result import ReachError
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
    if (/^\/login/.test(location.pathname) || /登录后查看评论|请先登录后查看/.test(text)) return 'login'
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


def visit(page, url):
    browser.touch()
    response = page.goto(url, wait_until="domcontentloaded", timeout=35000)
    if response and response.status in (403, 429, 401):
        return {403: "verification", 429: "rate_limit", 401: "login"}[response.status]
    page.wait_for_timeout(2500)
    return page.evaluate(STATUS)


def read_note(page, url, note_id, seconds):
    reason = visit(page, url)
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
        return None, "login" if modal.count() else "note_unavailable", 0
    def size(detail):
        return sum(1 + len(c.get("subComments", [])) for c in detail["comments"])

    latest["firstScreen"] = size(latest)
    deadline = time.monotonic() + seconds
    stalled = 0
    clicks = 0
    skipped = set()
    while True:
        reason = page.evaluate(STATUS)
        if reason or modal.count():
            return latest, reason or "login", clicks
        # A broken thread must not prevent scrolling or opening other threads.
        more = page.locator(".parent-comment .show-more:visible").filter(
            has_text=re.compile(r"展开.*回复|查看更多回复|更多回复"))
        keys = more.evaluate_all("""els => els.map((e,i) =>
            e.closest('.parent-comment').querySelector('.comment-item')?.id || String(i))""")
        index = next((i for i, key in enumerate(keys) if key not in skipped), None)
        if index is None and latest.get("hasMore") is False and latest.get("loaded") is not False:
            return latest, "stalled" if skipped else "end", clicks
        if stalled >= 4 or time.monotonic() >= deadline:
            return latest, "stalled" if stalled >= 4 else "time_limit", clicks
        browser.touch()
        try:
            if index is not None:
                more.nth(index).click(timeout=2500)
                clicks += 1
            else:
                page.evaluate("""() => {
                    const last = [...document.querySelectorAll('.parent-comment')].at(-1)
                    last?.scrollIntoView({block:'end'})
                    const box = document.querySelector('.note-scroller')
                    if (box) box.scrollTop = box.scrollHeight
                }""")
            page.wait_for_timeout(1500)
            current = page.evaluate(DETAIL, note_id)
            if current and size(current) == size(latest) and not modal.count():
                page.wait_for_timeout(1200)
                current = page.evaluate(DETAIL, note_id)
        except PlaywrightTimeout:
            if index is None:
                return latest, "stalled", clicks
            skipped.add(keys[index])
            continue
        except Error:
            return latest, "page_changed", clicks
        if not current:
            return latest, "page_changed", clicks
        if size(current) < size(latest):
            return latest, "list_changed", clicks
        if size(current) > size(latest):
            stalled = 0
        elif index is not None:
            skipped.add(keys[index])
        else:
            stalled += 1
        current["firstScreen"] = latest["firstScreen"]
        latest = current


def save_images(items, folder, prefix=""):
    """Download public CDN images without forwarding browser cookies."""
    import requests
    folder.mkdir(exist_ok=True)
    files = []
    for i, item in enumerate(items, 1):
        src = item.get("urlDefault") or item.get("urlPre") or item.get("url") or ""
        parsed = urlsplit(src)
        name = None
        if re.fullmatch(r"[a-z0-9.-]+\.xhscdn\.com", parsed.netloc) and parsed.scheme in ("https", "http"):
            for attempt in range(2):
                try:
                    response = requests.get(parsed._replace(scheme="https").geturl(),
                                            headers={"Referer": SITE + "/", "Accept-Encoding": "identity"},
                                            timeout=20, allow_redirects=False)
                    kind = response.headers.get("Content-Type", "").split(";")[0].lower()
                    ext = {"image/webp":"webp", "image/jpeg":"jpg", "image/png":"png",
                           "image/avif":"avif", "image/gif":"gif"}.get(kind)
                    if response.status_code == 200 and ext and response.content:
                        name = f"images/{prefix}{i:02}.{ext}"
                        (folder.parent / name).write_bytes(response.content)
                    break
                except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError):
                    if not attempt:
                        time.sleep(1)
                except requests.RequestException:
                    break
        if not name:
            print(f"图片 {prefix}{i:02} 未下载，请检查本篇图片数量。")
        files.append(name)
    return files


def comment_images(roots, folder):
    files = {}
    for root in roots:
        for row in [root, *root.get("subComments", [])]:
            if row.get("pictures") and row["id"] not in files:
                files[row["id"]] = save_images(row["pictures"], folder, f"comment-{len(files)+1}-")
    return files
