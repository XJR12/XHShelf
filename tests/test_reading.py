import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import archive
from reading import build_shelf
import summarize
import xhs


class ReadingTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.data = root / "data"
        self.enterContext(patch.multiple(archive, DATA=self.data, NOTES=self.data / "notes"))
        self.enterContext(patch.multiple(xhs, DATA=self.data, NOTES=self.data / "notes"))
        self.enterContext(patch.dict(os.environ, {"XHSHELF_ENDPOINT": "http://localhost:1234/chat",
                                                 "XHSHELF_MODEL": "fixture", "XHSHELF_API_KEY": "key",
                                                 "XHSHELF_VISION": "0"}))
        self.folder = self.data / "notes/测试 #1"
        self.md = self.folder / "summary.md"
        self.raw = dict(note=dict(noteId="a" * 24, title="测试", user=dict(userId="private"),
                                  desc="<script>bad()</script> https://example.org/?token=secret",
                                  imageList=[{}], interactInfo=dict(commentCount=5)),
                        comments=[dict(id="parent", content="主评论", subComments=[
                            dict(id="child", content="", pictures=[{}])])], stop="stalled")
        pics = {"child": ["images/comment-01.png"]}
        self.stats = archive.coverage(self.raw, ["images/01.png"], pics)
        self.stats.update(note_id=self.raw["note"]["noteId"], captured_at="20260101-120000")
        archive.write_json(self.folder / "coverage.json", self.stats)
        archive.write_json(self.folder / "raw.json", self.raw)
        (self.folder / "images").mkdir()
        for path in ["images/01.png", "images/comment-01.png"]:
            (self.folder / path).write_bytes(b"fixture")
        self.post = self.enterContext(patch("requests.post"))
        self.post.return_value.status_code = 200
        self.answer("摘要", ["仅图回复（#2 → #1）"])

    def answer(self, brief, points):
        output = json.dumps(dict(summary=brief, comments=points))
        self.post.return_value.json.return_value = {"choices": [{"message": {"content": output}}]}

    def test_rebuild_keeps_sources_and_escapes_html(self):
        path = build_shelf([self.folder])
        self.assertIn("待整理 1 篇", path.read_text("utf8"))
        self.md.write_text("# 标题\n## 图文摘要\n图 1 <img onerror=bad>\n## 评论精华\n#1–2", "utf8")
        before = {p: p.read_bytes() for p in self.folder.rglob("*") if p.is_file()}
        page = build_shelf([self.folder]).read_text("utf8")
        self.assertEqual(page, build_shelf([self.folder]).read_text("utf8"))
        self.assertNotIn("<script>bad()", page)
        self.assertNotIn("<img onerror", page)
        self.assertIn("2/5 · 未核实", page)
        self.assertIn("href=\"#c" + "a"*24 + "-2\"", page)
        self.assertIn("%20%231/images/01.png", page)
        self.assertIn("已精读 1 篇", (self.data / "精读汇总.md").read_text("utf8"))
        self.assertEqual(before, {p: p.read_bytes() for p in before})
        self.post.assert_not_called()

    def test_heading_as_fallback_does_not_change_source(self):
        self.md.write_text("# 补题 <b>\n整理结果", "utf8")
        self.assertIn("<h2>测试</h2>", build_shelf([self.folder]).read_text("utf8"))
        self.stats["title"] = ""
        archive.write_json(self.folder / "coverage.json", self.stats)
        page = build_shelf([self.folder]).read_text("utf8")
        self.assertIn("<h2>补题 &lt;b&gt;</h2>", page)
        self.assertEqual(archive.read_json(self.folder / "coverage.json")["title"], "")

    def test_progress_counts_current_articles_only_and_checks_missing_files(self):
        nid = self.stats["note_id"]
        links = {key: dict(video=key == "v", url="secret") for key in (nid, "v", "b", "old")}
        archive.write_json(self.data / "private/collection-links.json",
                           dict(current=[nid, "v", "b"], links=links, displayed=4, stop="stalled"))
        self.md.write_text("# 仅标题", "utf8")
        (self.folder / "images/comment-01.png").unlink()
        with patch("builtins.print") as output:
            xhs.progress()
        text = "\n".join(call.args[0] for call in output.call_args_list)
        for value in ("清单 3/4", "含视频 1", "图文已入库 1/2", "待采 1", "待整理 1",
                      "评论及回复 2 条", "正文图片 1/1", "评论配图 0/1"):
            self.assertIn(value, text)
        self.assertNotIn("secret", text)
        self.assertNotIn(nid, text)
        self.post.assert_not_called()

    def test_text_only_redacts_urls_and_preserves_existing_summary(self):
        self.assertEqual(summarize.process([self.folder]), 1)
        request = self.post.call_args.kwargs
        payload = request["json"]["messages"][1]["content"]
        self.assertIsInstance(payload, str)
        for hidden in ("private", "secret", "data:image", "a" * 24):
            self.assertNotIn(hidden, payload)
        self.assertFalse(request["allow_redirects"])
        self.assertIn("未读图片", self.md.read_text("utf8"))
        self.assertEqual(summarize.process([self.folder]), 0)
        self.post.assert_called_once()

    def test_vision_labels_and_body_reference(self):
        os.environ["XHSHELF_VISION"] = "1"
        self.answer("参考图 1", ["配图（#2）"])
        self.assertEqual(summarize.process([self.folder]), 1)
        payload = self.post.call_args.kwargs["json"]["messages"][1]["content"]
        self.assertEqual([p["text"] for p in payload[1::2]], ["图 1", "#2 配图 1"])
        self.assertIn("发送 2 张图", self.md.read_text("utf8"))

    def test_reject_invalid_citations_without_writing(self):
        for text, point in [("图 1", "#1"), ("文字", "#3"), ("文字", "#2–99"), ("文字", "无引用")]:
            self.answer(text, [point])
            with self.assertRaises(ValueError):
                summarize.process([self.folder])
            self.assertFalse(self.md.exists())

    def test_no_unconfigured_requests_or_plain_http(self):
        for url in ("", "http://example.org/v1", "https://u:pass@example.org"):
            os.environ["XHSHELF_ENDPOINT"] = url
            with self.assertRaises(ValueError):
                summarize.process([self.folder])
        self.post.assert_not_called()

    def test_automatic_opt_in_only_summarizes_newly_published(self):
        nid = "b" * 24
        self.raw["note"].update(noteId=nid, title="新增")
        self.raw["note"]["imageList"] = []
        with patch.object(sys, "argv", ["xhs", "links", "--summarize"]), \
             patch("xhs.read_links", return_value={nid: "fixture"}), \
             patch("collect.cooldown", return_value=False), patch("collect.new_page"), \
             patch("collect.read_note", return_value=(self.raw, "stalled", 0)), \
             patch("collect.comment_images", return_value={}), patch("xhs.export_index"):
            self.assertEqual(xhs.main(), 1)
        self.assertFalse(self.md.exists())
        self.assertTrue((self.data / "notes/新增/summary.md").exists())
        self.post.assert_called_once()

    def test_resume_paused_batch_never_uploads_unrelated_notes_or_reopens_browser(self):
        nid = "b" * 24
        self.raw["note"].update(noteId=nid, title="本批")
        self.raw["note"]["imageList"] = []
        targets = {nid: "one", "c" * 24: "two", "d" * 24: "three"}
        with patch.object(sys, "argv", ["xhs", "links", "--summarize"]), \
             patch("xhs.read_links", return_value=targets), \
             patch("collect.cooldown", return_value=False), patch("collect.new_page"), \
             patch("collect.read_note", side_effect=[(self.raw, "end", 1), (None, "login", 0)]), \
             patch("collect.comment_images", return_value={}), patch("xhs.export_index"):
            self.assertEqual(xhs.main(), 2)
        self.post.assert_not_called()
        log = next((self.data / "runs").glob("*.json"))
        self.assertEqual(archive.read_json(log)["remaining"], ["d" * 24])
        with patch.object(sys, "argv", ["xhs", "summarize", "--run", log.stem, "--batch", "5"]), \
             patch("collect.new_page") as browser:
            self.assertEqual(xhs.main(), 0)
            self.assertEqual(xhs.main(), 0)
            browser.assert_not_called()
        self.post.assert_called_once()
        self.assertTrue((self.data / "notes/本批/summary.md").is_file())
        self.assertFalse(self.md.exists())

    def test_resume_excludes_history_and_replaced_versions(self):
        stamp = "20260101-120001"
        log = self.data / "runs" / f"{stamp}.json"
        results = {"a" * 24: {"published": True}, "b" * 24: {"published": False}}
        archive.write_json(log, {"results": results})
        self.assertEqual(list(xhs.run_folders(stamp, xhs.snapshots())), [])
        with self.assertRaises(ValueError):
            list(xhs.run_folders("../private/profile", xhs.snapshots()))
        self.post.assert_not_called()
