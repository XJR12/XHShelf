import sys
from contextlib import redirect_stdout
from io import StringIO
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import archive
import xhs


class CommentImagesTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(archive, ROOT=root, DATA=root / "data",
                                         NOTES=root / "data/notes"))
        self.folder = archive.NOTES / "测试 #1"
        self.raw = {
            "note": {"noteId": "a" * 24, "user": {"userId": "u"}, "title": "测试",
                     "interactInfo": {"commentCount": "2"}},
            "comments": [{"id": "first", "content": "<图>", "pictures": [{}],
                          "subComments": [{"id": "second", "pictures": [{}, {}]}]}],
            "stop": "end", "hasMore": False,
        }
        self.pictures = {"first": ["images/comment-1-01.webp"],
                         "second": ["images/comment-2-01.jpg", None]}
        (self.folder / "images").mkdir(parents=True)
        for group in self.pictures.values():
            (self.folder / group[0]).write_bytes(b"image")
        archive.write_json(self.folder / "raw.json", self.raw)
        archive.write_json(self.folder / "coverage.json", archive.coverage(self.raw, [], self.pictures))

    def test_export_links_images_to_comments_and_replies(self):
        archive.export(self.folder)
        md = (self.folder / "input.md").read_text("utf-8")
        self.assertIn("](images/comment-1-01.webp)", md)
        self.assertIn("](images/comment-2-01.jpg)", md)
        self.assertIn("配图 2 未下载", md)
        page = archive.export_index([self.folder]).read_text("utf-8")
        self.assertIn("#2 → #1", page)
        self.assertIn("&lt;图&gt;", page)
        self.assertIn("配图 2 未下载", page)
        for group in self.pictures.values():
            for attr in ("src", "href"):
                self.assertIn(f'{attr}="data/notes/%E6%B5%8B%E8%AF%95%20%231/{group[0]}"', page)

    def test_missing_local_files_do_not_count_as_downloaded(self):
        third = "images/comment-2-02.jpg"
        self.pictures["second"][1] = third
        (self.folder / third).touch()
        (self.folder / self.pictures["first"][0]).unlink()
        stats = archive.coverage(self.raw, [], self.pictures)
        stats["note_id"] = self.raw["note"]["noteId"]
        archive.write_json(self.folder / "coverage.json", stats)
        with patch.object(xhs, "NOTES", archive.NOTES), patch.object(sys, "argv", ["xhs", "status"]):
            with redirect_stdout(StringIO()) as output:
                xhs.main()
            self.assertIn("部分采集", output.getvalue())
            self.assertIn("评论配图 1/3", output.getvalue())
        page = archive.export_index([self.folder]).read_text("utf-8")
        self.assertNotIn("comment-1-01", page)
        self.assertEqual(page.count("未下载"), 2)
        archive.export(self.folder)
        self.assertEqual((self.folder / "input.md").read_text("utf-8").count("未下载"), 2)

    def test_download_uses_page_alternatives_and_keeps_reply_order(self):
        import collect
        import requests

        def cdn(url, **kwargs):
            response = requests.Response()
            response.status_code = 404 if url.endswith("missing") else 200
            response.headers["Content-Type"] = "image/webp"
            response._content = url.encode()
            return response

        url = "https://img.xhscdn.com/"
        root = self.raw["comments"][0]
        root["pictures"] = [{"urlDefault": url + "missing", "urlPre": url + "preview"}]
        reply = root["subComments"][0]
        reply["pictures"] = [{"infoList": [{"imageScene": "WB_PRV", "url": url + "small"},
                                           {"imageScene": "WB_DFT", "url": url + "large"}]},
                             {"urlDefault": "https://example.org/offsite"}]
        root["subComments"].insert(0, dict(reply, pictures=reply["pictures"][:1]))
        folder = self.folder / "fresh"
        folder.mkdir()
        with patch("requests.get", side_effect=cdn):
            saved = collect.comment_images([root], folder / "images")
        self.assertEqual(saved["second"], ["images/comment-2-01.webp", None])
        self.assertEqual((folder / saved["first"][0]).read_bytes(), (url + "preview").encode())
        self.assertEqual((folder / saved["second"][0]).read_bytes(), (url + "large").encode())

    def test_refresh_cannot_replace_a_saved_picture_with_an_unrelated_one(self):
        nid = self.raw["note"]["noteId"]
        old = archive.coverage(self.raw, [], self.pictures)
        old.update(note_id=nid, captured_at="20261201-000000")
        archive.write_json(self.folder / "coverage.json", old)
        fresh = archive.DATA / "history" / nid / "20261202-000000"
        archive.write_json(fresh / "raw.json", self.raw)
        files = {"first": [None], "second": ["images/comment-2-01.jpg", "images/comment-2-02.jpg"]}
        (fresh / "images").mkdir()
        for name in files["second"]:
            (fresh / name).write_bytes(b"image")
        archive.write_json(fresh / "coverage.json", archive.coverage(self.raw, [], files))
        archive.publish(fresh, self.folder)
        self.assertTrue((self.folder / "images/comment-1-01.webp").is_file())
        self.assertTrue((fresh / "coverage.json").is_file())

    def test_export_refreshes_only_matching_digest_galleries(self):
        nid = self.raw["note"]["noteId"]
        stats = archive.coverage(self.raw, [], self.pictures)
        stats.update(note_id=nid, captured_at="20261201-000000")
        archive.write_json(self.folder / "coverage.json", stats)
        digest = archive.DATA / "收藏精读.html"
        marker = f"<!-- comment-images {nid} 20261201-000000 -->"
        stale = marker.replace("20261201", "20261130") + "旧版<!-- /comment-images -->"
        digest.write_text("手写摘要" + marker + "<!-- /comment-images -->" + stale, "utf-8")
        archive.export_index([self.folder])
        html = digest.read_text("utf-8")
        self.assertIn('src="notes/', html)
        self.assertIn("#2 → #1", html)
        self.assertTrue(html.startswith("手写摘要" + marker))
        self.assertTrue(html.endswith(stale))
        archive.export_index([self.folder])
        self.assertEqual(html, digest.read_text("utf-8"))

    def test_repeated_root_does_not_hide_an_earlier_reply(self):
        root = self.raw["comments"][0]
        self.raw["comments"].append(dict(root, pictures=None, subComments=None))
        stats = archive.coverage(self.raw, [], self.pictures)
        self.assertEqual(stats["total"], 2)
        self.assertEqual(stats["comment_images_expected"], 3)
        archive.write_json(self.folder / "raw.json", self.raw)
        archive.write_json(self.folder / "coverage.json", stats)
        page = archive.export_index([self.folder]).read_text("utf-8")
        self.assertEqual(page.count("#2 → #1"), 1)
        self.assertEqual(page.count("<img "), 2)
