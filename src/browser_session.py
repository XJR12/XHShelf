"""Use only Agent Reach's dedicated browser and a new, temporary tab."""
import sys
from contextlib import contextmanager
from pathlib import Path

from agent_reach.runtime import browser, browser_binding

# Reach installs Playwright in its separate CloakBrowser environment on Windows.
sys.path.append(str(Path.home() / ".agent-reach/tools/cloakbrowser/venv/Lib/site-packages"))
from playwright.sync_api import sync_playwright


@contextmanager
def new_page():
    with browser_binding.query_slot("xiaohongshu"):
        browser.ensure_running()
        print("专用浏览器在后台运行，进度见本窗口。" if browser.status().get("headless")
              else "正在使用专用浏览器窗口。", flush=True)
        with sync_playwright() as pw:
            connection = pw.chromium.connect_over_cdp(browser.CDP_URL, timeout=15000)
            page = connection.contexts[0].new_page()
            try:
                yield page
            finally:
                page.close()
