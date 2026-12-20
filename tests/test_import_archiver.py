"""Exercise the public offline CLI against synthetic archiver directories."""
import base64
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jf2cAAAAASUVORK5CYII=")
NID = "a" * 24


class ArchiveImportTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.work = self.root / "app"
        shutil.copytree(Path(__file__).resolve().parents[1] / "src", self.work / "src")
        self.source = self.root / "archiver output"
        (self.source / "images/comments").mkdir(parents=True)
        for name in ("images/01.png", "images/comments/parent.png", "images/comments/reply.png"):
            (self.source / name).write_bytes(PNG)
        self.note = {"schema_version": 1, "note_id": NID, "title": "导入测试", "content": "这是正文。",
                     "type": "normal", "author": {"user_id": "u"},
                     "interact": {"comment": 5},
                     "images": [{"file": "images/01.png", "source_url": "https://example.invalid/private"}]}
        self.comments = {
            "schema_version": 1, "note_id": NID, "declared_total": 5, "collected_count": 2,
            "complete": False, "has_more": True,
            "comments": [
                {"id": "parent", "content": "旧版是 24 V", "author": {"user_id": "v"}, "liked_count": 2,
                 "images": [{"file": "images/comments/parent.png"}], "sub_comment_count": 2,
                 "sub_comments": [{"id": "reply", "content": "", "author": {"user_id": "w"},
                                   "images": [{"file": "images/comments/reply.png"}]}]}
            ],
        }
        self.save_source()
        self.current = self.work / "data/notes/导入测试"

    def save_source(self):
        for name, value in (("note.json", self.note), ("comments.json", self.comments)):
            (self.source / name).write_text(json.dumps(value, ensure_ascii=False), "utf-8")

    def cli(self, *args):
        return subprocess.run([sys.executable, "-X", "utf8", "-B", self.work / "src/xhs.py", *args],
                              text=True, encoding="utf-8", capture_output=True, check=False)

    def test_import_body_and_image_only_reply_with_offline_export(self):
        before = (self.source / "note.json").read_bytes()
        result = self.cli("import-archiver", self.source)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        coverage = json.loads((self.current / "coverage.json").read_text("utf-8"))
        self.assertEqual((coverage["total"], coverage["displayed"]), (2, "5"))
        self.assertFalse(coverage["comments_verified"])
        self.assertEqual(coverage["pending_threads"], ["parent"])
        self.assertEqual(coverage["images"], ["images/01.png"])
        for group in coverage["comment_images"].values():
            self.assertEqual((self.current / group[0]).read_bytes(), PNG)
        self.assertEqual((self.source / "note.json").read_bytes(), before)
        self.assertNotIn("example.invalid", (self.current / "raw.json").read_text("utf-8"))
        self.assertEqual(self.cli("export").returncode, 0)
        md = (self.current / "input.md").read_text("utf-8")
        self.assertIn("这是正文。", md)
        self.assertIn("→ #1", md)
        self.assertIn("![#2 配图 1]", md)
        self.assertNotIn("♥None", md)
        self.assertIn("不能据此确认", md)
        page = (self.work / "采集结果.html").read_text("utf-8")
        self.assertIn("#2 → #1", page)
        self.assertIn("评论配图 2/2", page)

    def test_reimport_keeps_existing_snapshot_and_summary(self):
        self.assertEqual(self.cli("import-archiver", self.source).returncode, 0)
        summary = self.current / "summary.md"
        summary.write_text("人工总结", "utf-8")
        original = (self.current / "raw.json").read_bytes()
        self.comments["comments"][0]["sub_comments"] = []
        self.save_source()
        result = self.cli("import-archiver", self.source)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("现有笔记未覆盖", result.stdout)
        self.assertEqual((self.current / "raw.json").read_bytes(), original)
        self.assertEqual(summary.read_text("utf-8"), "人工总结")
        self.assertEqual(len(list((self.work / "data/history" / NID).glob("*/coverage.json"))), 1)

    def test_rejects_wrong_note_and_skips_unsafe_or_unavailable_media(self):
        self.comments["note_id"] = "b" * 24
        self.save_source()
        self.assertEqual(self.cli("import-archiver", self.source).returncode, 2)
        self.assertFalse(self.current.exists())
        self.comments["note_id"] = NID
        self.note["images"] += [{"file": "images/../../secret.png"}, {"file": "images/gone.png"}]
        (self.root / "secret.png").write_bytes(b"not for import")
        self.save_source()
        self.assertEqual(self.cli("import-archiver", self.source).returncode, 0)
        stats = json.loads((self.current / "coverage.json").read_text("utf-8"))
        self.assertEqual(stats["images"], ["images/01.png", None, None])

    def test_absent_comments_are_unverified_even_if_page_says_zero(self):
        (self.source / "comments.json").unlink()
        self.note["interact"]["comment"] = 0
        (self.source / "note.json").write_text(json.dumps(self.note), "utf-8")
        self.assertEqual(self.cli("import-archiver", self.source).returncode, 0)
        stats = json.loads((self.current / "coverage.json").read_text("utf-8"))
        self.assertFalse(stats["comments_verified"])
        self.assertEqual(stats["stop"], "archiver_no_comments")

    def test_large_partial_thread_set_keeps_ids_parents_and_image_slots(self):
        roots = []
        for i in range(262):
            children = []
            if i < 145:
                children.append({"id": f"r{i}", "content": "" if i < 3 else f"回复{i}",
                                 "images": [{"file": "images/comments/reply.png"}] if i < 3 else []})
            roots.append({"id": f"c{i}", "content": f"主评论{i}", "sub_comments": children,
                          "sub_comment_count": len(children),
                          "images": [{"file": "images/comments/parent.png"}] if i < 19 else []})
        self.comments.update(declared_total=416, collected_count=407, comments=roots, has_more=False)
        self.save_source()
        result = self.cli("import-archiver", self.source)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        stats = json.loads((self.current / "coverage.json").read_text("utf-8"))
        self.assertEqual((stats["roots"], stats["replies"], stats["total"], stats["displayed"]),
                         (262, 145, 407, "416"))
        self.assertFalse(stats["comments_verified"])
        self.assertEqual(stats["comment_images_downloaded"], 22)
        raw = json.loads((self.current / "raw.json").read_text("utf-8"))
        def records(threads, children, images):
            return [(c["id"], row["id"], row["content"], len(row[images]))
                    for c in threads for row in [c, *c[children]]]
        expected = records(roots, "sub_comments", "images")
        self.assertEqual(records(raw["comments"], "subComments", "pictures"), expected)
        for cid, files in stats["comment_images"].items():
            self.assertEqual(len(files), 1)
            self.assertEqual((self.current / files[0]).read_bytes(), PNG)
