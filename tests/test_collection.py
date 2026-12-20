import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import archive
import collect
import collection_page as public
import xhs


URL = "https://www.xiaohongshu.com/user/profile/" + "b" * 24


def card(i):
    nid = f"{i:024x}"
    return dict(id=nid, url=URL + "/" + nid + "?xsec_token=fixture", index=str(i), video=i == 1)


class CollectionTest(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(xhs, DATA=folder, NOTES=folder / "notes"))
        self.file = folder / "profile.txt"
        self.file.write_text(URL + "?ignored=1", "utf8")
        self.page = self.enterContext(patch("collect.new_page")).return_value.__enter__.return_value
        self.page.url = URL
        self.page.locator.return_value.filter.return_value.count.return_value = 1
        self.page.locator.return_value.count.return_value = 0
        self.enterContext(patch("collect.cooldown", return_value=False))
        self.enterContext(patch("collection_page.visit", return_value=""))

    def invoke(self, *options):
        with patch.object(sys, "argv", ["xhs", "sync", "--profile", str(self.file), *options]):
            return xhs.main()

    def states(self, *pages):
        rows = iter(pages)
        def evaluate(script):
            if script == public.CARDS:
                return next(rows)
            if script == collect.STATUS:
                return ""
            return True
        self.page.evaluate.side_effect = evaluate

    def test_public_directory_unions_virtualized_cards_in_order_without_signatures(self):
        self.states(dict(rows=[card(1), card(0)], displayed=3),
                    dict(rows=[card(1), card(2)], displayed=3))
        self.assertEqual(self.invoke("--list-only", "--all-visible"), 0)
        saved = (xhs.DATA / "private/collection.json").read_text("utf8")
        self.assertNotIn("fixture", saved)
        self.assertEqual([n["index"] for n in json.loads(saved)["notes"]], [0, 1, 2])

    def test_list_saves_full_links_before_details_and_batch_can_run_offline_from_list(self):
        self.states(dict(rows=[card(1), card(0), card(2)], displayed=3))
        with patch("collect.read_note") as read:
            self.assertEqual(self.invoke("--list-only", "--all-visible"), 0)
            read.assert_not_called()
        path = xhs.DATA / "private/收藏链接.txt"
        self.assertEqual(path.read_text("utf8").splitlines(), [card(n)["url"] for n in range(3)])
        with patch("collection_page.read_collection") as refresh, patch("collect.read_note",
                return_value=(None, "login", 0)) as read:
            self.assertEqual(self.invoke("--from-list", "--skip-videos", "--new-only", "--batch", "1"), 2)
            refresh.assert_not_called()
            self.assertEqual(read.call_args.args[1], card(0)["url"])
            log = archive.read_json(next((xhs.DATA / "runs").glob("*.json")))
            self.assertEqual(log["deferred"], [card(2)["id"]])
            self.assertNotIn("fixture", json.dumps(log))

    def test_partial_scan_keeps_previous_links_and_rejects_other_profile(self):
        self.states(dict(rows=[card(0), card(1)], displayed=2))
        self.assertEqual(self.invoke("--all-visible", "--list-only"), 0)
        fresh = dict(card(1), url=card(1)["url"].replace("fixture", "fresh"), index="0")
        self.states(*[dict(rows=[fresh], displayed=2)] * 5)
        self.assertEqual(self.invoke("--all-visible", "--list-only"), 1)
        path = xhs.DATA / "private/收藏链接.txt"
        self.assertEqual(path.read_text("utf8").splitlines(), [fresh["url"], card(0)["url"]])
        self.file.write_text(URL.replace("b" * 24, "d"*24), "utf8")
        with patch("collect.new_page") as browser:
            self.assertEqual(self.invoke("--from-list"), 2)
            browser.assert_not_called()

    def test_interrupted_scan_keeps_last_checkpoint_and_never_opens_details(self):
        from playwright.sync_api import Error
        def scan(page, url, note_id, limit, progress):
            progress([(0, card(0)["url"], False)], 20)
            raise Error("closed")
        with patch("collection_page.read_collection", side_effect=scan), patch("collect.read_note") as read:
            self.assertEqual(self.invoke("--all-visible", "--list-only"), 2)
            read.assert_not_called()
        cache = archive.read_json(xhs.DATA / "private/collection-links.json")
        self.assertEqual((cache["current"], cache["stop"]), ([card(0)["id"]], "interrupted"))

    def test_login_dialog_blocks_collection_click_and_preserves_previous_scan(self):
        self.states(dict(rows=[card(0)], displayed=1))
        self.assertEqual(self.invoke("--all-visible", "--list-only"), 0)
        cache = xhs.DATA / "private/collection-links.json"
        first = cache.read_bytes()
        button = self.page.locator.return_value.filter.return_value
        button.reset_mock()
        self.page.locator.return_value.count.return_value = 1
        self.assertEqual(self.invoke("--all-visible", "--list-only"), 2)
        button.click.assert_not_called()
        self.assertEqual(cache.read_bytes(), first)

    def test_temporary_panel_redraw_resumes_only_after_collection_is_identified(self):
        self.states(dict(rows=[card(0)], displayed=2), None, None, dict(rows=[card(1)], displayed=2))
        self.assertEqual(self.invoke("--list-only", "--all-visible"), 0)
        links = (xhs.DATA / "private/收藏链接.txt").read_text("utf8").splitlines()
        self.assertEqual(links, [card(0)["url"], card(1)["url"]])

    def test_missing_list_cannot_open_profile_or_read_own_saved(self):
        with patch("collect.new_page") as browser, patch("collect.favorites") as saved:
            self.assertEqual(self.invoke("--from-list"), 2)
            browser.assert_not_called()
            saved.assert_not_called()

    def test_status_ignores_quoted_login_notice_but_keeps_site_notices(self):
        from browser_session import sync_playwright
        from playwright.sync_api import Error
        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch(channel="msedge", headless=True)
            except Error as exc:
                if "not found" in str(exc).lower() or "doesn't exist" in str(exc).lower():
                    self.skipTest("本机未安装 Edge")
                raise
            try:
                page = browser.new_page(offline=True)
                quoted = '<div class="comment-item"><span class="content">登录后查看评论</span></div>'
                for html, expected in [(quoted, ""), (quoted + '<div class="login-tip">登录后查看评论</div>', "login"),
                                       ("<div>请先登录后查看</div>", "login"), ("<div>安全验证</div>", "verification")]:
                    page.set_content(html)
                    self.assertEqual(page.evaluate(collect.STATUS), expected)
            finally:
                browser.close()

    def test_private_or_redirected_never_falls_back(self):
        with patch("collect.favorites") as own, patch("collect.read_note") as read:
            self.states(None, None, None, None)
            self.assertEqual(self.invoke(), 2)
            self.page.url = URL.replace("b" * 24, "c" * 24)
            self.assertEqual(self.invoke(), 2)
            own.assert_not_called()
            read.assert_not_called()

    def test_batch_after_skipping_videos_and_existing_notes(self):
        self.states(dict(rows=[card(i) for i in range(4)], displayed=4))
        with patch("xhs.snapshots", return_value={card(0)["id"]: Path("old")}), \
             patch("collect.read_note", return_value=(None, "verification", 0)) as read:
            self.assertEqual(self.invoke("--skip-videos", "--new-only", "--batch", "1"), 2)
            self.assertEqual(read.call_args.args[2], card(2)["id"])
            run = archive.read_json(next((xhs.DATA / "runs").glob("*.json")))
            self.assertEqual(run["deferred"], [card(3)["id"]])
            self.assertEqual(run["skipped"], 1)

    def test_gaps_and_invalid_cards_are_not_a_verified_list(self):
        bad = dict(card(1), url="https://example.invalid/explore/" + card(1)["id"])
        self.states(*[dict(rows=[card(0), bad], displayed=2)] * 5)
        self.assertEqual(self.invoke("--list-only", "--all-visible"), 1)
        result = archive.read_json(xhs.DATA / "private/collection.json")
        self.assertEqual((len(result["notes"]), result["stop"]), (1, "stalled"))

    def test_comment_windows_keep_old_replies_images_and_updated_fields(self):
        first = [dict(id="a", subComments=[dict(id="b", pictures=[{}])]), dict(id="c")]
        second = [dict(id="a", subComments=[dict(id="b", pictures=[], content="更新"),
                                             dict(id="d", targetComment={"id": "b"})])]
        merged = collect.merge_comments(first, second)
        self.assertEqual([c["id"] for c in merged], ["a", "c"])
        replies = merged[0]["subComments"]
        self.assertEqual(replies[0], dict(id="b", pictures=[{}], content="更新"))
        self.assertEqual(replies[1]["targetComment"]["id"], "b")
        self.assertEqual(collect.merge_comments(merged, second), merged)

    def test_busy_thread_does_not_block_later_roots(self):
        page = self.page
        page.locator.return_value.first.count.return_value = 0
        more = page.locator.return_value.filter.return_value
        more.evaluate_all.side_effect = [["a", "b"], ["a", "b"], ["a", "b"], []]
        actions = []
        more.nth.side_effect = lambda i: actions.append(i) or more
        def state(n):
            return {"comments": [{"id": "a", "subComments": [{"id": "r"}] if n else []},
                                 {"id": "b", "subComments": [{"id": "s"}] if n == 2 else []}],
                    "hasMore": True}
        windows = iter([state(0), state(1), state(2), {"comments": [{"id": "c"}], "hasMore": False}])

        def evaluate(script, *args):
            if script == collect.DETAIL:
                return next(windows)
            if script == collect.STATUS:
                return ""
            actions.append("scroll")

        page.evaluate.side_effect = evaluate
        with patch("collect.visit", return_value=""), patch("collect.browser.touch"):
            result, reason, clicks = collect.read_note(page, "fixture", "test", 60)
        self.assertEqual((actions, reason, clicks), ([0, 1, "scroll"], "end", 2))
        self.assertEqual([c["id"] for c in result["comments"]], ["a", "b", "c"])
        self.assertEqual(result["comments"][1]["subComments"], [{"id": "s"}])

    def simulate_replies(self, sizes, *, loading=False, notice=""):
        page = self.page
        page.locator.return_value.first.count.return_value = 0
        more = page.locator.return_value.filter.return_value
        more.evaluate_all.side_effect = lambda _: [] if count else ["a"]
        count = 0
        sequence = iter(sizes)

        def evaluate(script, *args):
            nonlocal count
            if script == collect.STATUS:
                return notice if more.nth.return_value.click.called else ""
            count = next(sequence)
            replies = [{"id": str(i)} for i in range(count)]
            return dict(comments=[dict(id="a", subComments=replies, loading=loading)],
                        hasMore=False)

        page.evaluate.side_effect = evaluate
        with patch("collect.visit", return_value=""), patch("collect.browser.touch"):
            return collect.read_note(page, "fixture", "test", 60)

    def test_delayed_reply_only_needs_one_click(self):
        result, stop, clicks = self.simulate_replies([0, 0, 0, 1])
        self.assertEqual((stop, clicks, result["firstScreen"]), ("end", 1, 1))
        self.assertEqual(len(result["comments"][0]["subComments"]), 1)

    def test_deferred_reply_can_recover_at_end(self):
        _, stop, clicks = self.simulate_replies([0, 0, 0, 0, 1])
        self.assertEqual((stop, clicks), ("end", 2))

    def test_frozen_button_gets_only_one_second_chance(self):
        _, stop, clicks = self.simulate_replies([0] * 7)
        self.assertEqual((stop, clicks), ("stalled", 2))

    def test_pending_request_is_not_clicked_twice(self):
        _, stop, clicks = self.simulate_replies([0] * 4, loading=True)
        self.assertEqual((stop, clicks), ("stalled", 1))

    def test_notice_during_wait_stops_without_further_clicks(self):
        _, stop, clicks = self.simulate_replies([0], notice="rate_limit")
        self.assertEqual((stop, clicks), ("rate_limit", 1))

    def test_deleted_body_image_prevents_skip(self):
        archive.write_json(xhs.DATA / "raw.json", {"comments": []})
        archive.write_json(xhs.DATA / "coverage.json", dict(images=["images/01.png"],
                           images_expected=1, images_downloaded=1, comments_verified=True))
        _, stats = archive.snapshot(xhs.DATA)
        self.assertEqual(stats["images"], [None])
        self.assertFalse(xhs.complete(stats))

    def test_login_records_signal_without_capturing_page_text(self):
        self.page.goto.return_value.status = 401
        detail = {}
        with patch("collect.browser.touch"):
            result = collect.read_note(self.page, "fixture", "test", 5, diagnostics=detail)
        self.assertEqual(result, (None, "login", 0))
        self.assertEqual(detail, {"signal": "http_401"})

        for reason, signal in [("login", "page_notice"), ("", "login_dialog")]:
            self.page.evaluate.side_effect = [{"comments": []}, reason]
            self.page.locator.return_value.first.count.side_effect = [0, 1]
            detail = {}
            with patch("collect.visit", return_value=""):
                raw, stop, _ = collect.read_note(self.page, "fixture", "test", 5, diagnostics=detail)
            self.assertEqual(stop, "login")
            self.assertEqual(detail, {"signal": signal})
            self.assertEqual(raw["firstScreen"], 0)

    def test_media_limit_stops_body_and_reply_downloads(self):
        item = {"urlDefault": "https://img.xhscdn.com/photo"}
        stop = []
        with patch("requests.get") as request:
            request.return_value.status_code = 429
            folder = xhs.DATA / "images"
            self.assertEqual(collect.save_images([item, item], folder, stop=stop), [None, None])
            result = collect.comment_images([dict(id="a", pictures=[item])], folder, stop)
            self.assertEqual(result, {"a": [None]})
            self.assertEqual(stop, ["rate_limit"])
            request.assert_called_once()
