"""Read a visible public collection in the dedicated browser."""
import re
from urllib.parse import urlsplit

from collect import STATUS, STOP, visit


def profile_url(value):
    url = urlsplit(value.strip())
    if (url.scheme != "https" or url.netloc != "www.xiaohongshu.com"
            or not re.fullmatch(r"/user/profile/[a-f0-9]{24}/?", url.path)):
        raise ValueError("请提供小红书网页版个人主页地址")
    return "https://www.xiaohongshu.com" + url.path.rstrip("/")


CARDS = """() => {
    const tabs = [...document.querySelectorAll('.sub-tab-list')]
    const i = tabs.findIndex(t => t.classList.contains('active') && t.innerText.trim() === '收藏')
    const panel = document.querySelectorAll('.tab-content-item')[i]
    if (!panel) return null
    const label = panel.querySelector('.reds-tab-item.active')?.innerText.trim() || ''
    if (!label.startsWith('笔记')) return null
    const count = label.match(/^笔记[^0-9]*([0-9]+)$/)
    const rows = [...panel.querySelectorAll('section.note-item')].map(card => ({
        index: card.getAttribute('data-index'), id: card.getAttribute('data-note-id'),
        url: card.querySelector('a.cover')?.href, video: !!card.querySelector('.play-icon')
    }))
    return {rows, displayed: count ? Number(count[1]) : null}
}"""


def read_collection(page, url, note_id, limit=None, progress=None):
    reason = visit(page, url)
    if reason:
        return [], None, reason
    if profile_url(page.url) != url:
        return [], None, "profile_changed"
    if page.locator(".login-container:visible, .login-modal:visible").count():
        return [], None, "login_dialog"
    saved = page.locator(".sub-tab-list").filter(has_text=re.compile(r"^\s*收藏\s*$"))
    if saved.count() != 1 or not saved.is_visible():
        return [], None, "collection_unavailable"
    saved.click(timeout=5000)
    page.wait_for_timeout(1800)
    entries = {}
    displayed = None
    stalled = 0
    pending_panel = 0
    for _ in range(200):
        reason = page.evaluate(STATUS)
        if reason in STOP or page.locator(".login-container:visible, .login-modal:visible").count():
            reason = reason or "login_dialog"
            break
        state = page.evaluate(CARDS)
        if profile_url(page.url) != url:
            reason = "collection_unavailable"
            break
        if state is None:
            # Wait in place during a transient redraw. Never guess the active tab.
            if pending_panel >= 3:
                reason = "collection_unavailable"
                break
            pending_panel += 1
            page.wait_for_timeout(600)
            continue
        pending_panel = 0
        displayed = state["displayed"]
        before = len(entries)
        for row in state["rows"]:
            if not row["url"] or not (row["index"] or "").isdigit():
                continue
            try:
                nid = note_id(row["url"])
            except ValueError:
                continue
            if row["id"] and row["id"] != nid:
                continue
            entries[nid] = (int(row["index"]), row["url"], row["video"])
        if progress and len(entries) > before:
            progress(sorted(entries.values())[:limit], displayed)
        if (displayed is not None and len(entries) == displayed and entries
                and {row[0] for row in entries.values()} == set(range(displayed))):
            reason = "count_matched"
            break
        if limit and set(range(limit)).issubset(row[0] for row in entries.values()):
            reason = "limit"
            break
        stalled = stalled + 1 if before == len(entries) else 0
        at_bottom = page.evaluate("window.scrollY + innerHeight >= document.documentElement.scrollHeight - 5")
        if stalled >= 4 and at_bottom:
            reason = "stalled"
            break
        page.evaluate("window.scrollBy(0, innerHeight * 1.25)")
        page.wait_for_timeout(1800 if at_bottom else 650)
    else:
        reason = "scroll_limit"
    return sorted(entries.values())[:limit], displayed, reason
